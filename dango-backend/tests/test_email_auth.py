"""邮箱注册 / 绑定已有账号。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.helpers import auth_headers, register

EMAIL = "alice@example.com"


def send_code(client: TestClient, email: str = EMAIL) -> dict:
    response = client.post("/api/auth/email/code", json={"email": email})
    assert response.status_code == 200, response.text
    return response.json()


def verify(client: TestClient, code: str, email: str = EMAIL) -> dict:
    return client.post("/api/auth/email/verify", json={"email": email, "code": code})


def signup(client: TestClient, username: str = "email_user", email: str = EMAIL) -> dict:
    data = send_code(client, email)
    verified = verify(client, data["dev_code"], email)
    assert verified.status_code == 200, verified.text
    token = verified.json()["email_token"]
    response = client.post(
        "/api/auth/email/register",
        json={"email_token": token, "username": username, "password": "secret123"},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_email_code_sends_and_returns_dev_code(client: TestClient, email_outbox) -> None:
    data = send_code(client)
    assert data["ok"] is True
    assert data["expires_in"] == 300
    assert data["resend_after"] == 60
    assert len(data["dev_code"]) == 6
    assert email_outbox.sent[0]["email"] == EMAIL
    assert email_outbox.sent[0]["code"] == data["dev_code"]


def test_email_code_normalizes_country_code(client: TestClient, email_outbox) -> None:
    send_code(client, "  Alice@Example.COM  ")
    assert email_outbox.sent[0]["email"] == EMAIL


def test_email_code_rejects_invalid_email(client: TestClient) -> None:
    response = client.post("/api/auth/email/code", json={"email": "not-an-email"})
    assert response.status_code == 400
    assert response.json()["code"] == "auth.email_invalid"


def test_email_code_has_cooldown(client: TestClient) -> None:
    send_code(client)
    second = client.post("/api/auth/email/code", json={"email": EMAIL})
    assert second.status_code == 429
    assert second.json()["code"] == "auth.email_code_cooldown"
    assert second.json()["params"]["seconds"] > 0
    assert "Retry-After" in second.headers


def test_wrong_code_counts_attempts(client: TestClient) -> None:
    data = send_code(client)
    wrong = "000000" if data["dev_code"] != "000000" else "111111"
    response = verify(client, wrong)
    assert response.status_code == 400
    assert response.json()["code"] == "auth.email_code_invalid"
    assert response.json()["params"]["remaining"] == 4
    # 校验失败不消费验证码，正确码仍然可用
    assert verify(client, data["dev_code"]).status_code == 200


def test_verify_returns_email_token_and_suggested_username(client: TestClient) -> None:
    data = send_code(client)
    response = verify(client, data["dev_code"])
    assert response.status_code == 200
    body = response.json()
    assert body["email"] == EMAIL
    assert body["email_masked"] == "al***@example.com"
    assert body["suggested_username"].startswith("dango")
    assert body["email_token"]


def test_expired_code_is_rejected(client: TestClient, db) -> None:
    data = send_code(client)
    db.execute("UPDATE email_verifications SET expires_at = '2000-01-01T00:00:00+00:00'")
    response = verify(client, data["dev_code"])
    assert response.status_code == 400
    assert response.json()["code"] == "auth.email_code_expired"


def test_register_with_email_creates_account(client: TestClient) -> None:
    body = signup(client)
    assert body["user"]["username"] == "email_user"
    assert body["user"]["email_masked"] == "al***@example.com"
    token = body["token"]
    me = client.get("/api/auth/me", headers=auth_headers(token))
    assert me.status_code == 200
    assert me.json()["email_masked"] == "al***@example.com"
    # 用户名 + 密码仍可登录
    login = client.post("/api/auth/login", json={"username": "email_user", "password": "secret123"})
    assert login.status_code == 200


def test_register_with_email_rejects_taken_username(client: TestClient) -> None:
    register(client, username="alice")
    data = send_code(client)
    token = verify(client, data["dev_code"]).json()["email_token"]
    response = client.post(
        "/api/auth/email/register",
        json={"email_token": token, "username": "alice", "password": "secret123"},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "auth.username_taken"


def test_code_request_rejects_bound_email(client: TestClient) -> None:
    signup(client)
    response = client.post("/api/auth/email/code", json={"email": EMAIL})
    assert response.status_code == 409
    assert response.json()["code"] == "auth.email_already_bound"
    assert response.json()["params"]["username"] == "em***"


def test_register_rejects_invalid_email_token(client: TestClient) -> None:
    response = client.post(
        "/api/auth/email/register",
        json={"email_token": "not-a-token", "username": "bob", "password": "secret123"},
    )
    assert response.status_code == 401
    assert response.json()["code"] == "auth.email_token_invalid"


def test_bind_email_to_existing_account(client: TestClient) -> None:
    register(client, username="alice")
    data = send_code(client)
    token = verify(client, data["dev_code"]).json()["email_token"]
    response = client.post(
        "/api/auth/email/bind",
        json={"email_token": token, "username": "alice", "password": "secret123"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["user"]["email_masked"] == "al***@example.com"


def test_bind_rejects_wrong_password(client: TestClient) -> None:
    register(client, username="alice")
    data = send_code(client)
    token = verify(client, data["dev_code"]).json()["email_token"]
    response = client.post(
        "/api/auth/email/bind",
        json={"email_token": token, "username": "alice", "password": "wrong-pass"},
    )
    assert response.status_code == 401
    assert response.json()["code"] == "auth.invalid_credentials"


def test_bind_rejects_account_with_other_email_by_default(client: TestClient) -> None:
    signup(client, username="email_user", email="bob@example.com")
    data = send_code(client)
    token = verify(client, data["dev_code"]).json()["email_token"]
    response = client.post(
        "/api/auth/email/bind",
        json={"email_token": token, "username": "email_user", "password": "secret123"},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "auth.email_bind_conflict"
    assert response.json()["params"]["username"] == "email_user"
    # 旧邮箱仍然有效，账号没有被改写
    assert (
        client.post(
            "/api/auth/login",
            json={"identifier": "bob@example.com", "password": "secret123"},
        ).status_code
        == 200
    )


def test_bind_replaces_existing_email_when_allowed(client: TestClient) -> None:
    signup(client, username="email_user", email="bob@example.com")
    data = send_code(client)
    token = verify(client, data["dev_code"]).json()["email_token"]
    response = client.post(
        "/api/auth/email/bind",
        json={
            "email_token": token,
            "username": "email_user",
            "password": "secret123",
            "replace_existing": True,
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["user"]["email_masked"] == "al***@example.com"
    # 旧邮箱立即失效，新邮箱可以直接登录
    assert (
        client.post(
            "/api/auth/login",
            json={"identifier": "bob@example.com", "password": "secret123"},
        ).status_code
        == 401
    )
    assert (
        client.post(
            "/api/auth/login",
            json={"identifier": "alice@example.com", "password": "secret123"},
        ).status_code
        == 200
    )


def test_verify_blocks_after_max_attempts(client: TestClient) -> None:
    data = send_code(client)
    wrong = "000000" if data["dev_code"] != "000000" else "111111"
    for _ in range(5):
        verify(client, wrong)
    blocked = verify(client, data["dev_code"])
    assert blocked.status_code == 429
    assert blocked.json()["code"] == "auth.email_code_attempts"


def test_login_accepts_email_case_insensitively(client: TestClient) -> None:
    signup(client)
    response = client.post(
        "/api/auth/login",
        json={"identifier": "ALICE@EXAMPLE.COM", "password": "secret123"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["user"]["username"] == "email_user"


def test_login_accepts_legacy_username_field_with_email(client: TestClient) -> None:
    signup(client)
    response = client.post(
        "/api/auth/login",
        json={"username": "alice@example.com", "password": "secret123"},
    )
    assert response.status_code == 200, response.text


def test_login_accepts_username_identifier(client: TestClient) -> None:
    signup(client)
    response = client.post(
        "/api/auth/login",
        json={"identifier": "email_user", "password": "secret123"},
    )
    assert response.status_code == 200, response.text


def test_login_rejects_unknown_identifier_with_generic_error(client: TestClient) -> None:
    response = client.post(
        "/api/auth/login",
        json={"identifier": "nobody@example.com", "password": "secret123"},
    )
    assert response.status_code == 401
    assert response.json()["code"] == "auth.invalid_credentials"


def test_register_rejects_at_in_username(client: TestClient) -> None:
    response = client.post(
        "/api/auth/register",
        json={"username": "a@example.com", "password": "secret123"},
    )
    assert response.status_code == 422


def test_email_register_normalizes_case(client: TestClient) -> None:
    data = send_code(client, "Alice@Example.COM")
    verified = verify(client, data["dev_code"], "Alice@Example.COM")
    assert verified.status_code == 200, verified.text
    token = verified.json()["email_token"]
    response = client.post(
        "/api/auth/email/register",
        json={"email_token": token, "username": "alice", "password": "secret123"},
    )
    assert response.status_code == 200, response.text
    assert response.json()["user"]["email_masked"] == "al***@example.com"
