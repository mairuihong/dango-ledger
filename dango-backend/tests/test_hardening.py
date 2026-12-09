"""P2-8 后端加固的回归测试：请求 ID、限流、CORS 白名单、热备份。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from app.backup import backup_database
from app.config import Settings
from app.db import MIGRATIONS
from app.main import create_app
from app.ratelimit import SlidingWindowLimiter
from app.recurring_service import apply_for_all_users


def test_health_returns_request_id(client):
    response = client.get("/api/health")
    assert response.status_code == 200
    request_id = response.headers.get("x-request-id")
    assert request_id and len(request_id) == 12
    assert response.json()["request_id"] == request_id


def test_request_id_is_unique_per_request(client):
    first = client.get("/api/health").headers["x-request-id"]
    second = client.get("/api/health").headers["x-request-id"]
    assert first != second


def test_cors_preflight_lists_explicit_methods(client):
    response = client.options(
        "/api/health",
        headers={
            "Origin": "http://localhost:4173",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization,content-type,x-ledger-id",
        },
    )
    assert response.status_code in (200, 204)
    allow_methods = response.headers.get("access-control-allow-methods", "")
    assert "POST" in allow_methods
    assert "*" not in allow_methods
    allow_headers = response.headers.get("access-control-allow-headers", "").lower()
    assert "authorization" in allow_headers
    # 前端切到共享账本后每个请求都带 X-Ledger-Id；不放行会让预检 400，H5 侧表现为「切账本后所有请求失败」
    assert "x-ledger-id" in allow_headers
    assert "*" not in allow_headers


def test_login_is_rate_limited_per_ip(tmp_path: Path):
    app = create_app(database_path=tmp_path / "rate.db", dev_token_enabled=True)
    # 直接把限流器换成小窗口，避免为了测限速去反复压 20 次默认上限
    app.state.auth_limiter = SlidingWindowLimiter(3, 60.0)
    with TestClient(app) as client:
        for _ in range(3):
            response = client.post("/api/auth/login", json={"username": "nobody", "password": "x"})
            assert response.status_code == 401
        blocked = client.post("/api/auth/login", json={"username": "nobody", "password": "x"})
        assert blocked.status_code == 429
        assert blocked.json()["code"] == "request.rate_limited"
        assert "retry-after" in {key.lower() for key in blocked.headers}


def test_health_is_not_rate_limited(tmp_path: Path):
    app = create_app(database_path=tmp_path / "health.db")
    app.state.auth_limiter = SlidingWindowLimiter(1, 60.0)
    with TestClient(app) as client:
        for _ in range(5):
            assert client.get("/api/health").status_code == 200


def test_dev_token_disabled_in_prod_by_default(monkeypatch):
    monkeypatch.setenv("DANGO_ENV", "prod")
    monkeypatch.delenv("DANGO_DEV_TOKEN", raising=False)
    settings = Settings.from_env()
    assert settings.env in {"prod", "production"}
    assert settings.dev_token_enabled is False


def test_dev_token_can_still_be_forced_on(monkeypatch):
    monkeypatch.setenv("DANGO_ENV", "prod")
    monkeypatch.setenv("DANGO_DEV_TOKEN", "1")
    assert Settings.from_env().dev_token_enabled is True


def test_backup_database_copies_and_verifies(tmp_path: Path):
    source = tmp_path / "dango.db"
    connection = sqlite3.connect(source)
    connection.execute("CREATE TABLE t (id INTEGER PRIMARY KEY, note TEXT)")
    connection.execute("INSERT INTO t (note) VALUES ('一笔账')")
    connection.commit()
    connection.close()

    out = tmp_path / "backups"
    result = backup_database(source, out, keep=0, stamp="20261127T000000Z")
    assert result.ok, result.integrity
    assert result.path.is_file()
    assert result.bytes > 0

    copy = sqlite3.connect(result.path)
    rows = copy.execute("SELECT note FROM t").fetchall()
    copy.close()
    assert rows == [("一笔账",)]


def test_backup_rotation_keeps_latest(tmp_path: Path):
    source = tmp_path / "dango.db"
    connection = sqlite3.connect(source)
    connection.execute("CREATE TABLE t (id INTEGER PRIMARY KEY)")
    connection.commit()
    connection.close()

    out = tmp_path / "backups"
    for stamp in ("20261120T000000Z", "20261121T000000Z", "20261122T000000Z"):
        backup_database(source, out, keep=2, stamp=stamp)
    remaining = sorted(path.name for path in out.glob("dango-*.db"))
    assert remaining == ["dango-20261121T000000Z.db", "dango-20261122T000000Z.db"]


def test_backup_missing_source_raises(tmp_path: Path):
    import pytest

    with pytest.raises(FileNotFoundError):
        backup_database(tmp_path / "nope.db", tmp_path / "backups")


def test_prod_refuses_default_jwt_secret(tmp_path: Path):
    """生产环境带着默认密钥启动：直接拒绝，而不是只打一条警告。"""

    import pytest

    settings = Settings(env="prod", database_path=tmp_path / "prod.db")
    with pytest.raises(RuntimeError, match="DANGO_JWT_SECRET"):
        create_app(settings=settings)


def test_prod_hides_api_docs(tmp_path: Path):
    """生产环境默认不暴露 /docs、/redoc、/openapi.json。"""

    settings = Settings(
        env="prod",
        database_path=tmp_path / "docs.db",
        jwt_secret="prod-secret-" + "x" * 32,
        docs_enabled=False,
    )
    app = create_app(settings=settings)
    with TestClient(app) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/openapi.json").status_code == 404


def test_dev_keeps_api_docs(tmp_path: Path):
    """开发环境保留文档页，方便手工调试接口。"""

    settings = Settings(
        env="dev",
        database_path=tmp_path / "dev-docs.db",
        docs_enabled=True,
    )
    app = create_app(settings=settings)
    with TestClient(app) as client:
        assert client.get("/openapi.json").status_code == 200
        assert "openapi" in client.get("/openapi.json").json()


def test_schema_version_table_records_migrations(db):
    """建库后 schema_migrations 应记录全部迁移编号，便于排查线上库走到哪一步。"""

    expected_max = max(version for version, _ in MIGRATIONS)
    assert db.schema_version() == expected_max
    rows = db.fetchall("SELECT version, name FROM schema_migrations ORDER BY version")
    recorded = [(int(row["version"]), str(row["name"])) for row in rows]
    assert recorded == list(MIGRATIONS)


def test_schema_version_starts_at_zero_without_table(tmp_path: Path):
    """从未初始化的库查版本号时返回 0，而不是抛异常。"""

    from app.db import Database

    fresh = Database(tmp_path / "empty.db")
    assert fresh.schema_version() == 0


def test_recurring_backfill_covers_all_users(db, client: TestClient):
    """后台调度走的 apply_for_all_users 应该真的补出流水并更新账户余额。"""

    register = client.post(
        "/api/auth/register", json={"username": "loop_user", "password": "secret123"}
    )
    assert register.status_code == 200
    token = register.json()["token"]
    headers = {"Authorization": "Bearer " + token}

    account = client.post(
        "/api/accounts",
        json={"name": "工资卡", "type": "bank", "initial_balance": 0},
        headers=headers,
    )
    assert account.status_code == 200
    account_id = account.json()["id"]

    rule = client.post(
        "/api/recurring",
        json={
            "name": "房租",
            "type": "expense",
            "amount": 200000,
            "account_id": account_id,
            "frequency": "monthly",
            "day_of_month": 1,
            "start_month": "2026-01",
        },
        headers=headers,
    )
    assert rule.status_code == 200

    results = apply_for_all_users(db, "2026-03")
    created = sum(item["created"] for _, item in results)
    assert created == 3
    balance = db.scalar("SELECT balance FROM accounts WHERE id = ?", (account_id,))
    assert balance == -600000
