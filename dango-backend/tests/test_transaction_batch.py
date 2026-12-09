"""批量操作：批量删除 / 批量改分类。"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from tests.helpers import (
    auth_headers,
    create_account,
    create_category,
    create_transaction,
    register,
)


def _setup(client: TestClient) -> tuple[str, dict[str, Any], dict[str, Any]]:
    data = register(client, username="batch", password="secret123")
    token = data["token"]
    account = create_account(client, token, name="现金", initial_balance=100000)
    return token, data, account


def _ids(client: TestClient, token: str) -> list[str]:
    listed = client.get("/api/transactions", headers=auth_headers(token))
    return [row["id"] for row in listed.json()["items"]]


def test_batch_delete_removes_and_reverses_balance(client: TestClient) -> None:
    token, _data, account = _setup(client)
    first = create_transaction(client, token, amount=1200, account_id=account["id"])
    second = create_transaction(client, token, amount=800, account_id=account["id"])
    keep = create_transaction(client, token, amount=500, account_id=account["id"])

    response = client.post(
        "/api/transactions/batch-delete",
        headers=auth_headers(token),
        json={"ids": [first["id"], second["id"], first["id"], "missing-id"]},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["deleted"] == 2
    assert body["skipped"] == ["missing-id"]

    remaining = _ids(client, token)
    assert remaining == [keep["id"]]
    account_after = next(
        row
        for row in client.get("/api/accounts", headers=auth_headers(token)).json()["items"]
        if row["id"] == account["id"]
    )
    # 100000 - 500（只保留 keep 那笔）
    assert account_after["balance"] == 100000 - 500


def test_batch_delete_handles_transfer_pairs(client: TestClient) -> None:
    token, _data, account = _setup(client)
    other = create_account(client, token, name="银行卡", initial_balance=0)
    transfer = create_transaction(
        client,
        token,
        tx_type="transfer",
        amount=3000,
        account_id=account["id"],
        to_account_id=other["id"],
    )
    response = client.post(
        "/api/transactions/batch-delete",
        headers=auth_headers(token),
        json={"ids": [transfer["id"]]},
    )
    assert response.json()["deleted"] == 1
    assert _ids(client, token) == []
    balances = {
        row["id"]: row["balance"]
        for row in client.get("/api/accounts", headers=auth_headers(token)).json()["items"]
    }
    assert balances[account["id"]] == 100000
    assert balances[other["id"]] == 0


def test_batch_category_updates_only_matching_rows(client: TestClient) -> None:
    token, _data, account = _setup(client)
    food = create_category(client, token, name="吃饭", kind="expense")
    salary = create_category(client, token, name="工资", kind="income")
    expense = create_transaction(client, token, amount=2600, account_id=account["id"])
    income = create_transaction(
        client, token, tx_type="income", amount=9000, account_id=account["id"]
    )
    other = create_account(client, token, name="钱包", initial_balance=0)
    transfer = create_transaction(
        client,
        token,
        tx_type="transfer",
        amount=100,
        account_id=account["id"],
        to_account_id=other["id"],
    )

    response = client.post(
        "/api/transactions/batch-category",
        headers=auth_headers(token),
        json={"ids": [expense["id"], income["id"], transfer["id"]], "category_id": food["id"]},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    # 收入与转账分类类型不匹配 → 跳过
    assert body["updated"] == 1
    assert sorted(body["skipped"]) == sorted([income["id"], transfer["id"]])

    detail = client.get(f"/api/transactions/detail/{expense['id']}", headers=auth_headers(token))
    assert detail.json()["category_id"] == food["id"]
    income_detail = client.get(
        f"/api/transactions/detail/{income['id']}", headers=auth_headers(token)
    )
    assert income_detail.json()["category_id"] in (None, "")
    assert salary["id"] != food["id"]


def test_batch_rejects_empty_or_oversized_payload(client: TestClient) -> None:
    token, _data, _account = _setup(client)
    empty = client.post(
        "/api/transactions/batch-delete", headers=auth_headers(token), json={"ids": []}
    )
    assert empty.status_code == 422, empty.text
    too_many = client.post(
        "/api/transactions/batch-delete",
        headers=auth_headers(token),
        json={"ids": [f"id-{index}" for index in range(201)]},
    )
    assert too_many.status_code == 422, too_many.text
    needs_category = client.post(
        "/api/transactions/batch-category",
        headers=auth_headers(token),
        json={"ids": ["x"], "category_id": ""},
    )
    assert needs_category.status_code == 422, needs_category.text


def test_batch_delete_visible_in_audit(client: TestClient) -> None:
    token, data, account = _setup(client)
    ledger_id = data["user"]["id"]
    tx = create_transaction(client, token, amount=700, account_id=account["id"])
    client.post(
        "/api/transactions/batch-delete",
        headers=auth_headers(token),
        json={"ids": [tx["id"]]},
    )
    audit = client.get(f"/api/ledgers/{ledger_id}/audit", headers=auth_headers(token))
    actions = [row["action"] for row in audit.json()["items"]]
    assert "transaction.batch_delete" in actions
