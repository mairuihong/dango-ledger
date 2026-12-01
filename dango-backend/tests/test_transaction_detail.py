"""测试编辑页单条流水接口（GET /api/transactions/detail/{id}）。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.helpers import auth_headers, create_account, create_transaction, register


def _detail(client: TestClient, token: str, tx_id: str) -> object:
    return client.get(f"/api/transactions/detail/{tx_id}", headers=auth_headers(token))


def test_detail_returns_single_transaction_with_tags(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token)
    tx = create_transaction(
        client,
        token,
        account_id=account["id"],
        amount=4321,
        note="编辑页回填",
        tags=["同事", "聚餐"],
    )

    response = _detail(client, token, tx["id"])
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["id"] == tx["id"]
    assert body["amount"] == 4321
    assert body["note"] == "编辑页回填"
    assert sorted(body["tags"]) == ["同事", "聚餐"]


def test_detail_unknown_id_returns_404(client: TestClient) -> None:
    token = register(client)["token"]
    response = _detail(client, token, "does-not-exist")
    assert response.status_code == 404
    assert response.json()["code"] == "transaction.not_found"


def test_detail_soft_deleted_returns_404(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token)
    tx = create_transaction(client, token, account_id=account["id"])
    deleted = client.delete(f"/api/transactions/{tx['id']}", headers=auth_headers(token))
    assert deleted.status_code == 200, deleted.text

    response = _detail(client, token, tx["id"])
    assert response.status_code == 404


def test_detail_isolated_between_users(client: TestClient) -> None:
    alice = register(client, username="alice")["token"]
    account = create_account(client, alice)
    tx = create_transaction(client, alice, account_id=account["id"])

    bob = register(client, username="bob")["token"]
    response = _detail(client, bob, tx["id"])
    assert response.status_code == 404
