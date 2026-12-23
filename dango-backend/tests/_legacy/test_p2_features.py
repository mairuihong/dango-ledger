"""P2 功能测试：记账模板 / 借还 / 储蓄目标 / 汇率与多币种 / 信用卡 / 预算结转 / 多张小票。"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from tests.helpers import (
    auth_headers,
    create_account,
    create_transaction,
    get_account,
    month_key,
    register,
)


def _code(response: Any) -> str:
    return str(response.json().get("code") or "")


def test_templates_crud_and_use(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token, name="工资卡", type_="bank", initial_balance=500000)
    created = client.post(
        "/api/templates",
        headers=auth_headers(token),
        json={
            "name": "早餐",
            "type": "expense",
            "amount": 1500,
            "account_id": account["id"],
            "note": "豆浆油条",
        },
    )
    assert created.status_code == 200, created.text
    template = created.json()
    assert template["name"] == "早餐"
    assert template["account_name"] == "工资卡"

    listed = client.get("/api/templates", headers=auth_headers(token)).json()
    assert listed["total"] == 1
    assert listed["items"][0]["amount"] == 1500

    used = client.post(f"/api/templates/{template['id']}/use", headers=auth_headers(token))
    assert used.status_code == 200, used.text
    assert used.json()["use_count"] == 1

    # 套用模板只累计次数，不产生流水
    assert client.get("/api/transactions", headers=auth_headers(token)).json()["total"] == 0

    duplicated = client.post(
        "/api/templates",
        headers=auth_headers(token),
        json={"name": "早餐", "type": "expense", "amount": 2000},
    )
    assert duplicated.status_code == 409
    assert _code(duplicated) == "template.name_exists"

    renamed = client.put(
        f"/api/templates/{template['id']}",
        headers=auth_headers(token),
        json={"name": "早点"},
    )
    assert renamed.status_code == 200, renamed.text
    assert renamed.json()["name"] == "早点"

    removed = client.delete(f"/api/templates/{template['id']}", headers=auth_headers(token))
    assert removed.status_code == 200
    assert client.get("/api/templates", headers=auth_headers(token)).json()["total"] == 0


def test_debt_lending_and_settlement(client: TestClient) -> None:
    token = register(client)["token"]
    created = client.post(
        "/api/debts",
        headers=auth_headers(token),
        json={
            "direction": "lending",
            "counterparty": "小王",
            "principal": 10000,
            "occurred_at": "2024-04-01",
            "due_date": "2099-05-01",
        },
    )
    assert created.status_code == 200, created.text
    debt = created.json()
    assert debt["remaining"] == 10000
    assert debt["status"] == "open"

    listed = client.get("/api/debts", headers=auth_headers(token)).json()
    assert listed["receivable"] == 10000
    assert listed["payable"] == 0

    settled = client.post(
        f"/api/debts/{debt['id']}/settlements",
        headers=auth_headers(token),
        json={"amount": 4000},
    )
    assert settled.status_code == 200, settled.text
    assert settled.json()["settled_amount"] == 4000
    assert settled.json()["remaining"] == 6000

    over = client.post(
        f"/api/debts/{debt['id']}/settlements",
        headers=auth_headers(token),
        json={"amount": 7000},
    )
    assert over.status_code == 400
    assert _code(over) == "debt.over_settle"

    status_open = client.get(
        "/api/debts",
        headers=auth_headers(token),
        params={"status": "open"},
    ).json()
    assert status_open["total"] == 1
    status_settled = client.get(
        "/api/debts",
        headers=auth_headers(token),
        params={"status": "settled"},
    ).json()
    assert status_settled["total"] == 0


def test_debt_borrowing_counts_payable(client: TestClient) -> None:
    token = register(client)["token"]
    client.post(
        "/api/debts",
        headers=auth_headers(token),
        json={"direction": "borrowing", "counterparty": "老李", "principal": 5000},
    )
    listed = client.get("/api/debts", headers=auth_headers(token)).json()
    assert listed["payable"] == 5000
    assert listed["receivable"] == 0


def test_goal_deposit_progress_and_archive(client: TestClient) -> None:
    token = register(client)["token"]
    created = client.post(
        "/api/goals",
        headers=auth_headers(token),
        json={"name": "换电脑", "target_amount": 100000, "due_date": "2024-12-31"},
    )
    assert created.status_code == 200, created.text
    goal = created.json()
    assert goal["progress"] == 0

    deposited = client.post(
        f"/api/goals/{goal['id']}/deposit",
        headers=auth_headers(token),
        json={"amount": 30000},
    )
    assert deposited.status_code == 200, deposited.text
    assert deposited.json()["saved_amount"] == 30000
    assert deposited.json()["progress"] == 30

    withdrawn = client.post(
        f"/api/goals/{goal['id']}/deposit",
        headers=auth_headers(token),
        json={"amount": -5000},
    )
    assert withdrawn.json()["saved_amount"] == 25000

    zero = client.post(
        f"/api/goals/{goal['id']}/deposit",
        headers=auth_headers(token),
        json={"amount": 0},
    )
    assert zero.status_code == 422

    archived = client.put(
        f"/api/goals/{goal['id']}",
        headers=auth_headers(token),
        json={"archived": True},
    )
    assert archived.status_code == 200
    assert archived.json()["archived"] is True

    visible = client.get("/api/goals", headers=auth_headers(token)).json()
    assert visible["total"] == 0
    all_goals = client.get(
        "/api/goals",
        headers=auth_headers(token),
        params={"include_archived": True},
    ).json()
    assert all_goals["total"] == 1


def test_fx_rates_default_and_update(client: TestClient) -> None:
    token = register(client)["token"]
    payload = client.get("/api/fx", headers=auth_headers(token)).json()
    codes = {item["code"]: item["rate"] for item in payload["items"]}
    assert payload["base"] == "CNY"
    assert codes["CNY"] == 1.0
    assert codes["USD"] > 0

    updated = client.put(
        "/api/fx/USD",
        headers=auth_headers(token),
        json={"rate": 7.2},
    )
    assert updated.status_code == 200, updated.text
    after = client.get("/api/fx", headers=auth_headers(token)).json()
    assert {item["code"]: item["rate"] for item in after["items"]}["USD"] == 7.2

    locked = client.put("/api/fx/CNY", headers=auth_headers(token), json={"rate": 2.0})
    assert locked.status_code == 400
    assert _code(locked) == "fx.base_locked"


def test_foreign_currency_transaction_uses_base_amount(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token, initial_balance=100000)

    created = client.post(
        "/api/transactions",
        headers=auth_headers(token),
        json={
            "type": "expense",
            "currency": "USD",
            "amount": 1,
            "original_amount": 1000,
            "rate": 7.2,
            "account_id": account["id"],
            "note": "iCloud",
        },
    )
    assert created.status_code == 200, created.text
    tx = created.json()
    # 10 美元 × 7.2 = 72 元，后端以原币 × 汇率为准
    assert tx["amount"] == 7200
    assert tx["currency"] == "USD"
    assert tx["original_amount"] == 1000
    assert tx["rate"] == 7.2

    after = get_account(client, token, account["id"])
    assert after["balance"] == 100000 - 7200

    missing_rate = client.post(
        "/api/transactions",
        headers=auth_headers(token),
        json={"type": "expense", "currency": "USD", "amount": 1, "original_amount": 1000},
    )
    assert missing_rate.status_code == 422

    transfer = client.post(
        "/api/transactions",
        headers=auth_headers(token),
        json={
            "type": "transfer",
            "currency": "USD",
            "original_amount": 100,
            "rate": 7.2,
            "amount": 720,
            "account_id": "x",
            "to_account_id": "y",
        },
    )
    assert transfer.status_code == 400
    assert _code(transfer) == "transaction.fx_not_allowed"


def test_credit_account_limits(client: TestClient) -> None:
    token = register(client)["token"]
    created = client.post(
        "/api/accounts",
        headers=auth_headers(token),
        json={
            "name": "招行信用卡",
            "type": "credit",
            "initial_balance": 0,
            "credit_limit": 500000,
            "bill_day": 5,
            "due_day": 20,
            "currency": "CNY",
        },
    )
    assert created.status_code == 200, created.text
    account = created.json()
    assert account["credit_limit"] == 500000
    assert account["credit_used"] == 0
    assert account["credit_available"] == 500000
    assert account["bill_day"] == 5
    assert account["due_day"] == 20

    create_transaction(
        client,
        token,
        tx_type="expense",
        amount=80000,
        account_id=account["id"],
    )
    after = get_account(client, token, account["id"])
    assert after["balance"] == -80000
    assert after["credit_used"] == 80000
    assert after["credit_available"] == 420000


def test_budget_rollover_carries_unused_amount(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token, initial_balance=500000)
    previous = month_key(-1)
    current = month_key(0)

    client.put(
        "/api/budgets",
        headers=auth_headers(token),
        json={"month": previous, "amount": 100000, "rollover": True},
    )
    create_transaction(
        client,
        token,
        tx_type="expense",
        amount=20000,
        account_id=account["id"],
        occurred_at=f"{previous}-10",
    )
    client.put(
        "/api/budgets",
        headers=auth_headers(token),
        json={"month": current, "amount": 100000},
    )

    body = client.get(
        "/api/budgets",
        headers=auth_headers(token),
        params={"month": current},
    ).json()
    assert body["rollover"] is False
    assert body["carry_in"] == 80000
    assert body["available"] == 180000

    # 上月没开结转时，本月不会拿到结余
    client.put(
        "/api/budgets",
        headers=auth_headers(token),
        json={"month": previous, "amount": 100000, "rollover": False},
    )
    body2 = client.get(
        "/api/budgets",
        headers=auth_headers(token),
        params={"month": current},
    ).json()
    assert body2["carry_in"] == 0
    assert body2["available"] == 100000


def test_overview_budget_alert_after_rolling(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token, initial_balance=500000)
    current = month_key(0)
    client.put(
        "/api/budgets",
        headers=auth_headers(token),
        json={"month": current, "amount": 100000},
    )
    create_transaction(
        client,
        token,
        tx_type="expense",
        amount=85000,
        account_id=account["id"],
        occurred_at=f"{current}-01",
    )
    overview = client.get(
        "/api/stats/overview",
        headers=auth_headers(token),
        params={"month": current},
    ).json()
    budget = overview["budget"]
    assert budget["alert"] == "near"
    assert budget["remaining"] == 15000


def test_multi_receipts_crud(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token)
    tx = create_transaction(client, token, amount=2000, account_id=account["id"])
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 64

    first = client.post(
        f"/api/transactions/{tx['id']}/receipts",
        headers=auth_headers(token),
        files={"file": ("a.png", png, "image/png")},
    )
    assert first.status_code == 200, first.text
    first_id = first.json()["item"]["id"]

    second = client.post(
        f"/api/transactions/{tx['id']}/receipts",
        headers=auth_headers(token),
        files={"file": ("b.png", png, "image/png")},
    )
    assert second.status_code == 200
    second_id = second.json()["item"]["id"]

    listed = client.get(
        f"/api/transactions/{tx['id']}/receipts",
        headers=auth_headers(token),
    ).json()
    assert listed["total"] == 2

    # 第一张自动成为列表封面
    assert (
        client.get(
            f"/api/transactions/{tx['id']}/receipt",
            headers=auth_headers(token),
        ).status_code
        == 200
    )

    fetched = client.get(
        f"/api/transactions/{tx['id']}/receipts/{second_id}/file",
        headers=auth_headers(token),
    )
    assert fetched.status_code == 200
    assert fetched.content == png

    client.delete(
        f"/api/transactions/{tx['id']}/receipts/{first_id}",
        headers=auth_headers(token),
    )
    listed_after = client.get(
        f"/api/transactions/{tx['id']}/receipts",
        headers=auth_headers(token),
    ).json()
    assert listed_after["total"] == 1
    assert listed_after["items"][0]["id"] == second_id

    bad_type = client.post(
        f"/api/transactions/{tx['id']}/receipts",
        headers=auth_headers(token),
        files={"file": ("c.txt", b"hello", "text/plain")},
    )
    assert bad_type.status_code == 400
    assert _code(bad_type) == "receipt.unsupported_type"
