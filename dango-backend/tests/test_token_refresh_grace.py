"""刷新令牌的宽限期：刚过期还能续，超出宽限就必须重登。"""

from __future__ import annotations

import time
from pathlib import Path

import jwt as pyjwt
from fastapi.testclient import TestClient

from app.main import create_app
from tests.helpers import auth_headers, register


def _shift_exp(token: str, secret: str, algorithm: str, seconds_ago: int) -> str:
    """把令牌的 exp 改到 N 秒前，签名仍然有效（模拟「刚过期」）。"""

    payload = pyjwt.decode(
        token,
        secret,
        algorithms=[algorithm],
        issuer="dango-ledger",
        options={"verify_exp": False},
    )
    payload["exp"] = int(time.time()) - seconds_ago
    return pyjwt.encode(payload, secret, algorithm=algorithm)


def test_refresh_accepts_recently_expired_token(client: TestClient, app) -> None:
    settings = app.state.settings
    token = register(client, username="grace1")["token"]
    expired = _shift_exp(token, settings.jwt_secret, settings.jwt_algorithm, 5)

    # 普通接口对过期令牌照旧 401
    assert client.get("/api/auth/me", headers=auth_headers(expired)).status_code == 401

    refreshed = client.post("/api/auth/refresh", headers=auth_headers(expired))
    assert refreshed.status_code == 200, refreshed.text
    new_token = refreshed.json()["token"]
    assert new_token != expired
    assert client.get("/api/auth/me", headers=auth_headers(new_token)).status_code == 200


def test_refresh_rejects_token_beyond_grace(tmp_path: Path) -> None:
    app = create_app(
        database_path=tmp_path / "grace.db",
        refresh_grace_minutes=1,
        recurring_scheduler=False,
    )
    with TestClient(app) as client:
        settings = app.state.settings
        token = register(client, username="grace2")["token"]
        expired = _shift_exp(token, settings.jwt_secret, settings.jwt_algorithm, 600)
        response = client.post("/api/auth/refresh", headers=auth_headers(expired))
        assert response.status_code == 401, response.text
        assert response.json()["code"] == "auth.token_expired"


def test_refresh_rejects_revoked_token(client: TestClient) -> None:
    token = register(client, username="grace3")["token"]
    assert client.post("/api/auth/logout-all", headers=auth_headers(token)).status_code == 200
    # 代次变了：还能解析，但不能续期
    response = client.post("/api/auth/refresh", headers=auth_headers(token))
    assert response.status_code == 401, response.text
    assert response.json()["code"] == "auth.token_revoked"
