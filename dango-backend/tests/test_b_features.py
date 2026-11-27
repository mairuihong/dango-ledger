"""测试 B 组功能：幂等提交（B1）/ 令牌代次（B3）/ 小票图片（B4）。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.helpers import (
    auth_headers,
    create_account,
    get_account,
    list_transactions,
    login,
    register,
)

# 1x1 PNG 的合法文件头足够，我们不解析图片内容
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + b"\x00" * 40


def _post_tx(client: TestClient, token: str, **extra) -> dict:
    payload = {
        "type": extra.pop("type", "expense"),
        "amount": extra.pop("amount", 3200),
        "account_id": extra.pop("account_id", None),
        "note": extra.pop("note", "牛肉面"),
    }
    payload.update(extra)
    response = client.post("/api/transactions", headers=auth_headers(token), json=payload)
    assert response.status_code == 200, response.text
    return response.json()


# ---------------- B1 幂等提交 ----------------


def test_same_client_request_id_only_creates_one(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token, initial_balance=100000)
    request_id = "req-abcdef123456"

    first = _post_tx(client, token, account_id=account["id"], client_request_id=request_id)
    second = _post_tx(client, token, account_id=account["id"], client_request_id=request_id)

    assert first["id"] == second["id"]
    assert second.get("idempotent") is True
    assert list_transactions(client, token)["total"] == 1
    # 余额只扣一次
    assert get_account(client, token, account["id"])["balance"] == 100000 - 3200


def test_without_request_id_creates_each_time(client: TestClient) -> None:
    token = register(client)["token"]
    _post_tx(client, token)
    _post_tx(client, token)
    assert list_transactions(client, token)["total"] == 2


def test_request_id_pattern_is_validated(client: TestClient) -> None:
    token = register(client)["token"]
    response = client.post(
        "/api/transactions",
        headers=auth_headers(token),
        json={"type": "expense", "amount": 3200, "client_request_id": "短"},
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "validation.invalid"


def test_request_id_scoped_per_user(client: TestClient) -> None:
    alice = register(client)["token"]
    bob = register(client, username="bob")["token"]
    request_id = "req-shared6001"

    _post_tx(client, alice, client_request_id=request_id)
    _post_tx(client, bob, client_request_id=request_id)

    assert list_transactions(client, alice)["total"] == 1
    assert list_transactions(client, bob)["total"] == 1


# ---------------- B3 改密码 / 刷新 / 登出所有设备 ----------------


def test_change_password_rejects_wrong_old_password(client: TestClient) -> None:
    token = register(client)["token"]
    response = client.post(
        "/api/auth/password",
        headers=auth_headers(token),
        json={"old_password": "nope", "new_password": "brandnew1"},
    )
    assert response.status_code == 400, response.text
    assert response.json()["code"] == "auth.wrong_password"


def test_change_password_rejects_same_password(client: TestClient) -> None:
    token = register(client)["token"]
    response = client.post(
        "/api/auth/password",
        headers=auth_headers(token),
        json={"old_password": "secret123", "new_password": "secret123"},
    )
    assert response.status_code == 400, response.text
    assert response.json()["code"] == "auth.password_unchanged"


def test_change_password_revokes_old_token(client: TestClient) -> None:
    old = register(client)["token"]
    response = client.post(
        "/api/auth/password",
        headers=auth_headers(old),
        json={"old_password": "secret123", "new_password": "brandnew1"},
    )
    assert response.status_code == 200, response.text
    fresh = response.json()["token"]

    # 旧令牌立即失效
    stale = client.get("/api/auth/me", headers=auth_headers(old))
    assert stale.status_code == 401
    assert stale.json()["code"] == "auth.token_revoked"

    # 新令牌可用，且新密码能登录
    ok = client.get("/api/auth/me", headers=auth_headers(fresh))
    assert ok.status_code == 200, ok.text
    assert login(client, password="brandnew1")["token"]


def test_refresh_keeps_token_usable(client: TestClient) -> None:
    token = register(client)["token"]
    response = client.post("/api/auth/refresh", headers=auth_headers(token))
    assert response.status_code == 200, response.text
    refreshed = response.json()["token"]
    assert client.get("/api/auth/me", headers=auth_headers(refreshed)).status_code == 200
    assert client.get("/api/auth/me", headers=auth_headers(token)).status_code == 200


def test_logout_all_revokes_every_device(client: TestClient) -> None:
    first = register(client)["token"]
    second = login(client)["token"]
    response = client.post("/api/auth/logout-all", headers=auth_headers(first))
    assert response.status_code == 200, response.text
    assert response.json() == {"ok": True}

    for token in (first, second):
        assert client.get("/api/auth/me", headers=auth_headers(token)).status_code == 401


# ---------------- B4 小票图片 ----------------


def test_receipt_upload_and_read_back(client: TestClient) -> None:
    token = register(client)["token"]
    tx = _post_tx(client, token)
    upload = client.post(
        f"/api/transactions/{tx['id']}/receipt",
        headers=auth_headers(token),
        files={"file": ("小票.png", PNG_BYTES, "image/png")},
    )
    assert upload.status_code == 200, upload.text
    assert upload.json()["has_receipt"] is True

    got = client.get(f"/api/transactions/{tx['id']}/receipt", headers=auth_headers(token))
    assert got.status_code == 200
    assert got.headers["content-type"].startswith("image/png")
    assert got.content == PNG_BYTES

    # 列表里带 has_receipt 标记
    items = list_transactions(client, token)["items"]
    assert items[0]["has_receipt"] is True


def test_receipt_rejects_bad_type_and_oversize(client: TestClient) -> None:
    token = register(client)["token"]
    tx = _post_tx(client, token)

    bad = client.post(
        f"/api/transactions/{tx['id']}/receipt",
        headers=auth_headers(token),
        files={"file": ("x.txt", b"hello", "text/plain")},
    )
    assert bad.status_code == 400, bad.text
    assert bad.json()["code"] == "receipt.unsupported_type"

    huge = client.post(
        f"/api/transactions/{tx['id']}/receipt",
        headers=auth_headers(token),
        files={"file": ("big.png", b"\x00" * (4 * 1024 * 1024 + 1), "image/png")},
    )
    assert huge.status_code == 413, huge.text
    assert huge.json()["code"] == "receipt.too_large"


def test_receipt_is_isolated_between_users(client: TestClient) -> None:
    alice = register(client)["token"]
    bob = register(client, username="bob")["token"]
    tx = _post_tx(client, alice)
    upload = client.post(
        f"/api/transactions/{tx['id']}/receipt",
        headers=auth_headers(alice),
        files={"file": ("r.png", PNG_BYTES, "image/png")},
    )
    assert upload.status_code == 200, upload.text

    assert (
        client.get(f"/api/transactions/{tx['id']}/receipt", headers=auth_headers(bob)).status_code
        == 404
    )


def test_receipt_delete_clears_flag(client: TestClient) -> None:
    token = register(client)["token"]
    tx = _post_tx(client, token)
    client.post(
        f"/api/transactions/{tx['id']}/receipt",
        headers=auth_headers(token),
        files={"file": ("r.png", PNG_BYTES, "image/png")},
    )
    deleted = client.delete(f"/api/transactions/{tx['id']}/receipt", headers=auth_headers(token))
    assert deleted.status_code == 200, deleted.text
    assert deleted.json()["has_receipt"] is False
    assert (
        client.get(f"/api/transactions/{tx['id']}/receipt", headers=auth_headers(token)).status_code
        == 404
    )
