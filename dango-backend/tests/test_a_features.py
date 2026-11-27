"""测试 A 组功能：导入 / 周期 / 标签 / 回收站 / 分类预算 / 年度报告 / 导出 / 注销。"""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from tests.helpers import (
    auth_headers,
    create_account,
    create_category,
    create_transaction,
    find_category,
    get_account,
    list_transactions,
    register,
)

BILL = "\n".join(
    [
        "支付宝交易记录明细查询",
        "交易时间,交易分类,交易对方,商品说明,收/支,金额,收/付款方式,交易状态,交易订单号",
        "2024-04-01 12:30:00,餐饮美食,牛肉面店,牛肉面,支出,32.00,微信钱包,交易成功,2024040122001234567890",
        "2024-04-02 08:15:00,交通出行,地铁,地铁票,支出,8.80,余额,交易成功,2024040222009876543210",
        "2024-04-03 10:00:00,购物,淘宝,耳机,支出,259.00,余额,交易关闭,2024040322005566778899",
        "2024-04-05 09:00:00,工资,公司,工资,收入,15000.00,银行卡,交易成功,2024040522011122233344",
    ]
)


def _preview(client: TestClient, token: str) -> dict:
    response = client.post(
        "/api/imports/preview",
        headers=auth_headers(token),
        json={"content": BILL, "format": "auto"},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_import_preview_parses_alipay(client: TestClient) -> None:
    token = register(client)["token"]
    payload = _preview(client, token)
    assert payload["format"] == "alipay"
    assert payload["counts"] == {"rows": 4, "importable": 3, "duplicates": 0, "skipped": 1}
    reasons = [row["reason"] for row in payload["rows"] if row["status"] == "skip"]
    assert reasons == ["refunded_or_closed"]
    amounts = [row["amount"] for row in payload["rows"] if row["status"] == "ok"]
    assert amounts == [3200, 880, 1500000]


def test_import_commit_is_idempotent(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token, initial_balance=10000)
    preview = _preview(client, token)
    rows = [
        {
            "occurred_at": row["occurred_at"],
            "amount": row["amount"],
            "type": row["type"],
            "note": row["note"],
            "fingerprint": row["fingerprint"],
        }
        for row in preview["rows"]
        if row["status"] == "ok"
    ]

    first = client.post(
        "/api/imports/commit",
        headers=auth_headers(token),
        json={"rows": rows, "account_id": account["id"]},
    )
    assert first.status_code == 200, first.text
    assert first.json()["inserted"] == 3
    assert first.json()["skipped"] == 0

    balance = get_account(client, token, account["id"])["balance"]
    assert balance == 10000 - 3200 - 880 + 1500000

    second = client.post(
        "/api/imports/commit",
        headers=auth_headers(token),
        json={"rows": rows, "account_id": account["id"]},
    )
    assert second.json()["inserted"] == 0
    assert second.json()["skipped"] == 3
    # 重复提交不能把余额算两次
    assert get_account(client, token, account["id"])["balance"] == balance

    again = _preview(client, token)
    assert again["counts"]["duplicates"] == 3
    assert again["counts"]["importable"] == 0


def test_import_preview_requires_header(client: TestClient) -> None:
    token = register(client)["token"]
    response = client.post(
        "/api/imports/preview",
        headers=auth_headers(token),
        json={"content": "这不是账单\n只是一段文字"},
    )
    assert response.status_code == 422
    assert response.json()["code"] == "import.header_not_found"


def test_import_unknown_account(client: TestClient) -> None:
    token = register(client)["token"]
    rows = [
        {
            "occurred_at": "2024-04-01",
            "amount": 100,
            "type": "expense",
            "note": "测试",
            "fingerprint": "o:test",
        }
    ]
    response = client.post(
        "/api/imports/commit",
        headers=auth_headers(token),
        json={"rows": rows, "account_id": "missing"},
    )
    assert response.status_code == 404
    assert response.json()["code"] == "import.account_not_found"


def test_recurring_apply_is_month_idempotent(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token, initial_balance=100000)
    food = find_category(client, token, "餐饮", "expense")
    created = client.post(
        "/api/recurring",
        headers=auth_headers(token),
        json={
            "name": "房租",
            "type": "expense",
            "amount": 5000,
            "account_id": account["id"],
            "category_id": food["id"],
            "day_of_month": 5,
            "start_month": "2024-04",
        },
    )
    assert created.status_code == 200, created.text
    rule = created.json()
    assert rule["last_run_month"] is None

    applied = client.post(
        "/api/recurring/apply",
        headers=auth_headers(token),
        json={"until_month": "2024-06"},
    )
    assert applied.status_code == 200, applied.text
    assert applied.json() == {"until_month": "2024-06", "rules": 1, "created": 3, "skipped": 0}
    assert get_account(client, token, account["id"])["balance"] == 100000 - 3 * 5000

    again = client.post(
        "/api/recurring/apply",
        headers=auth_headers(token),
        json={"until_month": "2024-06"},
    )
    assert again.json()["created"] == 0
    assert again.json()["skipped"] == 0

    listed = list_transactions(client, token, month="2024-05")
    assert listed["total"] == 1
    assert listed["items"][0]["source"] == "recurring"
    assert listed["items"][0]["occurred_at"] == "2024-05-05T09:00:00"


def test_recurring_respects_end_month_and_delete(client: TestClient) -> None:
    token = register(client)["token"]
    response = client.post(
        "/api/recurring",
        headers=auth_headers(token),
        json={
            "name": "会员",
            "type": "expense",
            "amount": 1500,
            "start_month": "2024-04",
            "end_month": "2024-05",
            "day_of_month": 1,
        },
    )
    assert response.status_code == 200, response.text
    rule_id = response.json()["id"]

    applied = client.post(
        "/api/recurring/apply",
        headers=auth_headers(token),
        json={"until_month": "2024-08"},
    )
    assert applied.json()["created"] == 2

    removed = client.delete(f"/api/recurring/{rule_id}", headers=auth_headers(token))
    assert removed.status_code == 200
    assert client.get("/api/recurring", headers=auth_headers(token)).json()["items"] == []

    invalid = client.post(
        "/api/recurring",
        headers=auth_headers(token),
        json={
            "name": "错",
            "type": "expense",
            "amount": 100,
            "start_month": "2024-06",
            "end_month": "2024-05",
        },
    )
    assert invalid.status_code == 422
    assert invalid.json()["code"] == "recurring.end_month_invalid"


def test_tags_roundtrip_and_filter(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token)
    response = client.post(
        "/api/transactions",
        headers=auth_headers(token),
        json={
            "type": "expense",
            "amount": 3000,
            "account_id": account["id"],
            "note": "咖啡",
            "tags": ["#咖啡", "聚餐", "咖啡"],
        },
    )
    assert response.status_code == 200, response.text
    tx = response.json()
    assert tx["tags"] == ["咖啡", "聚餐"]

    tagged = list_transactions(client, token, tag="咖啡")
    assert tagged["total"] == 1
    assert list_transactions(client, token, tag="聚餐")["total"] == 1
    assert list_transactions(client, token, tag="不存在")["total"] == 0

    tags = client.get("/api/tags", headers=auth_headers(token)).json()["items"]
    assert tags == [{"tag": "咖啡", "count": 1}, {"tag": "聚餐", "count": 1}]

    updated = client.put(
        f"/api/transactions/{tx['id']}",
        headers=auth_headers(token),
        json={"tags": ["工作"]},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["tags"] == ["工作"]
    assert [
        item["tag"] for item in client.get("/api/tags", headers=auth_headers(token)).json()["items"]
    ] == ["工作"]


def test_tags_validation(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token)
    too_many = client.post(
        "/api/transactions",
        headers=auth_headers(token),
        json={
            "type": "expense",
            "amount": 100,
            "account_id": account["id"],
            "tags": [f"t{index}" for index in range(9)],
        },
    )
    assert too_many.status_code == 422

    too_long = client.post(
        "/api/transactions",
        headers=auth_headers(token),
        json={
            "type": "expense",
            "amount": 100,
            "account_id": account["id"],
            "tags": ["一二三四五六七八九十一二三四五六七"],
        },
    )
    assert too_long.status_code == 422


def test_trash_delete_and_restore(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token, initial_balance=10000)
    tx = create_transaction(client, token, amount=3200, account_id=account["id"])
    assert get_account(client, token, account["id"])["balance"] == 6800

    removed = client.delete(f"/api/transactions/{tx['id']}", headers=auth_headers(token))
    assert removed.status_code == 200
    assert get_account(client, token, account["id"])["balance"] == 10000

    trash = client.get("/api/transactions/deleted", headers=auth_headers(token))
    assert trash.status_code == 200, trash.text
    assert len(trash.json()["items"]) == 1
    assert trash.json()["items"][0]["id"] == tx["id"]
    assert trash.json()["items"][0]["deleted_at"]

    restored = client.post(
        f"/api/transactions/{tx['id']}/restore",
        headers=auth_headers(token),
    )
    assert restored.status_code == 200, restored.text
    assert get_account(client, token, account["id"])["balance"] == 6800
    assert (
        client.get("/api/transactions/deleted", headers=auth_headers(token)).json()["items"] == []
    )

    again = client.post(
        f"/api/transactions/{tx['id']}/restore",
        headers=auth_headers(token),
    )
    assert again.status_code == 404
    assert again.json()["code"] == "transaction.not_found"


def test_trash_trasfer_pair_restore(client: TestClient) -> None:
    token = register(client)["token"]
    source = create_account(client, token, name="工资卡", initial_balance=10000)
    target = create_account(client, token, name="钱包", initial_balance=20000)
    transfer = create_transaction(
        client,
        token,
        tx_type="transfer",
        amount=5000,
        account_id=source["id"],
        to_account_id=target["id"],
    )
    assert get_account(client, token, source["id"])["balance"] == 5000
    assert get_account(client, token, target["id"])["balance"] == 25000

    client.delete(f"/api/transactions/{transfer['id']}", headers=auth_headers(token))
    assert get_account(client, token, source["id"])["balance"] == 10000
    assert get_account(client, token, target["id"])["balance"] == 20000

    trash = client.get("/api/transactions/deleted", headers=auth_headers(token)).json()["items"]
    assert [item["type"] for item in trash] == ["transfer"]

    restored = client.post(
        f"/api/transactions/{transfer['id']}/restore",
        headers=auth_headers(token),
    )
    assert restored.status_code == 200, restored.text
    assert get_account(client, token, source["id"])["balance"] == 5000
    assert get_account(client, token, target["id"])["balance"] == 25000
    assert list_transactions(client, token, type="transfer")["total"] == 1


def test_category_budget_and_overview(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token)
    canteen = create_category(client, token, "食堂")

    total = client.put(
        "/api/budgets",
        headers=auth_headers(token),
        json={"month": "2024-04", "amount": 100000},
    )
    assert total.status_code == 200
    assert total.json()["amount"] == 100000
    assert total.json()["category_id"] is None

    item = client.put(
        "/api/budgets",
        headers=auth_headers(token),
        json={"month": "2024-04", "amount": 20000, "category_id": canteen["id"]},
    )
    assert item.status_code == 200, item.text
    assert item.json()["categories"] == [
        {
            "category_id": canteen["id"],
            "amount": 20000,
            "name": "食堂",
            "i18n_key": "",
            "icon": "🧋",
            "color": "#FF8A65",
        }
    ]

    create_transaction(
        client,
        token,
        amount=25000,
        account_id=account["id"],
        category_id=canteen["id"],
        occurred_at="2024-04-02",
    )
    overview = client.get(
        "/api/stats/overview",
        headers=auth_headers(token),
        params={"month": "2024-04"},
    ).json()
    budget = overview["budget"]
    assert budget["amount"] == 100000
    assert budget["used"] == 25000
    assert budget["remaining"] == 75000
    assert budget["ratio"] == 25.0
    assert budget["overspent"] is False
    assert budget["configured"] is True
    assert budget["category_budgets"] == [{"category_id": canteen["id"], "amount": 20000}]
    category = overview["categories"][0]
    assert category["budget"] == 20000
    assert category["budget_ratio"] == 125.0
    assert category["overspent"] is True

    cleared = client.put(
        "/api/budgets",
        headers=auth_headers(token),
        json={"month": "2024-04", "amount": 0, "category_id": canteen["id"]},
    )
    assert cleared.status_code == 200
    fetched = client.get(
        "/api/budgets",
        headers=auth_headers(token),
        params={"month": "2024-04"},
    ).json()
    assert fetched["categories"] == []
    assert fetched["amount"] == 100000


def test_category_budget_unknown(client: TestClient) -> None:
    token = register(client)["token"]
    response = client.put(
        "/api/budgets",
        headers=auth_headers(token),
        json={"month": "2024-04", "amount": 1000, "category_id": "missing"},
    )
    assert response.status_code == 404
    assert response.json()["code"] == "budget.category_not_found"


def test_annual_report(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token, initial_balance=1000000)
    food = find_category(client, token, "餐饮", "expense")
    salary = find_category(client, token, "工资", "income")
    create_transaction(
        client,
        token,
        amount=1000,
        account_id=account["id"],
        category_id=food["id"],
        occurred_at="2024-03-02",
    )
    create_transaction(
        client,
        token,
        amount=20000,
        account_id=account["id"],
        category_id=food["id"],
        occurred_at="2024-07-08",
    )
    create_transaction(
        client,
        token,
        tx_type="income",
        amount=50000,
        account_id=account["id"],
        category_id=salary["id"],
        occurred_at="2024-07-20",
    )

    payload = client.get(
        "/api/stats/annual",
        headers=auth_headers(token),
        params={"year": 2024},
    ).json()
    assert payload["year"] == 2024
    assert payload["income"] == 50000
    assert payload["expense"] == 21000
    assert payload["balance"] == 29000
    assert payload["transaction_count"] == 3
    assert len(payload["months"]) == 12
    assert payload["months"][2]["expense"] == 1000
    assert payload["months"][6]["income"] == 50000
    assert payload["months"][6]["expense"] == 20000
    assert payload["top_expense_category"]["amount"] == 21000
    assert payload["busiest_month"]["month"] == "2024-07"
    assert payload["monthly_avg_expense"] == 1750


def test_export_csv_and_json(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token)
    food = find_category(client, token, "餐饮", "expense")
    tx = create_transaction(
        client,
        token,
        amount=3200,
        account_id=account["id"],
        category_id=food["id"],
        occurred_at="2024-04-01",
        note="牛肉面",
    )
    client.put(
        f"/api/transactions/{tx['id']}",
        headers=auth_headers(token),
        json={"tags": ["午餐"]},
    )

    csv_response = client.get(
        "/api/export",
        headers=auth_headers(token),
        params={"format": "csv", "month": "2024-04"},
    )
    assert csv_response.status_code == 200, csv_response.text
    assert csv_response.content.startswith(b"\xef\xbb\xbf")
    body = csv_response.content.decode("utf-8-sig")
    lines = body.strip().splitlines()
    assert lines[0].startswith("日期,类型,金额,分类,账户")
    assert len(lines) == 2
    assert "-32.00" in lines[1]
    assert "午餐" in lines[1]
    assert "attachment" in csv_response.headers["content-disposition"]

    json_response = client.get(
        "/api/export",
        headers=auth_headers(token),
        params={"format": "json"},
    )
    payload = json.loads(json_response.content)
    assert payload["month"] == ""
    assert payload["transactions"][0]["tags"] == ["午餐"]
    assert len(payload["accounts"]) == 1


def test_delete_account_requires_confirm(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token)
    create_transaction(client, token, amount=100, account_id=account["id"])

    missing = client.request("DELETE", "/api/me", headers=auth_headers(token), json={})
    assert missing.status_code == 422

    deleted = client.request(
        "DELETE",
        "/api/me",
        headers=auth_headers(token),
        json={"confirm": "delete"},
    )
    assert deleted.status_code == 200, deleted.text
    assert deleted.json() == {"ok": True, "id": deleted.json()["id"]}

    assert client.get("/api/accounts", headers=auth_headers(token)).status_code == 401
    assert (
        client.post(
            "/api/auth/login",
            json={"username": "alice", "password": "secret123"},
        ).status_code
        == 401
    )


def test_keyword_and_tag_filter_combination(client: TestClient) -> None:
    token = register(client)["token"]
    account = create_account(client, token)
    first = create_transaction(client, token, amount=2000, account_id=account["id"], note="加班餐")
    client.put(
        f"/api/transactions/{first['id']}",
        headers=auth_headers(token),
        json={"tags": ["加班"]},
    )
    create_transaction(client, token, amount=1500, account_id=account["id"], note="早餐")

    combined = list_transactions(client, token, keyword="加班", tag="加班")
    assert combined["total"] == 1
    assert combined["items"][0]["note"] == "加班餐"
