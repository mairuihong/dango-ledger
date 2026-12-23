"""编辑流水扩展能力：改账户 / 改类型 / 改币种 / 乐观锁，以及常用备注重命名。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.helpers import (
    auth_headers,
    create_account,
    create_transaction,
    find_category,
    get_account,
    register,
)


def _setup(client: TestClient):
    token = register(client)["token"]
    source = create_account(client, token, "现金", "cash", 10000)
    target = create_account(client, token, "银行卡", "bank", 0)
    expense = find_category(client, token, "餐饮", "expense")
    income = find_category(client, token, "工资", "income")
    return token, source, target, expense, income


def _put(client: TestClient, token: str, tx_id: str, body: dict) -> dict:
    response = client.put(
        f"/api/transactions/{tx_id}",
        headers=auth_headers(token),
        json=body,
    )
    return response


def test_edit_rebinds_account_and_moves_balance(client: TestClient) -> None:
    token, source, target, expense, _ = _setup(client)
    created = create_transaction(
        client,
        token,
        tx_type="expense",
        amount=3000,
        account_id=source["id"],
        category_id=expense["id"],
    )
    assert get_account(client, token, source["id"])["balance"] == 7000

    response = _put(client, token, created["id"], {"account_id": target["id"]})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["account_id"] == target["id"]
    # 旧账户全额冲回，新账户承担这笔支出
    assert get_account(client, token, source["id"])["balance"] == 10000
    assert get_account(client, token, target["id"])["balance"] == -3000


def test_edit_type_switches_sign_and_clears_category(client: TestClient) -> None:
    token, source, _, expense, _ = _setup(client)
    created = create_transaction(
        client,
        token,
        tx_type="expense",
        amount=3000,
        account_id=source["id"],
        category_id=expense["id"],
    )
    response = _put(client, token, created["id"], {"type": "income"})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["type"] == "income"
    # 旧分类是支出分类，改类型后自动清空，避免类型与分类冲突
    assert body["category_id"] is None
    assert get_account(client, token, source["id"])["balance"] == 13000


def test_edit_type_with_matching_category(client: TestClient) -> None:
    token, source, _, _, income = _setup(client)
    created = create_transaction(
        client,
        token,
        tx_type="expense",
        amount=2000,
        account_id=source["id"],
    )
    response = _put(
        client,
        token,
        created["id"],
        {"type": "income", "category_id": income["id"]},
    )
    assert response.status_code == 200, response.text
    assert response.json()["category_name"] == "工资"
    assert get_account(client, token, source["id"])["balance"] == 12000


def test_edit_rejects_stale_updated_at(client: TestClient) -> None:
    token, source, _, expense, _ = _setup(client)
    created = create_transaction(
        client,
        token,
        tx_type="expense",
        amount=3000,
        account_id=source["id"],
        category_id=expense["id"],
    )
    stale = _put(
        client,
        token,
        created["id"],
        {"amount": 4000, "expected_updated_at": "1999-01-01T00:00:00+08:00"},
    )
    assert stale.status_code == 409
    assert stale.json()["code"] == "transaction.version_conflict"

    fresh = _put(
        client,
        token,
        created["id"],
        {"amount": 4000, "expected_updated_at": created["updated_at"]},
    )
    assert fresh.status_code == 200, fresh.text
    assert fresh.json()["amount"] == 4000


def test_transfer_cannot_change_account(client: TestClient) -> None:
    token, source, target, _, _ = _setup(client)
    created = create_transaction(
        client,
        token,
        tx_type="transfer",
        amount=4000,
        account_id=source["id"],
        to_account_id=target["id"],
    )
    response = _put(client, token, created["id"], {"account_id": target["id"]})
    assert response.status_code == 400
    assert response.json()["code"] == "transaction.transfer_edit_unsupported"
