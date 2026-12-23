"""区间每日收支、分类小类聚合与父分类明细筛选的测试。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.helpers import (
    auth_headers,
    create_account,
    create_transaction,
    list_transactions,
    register,
)


def _category(client: TestClient, token: str, payload: dict) -> dict:
    response = client.post("/api/categories", headers=auth_headers(token), json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def test_daily_range_fills_missing_days_and_sums(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token, initial_balance=100000)
    create_transaction(
        client,
        token,
        amount=1000,
        account_id=account["id"],
        occurred_at="2024-04-05",
    )
    create_transaction(
        client,
        token,
        tx_type="income",
        amount=2000,
        account_id=account["id"],
        occurred_at="2024-04-07",
    )
    create_transaction(
        client,
        token,
        amount=500,
        account_id=account["id"],
        occurred_at="2024-05-01",
    )

    response = client.get(
        "/api/stats/daily",
        headers=auth_headers(token),
        params={"start_date": "2024-04-04", "end_date": "2024-05-02"},
    )
    assert response.status_code == 200, response.text
    body = response.json()

    assert body["start_date"] == "2024-04-04"
    assert body["end_date"] == "2024-05-02"
    assert body["expense"] == 1500
    assert body["income"] == 2000
    assert body["balance"] == 500
    assert body["count"] == 3

    # 4/4 到 5/2 共 29 天，无流水的日期补 0
    assert len(body["daily"]) == 29
    by_date = {item["date"]: item for item in body["daily"]}
    assert by_date["2024-04-04"]["expense"] == 0
    assert by_date["2024-04-05"]["expense"] == 1000
    assert by_date["2024-04-07"]["income"] == 2000
    assert by_date["2024-04-07"]["balance"] == 2000
    assert by_date["2024-05-01"]["expense"] == 500
    assert [item["date"] for item in body["daily"]][0] == "2024-04-04"
    assert [item["date"] for item in body["daily"]][-1] == "2024-05-02"


def test_daily_range_single_day(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token, initial_balance=100000)
    create_transaction(
        client,
        token,
        amount=800,
        account_id=account["id"],
        occurred_at="2024-06-10",
    )

    body = client.get(
        "/api/stats/daily",
        headers=auth_headers(token),
        params={"start_date": "2024-06-10", "end_date": "2024-06-10"},
    ).json()
    assert len(body["daily"]) == 1
    assert body["daily"][0]["expense"] == 800
    assert body["daily"][0]["count"] == 1


def test_daily_range_validation(client: TestClient) -> None:
    token = register(client)["token"]
    reversed_range = client.get(
        "/api/stats/daily",
        headers=auth_headers(token),
        params={"start_date": "2024-05-01", "end_date": "2024-04-01"},
    )
    assert reversed_range.status_code == 422

    too_long = client.get(
        "/api/stats/daily",
        headers=auth_headers(token),
        params={"start_date": "2023-01-01", "end_date": "2024-12-31"},
    )
    assert too_long.status_code == 422

    bad_format = client.get(
        "/api/stats/daily",
        headers=auth_headers(token),
        params={"start_date": "2024-4-1", "end_date": "2024-04-02"},
    )
    assert bad_format.status_code == 422


def test_daily_range_excludes_transfers_and_deleted(client: TestClient) -> None:
    token = register(client)["token"]
    source = create_account(client, token, "现金", initial_balance=10000)
    target = create_account(client, token, "银行卡", initial_balance=0)
    create_transaction(
        client,
        token,
        tx_type="transfer",
        amount=5000,
        account_id=source["id"],
        to_account_id=target["id"],
        occurred_at="2024-04-10",
    )
    removed = create_transaction(
        client,
        token,
        amount=3000,
        account_id=source["id"],
        occurred_at="2024-04-11",
    )
    client.delete(f"/api/transactions/{removed['id']}", headers=auth_headers(token))

    body = client.get(
        "/api/stats/daily",
        headers=auth_headers(token),
        params={"start_date": "2024-04-01", "end_date": "2024-04-30"},
    ).json()
    assert body["count"] == 0
    assert body["expense"] == 0


def test_category_breakdown_sub_group_carries_parent(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token, initial_balance=100000)
    parent = _category(client, token, {"name": "餐饮", "kind": "expense", "icon": "🍜"})
    child = _category(
        client,
        token,
        {
            "name": "奶茶",
            "kind": "expense",
            "icon": "🧋",
            "parent_id": parent["id"],
        },
    )

    create_transaction(
        client,
        token,
        amount=3000,
        account_id=account["id"],
        category_id=child["id"],
        occurred_at="2024-04-05",
    )
    create_transaction(
        client,
        token,
        amount=1000,
        account_id=account["id"],
        category_id=parent["id"],
        occurred_at="2024-04-06",
    )

    parent_group = client.get(
        "/api/stats/categories",
        headers=auth_headers(token),
        params={"month": "2024-04", "kind": "expense"},
    ).json()
    assert parent_group["group"] == "parent"
    assert [item["name"] for item in parent_group["items"]] == ["餐饮"]
    assert parent_group["items"][0]["amount"] == 4000

    sub_group = client.get(
        "/api/stats/categories",
        headers=auth_headers(token),
        params={"month": "2024-04", "kind": "expense", "group": "sub"},
    ).json()
    assert sub_group["group"] == "sub"
    names = [item["name"] for item in sub_group["items"]]
    assert names == ["奶茶", "餐饮"]
    assert sub_group["items"][0]["parent_id"] == parent["id"]
    assert sub_group["items"][0]["is_sub"] is True
    assert sub_group["items"][1]["is_sub"] is False


def test_transactions_filter_by_parent_category(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token, initial_balance=100000)
    parent = _category(client, token, {"name": "餐饮", "kind": "expense", "icon": "🍜"})
    child = _category(
        client,
        token,
        {
            "name": "奶茶",
            "kind": "expense",
            "icon": "🧋",
            "parent_id": parent["id"],
        },
    )
    other = _category(client, token, {"name": "交通", "kind": "expense", "icon": "🚌"})

    create_transaction(
        client,
        token,
        amount=1000,
        account_id=account["id"],
        category_id=child["id"],
        occurred_at="2024-04-05",
    )
    create_transaction(
        client,
        token,
        amount=2000,
        account_id=account["id"],
        category_id=parent["id"],
        occurred_at="2024-04-06",
    )
    create_transaction(
        client,
        token,
        amount=3000,
        account_id=account["id"],
        category_id=other["id"],
        occurred_at="2024-04-07",
    )

    filtered = list_transactions(client, token, parent_category_id=parent["id"])
    assert filtered["total"] == 2
    assert sorted(item["amount"] for item in filtered["items"]) == [1000, 2000]
