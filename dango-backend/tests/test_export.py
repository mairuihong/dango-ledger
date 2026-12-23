"""导出接口：CSV / JSON / XLSX 三种格式与月份过滤。"""

from __future__ import annotations

import json

from fastapi.testclient import TestClient

from .helpers import auth_headers, create_account, create_category, create_transaction, register


def _seed(client: TestClient) -> str:
    token = register(client)["token"]
    account = create_account(client, token, name="现金")
    other = create_account(client, token, name="储蓄卡", initial_balance=0)
    food = create_category(client, token, name="午餐", kind="expense")
    create_transaction(
        client,
        token,
        amount=3500,
        account_id=account["id"],
        category_id=food["id"],
        occurred_at="2026-03-05T12:30:00+08:00",
        note="牛肉面",
    )
    create_transaction(
        client,
        token,
        tx_type="income",
        amount=1200000,
        account_id=account["id"],
        occurred_at="2026-03-01T09:00:00+08:00",
        note="工资",
    )
    # 转账：导出只留转出行，转入行要排除掉
    create_transaction(
        client,
        token,
        tx_type="transfer",
        amount=50000,
        account_id=account["id"],
        to_account_id=other["id"],
        occurred_at="2026-03-06T10:00:00+08:00",
        note="存钱",
    )
    return token


def test_export_csv_has_bom_and_signed_amounts(client: TestClient) -> None:
    token = _seed(client)
    response = client.get("/api/export?format=csv&month=2026-03", headers=auth_headers(token))
    assert response.status_code == 200
    assert response.content.startswith(b"\xef\xbb\xbf")
    assert response.headers["content-type"].startswith("text/csv")
    assert "filename*=UTF-8''dango-ledger-2026-03.csv" in response.headers["content-disposition"]

    body = response.content.decode("utf-8-sig")
    lines = body.strip().splitlines()
    assert lines[0].startswith("日期,类型,金额,分类,账户,转入账户,备注,创建时间")
    assert len(lines) == 4, body
    assert "-35.00" in body
    assert "12000.00" in body
    # 转入账户列只在转账行有值，转出的负金额也照实写
    assert "-500.00" in body
    assert "午餐" in body
    assert "工资" not in body.splitlines()[0]


def test_export_json_snapshot_shape(client: TestClient) -> None:
    token = _seed(client)
    response = client.get("/api/export?format=json", headers=auth_headers(token))
    assert response.status_code == 200
    payload = json.loads(response.content.decode("utf-8"))
    assert payload["month"] == ""
    assert len(payload["transactions"]) == 3
    first = payload["transactions"][0]
    assert set(first) >= {"id", "type", "amount", "occurred_at", "note", "account", "category"}
    # accounts / budgets 一并导出，方便原样回灌
    assert [item["name"] for item in payload["accounts"]] == ["现金", "储蓄卡"]
    assert payload["budgets"] == []


def test_export_xlsx_is_zip_workbook(client: TestClient) -> None:
    token = _seed(client)
    response = client.get("/api/export?format=xlsx&month=2026-03", headers=auth_headers(token))
    assert response.status_code == 200
    assert response.content.startswith(b"PK")
    assert "spreadsheetml" in response.headers["content-type"]
    assert "dango-ledger-2026-03.xlsx" in response.headers["content-disposition"]


def test_export_month_filter_excludes_other_months(client: TestClient) -> None:
    token = _seed(client)
    response = client.get("/api/export?format=csv&month=2026-04", headers=auth_headers(token))
    assert response.status_code == 200
    assert len(response.content.decode("utf-8-sig").strip().splitlines()) == 1


def test_export_rejects_bad_month(client: TestClient) -> None:
    token = _seed(client)
    response = client.get("/api/export?format=csv&month=2026-3", headers=auth_headers(token))
    assert response.status_code == 422


def test_export_requires_login(client: TestClient) -> None:
    assert client.get("/api/export?format=csv").status_code == 401
