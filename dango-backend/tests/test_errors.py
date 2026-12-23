"""错误码契约测试。

每个业务错误都返回 {detail, code, params}：
- detail 是中文兜底文案，兼容旧客户端与日志；
- code 是稳定标识，前端据此 t('error.' + code)；
- params 只放少量插值参数（当前只有 422 的 field）。
"""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.helpers import (
    auth_headers,
    create_account,
    create_category,
    create_transaction,
    find_category,
    register,
)


def test_unauthorized_returns_code_and_challenge(client: TestClient) -> None:
    response = client.get("/api/accounts")
    assert response.status_code == 401
    body = response.json()
    assert body["code"] == "auth.required"
    assert body["params"] == {}
    assert body["detail"] == "未登录或登录已过期"
    assert response.headers["www-authenticate"] == "Bearer"


def test_invalid_token_code(client: TestClient) -> None:
    response = client.get("/api/accounts", headers=auth_headers("not-a-token"))
    assert response.status_code == 401
    assert response.json()["code"] == "auth.token_invalid"


def test_wrong_password_code(client: TestClient) -> None:
    register(client)
    response = client.post(
        "/api/auth/login",
        json={"username": "alice", "password": "wrong-password"},
    )
    assert response.status_code == 401
    body = response.json()
    assert body["code"] == "auth.invalid_credentials"
    assert body["detail"] == "用户名或邮箱或密码错误"


def test_duplicate_username_code(client: TestClient) -> None:
    register(client)
    response = client.post(
        "/api/auth/register",
        json={"username": "alice", "password": "secret123"},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "auth.username_taken"


def test_account_not_found_code(client: TestClient) -> None:
    token = register(client)["token"]
    response = client.put(
        "/api/accounts/missing-account",
        headers=auth_headers(token),
        json={"name": "零钱"},
    )
    assert response.status_code == 404
    body = response.json()
    assert body["code"] == "account.not_found"
    assert body["detail"] == "账户不存在"


def test_account_with_transactions_code(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token)
    create_transaction(client, token, account_id=account["id"])
    response = client.delete(f"/api/accounts/{account['id']}", headers=auth_headers(token))
    assert response.status_code == 409
    assert response.json()["code"] == "account.has_transactions"


def test_category_name_taken_code(client: TestClient) -> None:
    token = register(client)["token"]
    create_category(client, token, "重复分类")
    response = client.post(
        "/api/categories",
        headers=auth_headers(token),
        json={"name": "重复分类", "kind": "expense", "icon": "x", "color": "#000000"},
    )
    assert response.status_code == 409
    assert response.json()["code"] == "category.name_taken"


def test_system_category_readonly_code(client: TestClient) -> None:
    token = register(client)["token"]
    category = find_category(client, token, "餐饮", "expense")
    response = client.delete(f"/api/categories/{category['id']}", headers=auth_headers(token))
    assert response.status_code == 403
    assert response.json()["code"] == "category.system_readonly"


def test_transaction_not_found_code(client: TestClient) -> None:
    token = register(client)["token"]
    response = client.delete("/api/transactions/missing-tx", headers=auth_headers(token))
    assert response.status_code == 404
    assert response.json()["code"] == "transaction.not_found"


def test_transfer_same_account_code(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token)
    response = client.post(
        "/api/transactions",
        headers=auth_headers(token),
        json={
            "type": "transfer",
            "amount": 100,
            "account_id": account["id"],
            "to_account_id": account["id"],
        },
    )
    assert response.status_code == 400
    assert response.json()["code"] == "transaction.transfer_same_account"


def test_filter_range_code(client: TestClient) -> None:
    token = register(client)["token"]
    response = client.get(
        "/api/transactions",
        headers=auth_headers(token),
        params={"min_amount": 500, "max_amount": 100},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "transaction.amount_range_invalid"


def test_validation_error_has_code_and_field(client: TestClient) -> None:
    token = register(client)["token"]
    response = client.post(
        "/api/transactions",
        headers=auth_headers(token),
        json={"type": "expense", "amount": -1, "account_id": "missing"},
    )
    assert response.status_code == 422
    body = response.json()
    assert body["code"] == "validation.invalid"
    assert body["params"]["field"]
    assert body["errors"]
    assert body["detail"].startswith("参数校验失败")
