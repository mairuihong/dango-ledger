"""JSON 快照回灌：导出 → 再导入的幂等与字段还原。"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from tests.helpers import auth_headers, register


def _token(client: TestClient, username: str = "alice") -> str:
    return register(client, username=username, password="secret123")["token"]


def _account(client: TestClient, token: str, name: str = "现金") -> dict[str, Any]:
    response = client.post(
        "/api/accounts",
        headers=auth_headers(token),
        json={"name": name, "type": "cash", "initial_balance": 100000},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _category(client: TestClient, token: str, name: str = "餐饮") -> dict[str, Any]:
    response = client.get("/api/categories", headers=auth_headers(token))
    assert response.status_code == 200, response.text
    for item in response.json():
        if item["name"] == name and item["kind"] == "expense":
            return item
    raise AssertionError(f"缺少系统分类 {name}")


def _export(client: TestClient, token: str) -> dict[str, Any]:
    response = client.get("/api/export?format=json", headers=auth_headers(token))
    assert response.status_code == 200, response.text
    return response.json()


def _upload(client: TestClient, token: str, body: bytes, *, ledger: str = "") -> dict[str, Any]:
    headers = auth_headers(token)
    if ledger:
        headers["X-Ledger-Id"] = ledger
    response = client.post(
        "/api/imports/file",
        headers=headers,
        files={"file": ("dango-ledger-all.json", body, "application/json")},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_json_snapshot_round_trip_is_idempotent(client: TestClient) -> None:
    token = _token(client)
    account = _account(client, token)
    category = _category(client, token)
    created = client.post(
        "/api/transactions",
        headers=auth_headers(token),
        json={
            "type": "expense",
            "amount": 1880,
            "account_id": account["id"],
            "category_id": category["id"],
            "note": "烧肉饭",
            "occurred_at": "2026-11-20",
        },
    )
    assert created.status_code == 200, created.text

    snapshot = _export(client, token)
    assert len(snapshot["transactions"]) == 1
    body = __import__("json").dumps(snapshot, ensure_ascii=False).encode("utf-8")

    preview = _upload(client, token, body)
    assert preview["format"] == "json"
    assert preview["counts"]["duplicates"] == 1
    assert preview["counts"]["importable"] == 0


def test_json_snapshot_restores_into_another_ledger(client: TestClient, db) -> None:
    token = _token(client)
    account = _account(client, token)
    category = _category(client, token)
    client.post(
        "/api/transactions",
        headers=auth_headers(token),
        json={
            "type": "expense",
            "amount": 2500,
            "account_id": account["id"],
            "category_id": category["id"],
            "note": "咖啡",
            "occurred_at": "2026-11-21",
        },
    )
    body = __import__("json").dumps(_export(client, token), ensure_ascii=False).encode("utf-8")

    new_ledger = client.post("/api/ledgers", headers=auth_headers(token), json={"name": "旅行账"})
    assert new_ledger.status_code in (200, 201), new_ledger.text
    ledger_id = new_ledger.json()["id"]

    preview = _upload(client, token, body, ledger=ledger_id)
    assert preview["counts"]["importable"] == 1
    row = preview["rows"][0]
    assert row["note"] == "咖啡"
    assert row["category_id"]  # 系统分类按名字反查到了 id

    rows = [
        {
            "occurred_at": row["occurred_at"],
            "amount": row["amount"],
            "type": row["type"],
            "note": row["note"],
            "fingerprint": row["fingerprint"],
            "category_id": row["category_id"],
        }
    ]
    commit = client.post(
        "/api/imports/commit",
        headers={**auth_headers(token), "X-Ledger-Id": ledger_id},
        json={"rows": rows, "source": "import"},
    )
    assert commit.status_code == 200, commit.text
    assert commit.json()["inserted"] == 1
    restored = db.fetchall(
        "SELECT amount, note, category_id, source FROM transactions WHERE ledger_id = ?",
        (ledger_id,),
    )
    assert len(restored) == 1
    assert int(restored[0]["amount"]) == 2500
    assert restored[0]["note"] == "咖啡"
    assert restored[0]["category_id"] == row["category_id"]


def test_json_snapshot_skips_transfer_rows(client: TestClient) -> None:
    token = _token(client)
    source = _account(client, token, "工资卡")
    target = _account(client, token, "零钱")
    transfer = client.post(
        "/api/transactions",
        headers=auth_headers(token),
        json={
            "type": "transfer",
            "amount": 5000,
            "account_id": source["id"],
            "to_account_id": target["id"],
            "note": "转零钱",
        },
    )
    assert transfer.status_code == 200, transfer.text
    body = __import__("json").dumps(_export(client, token), ensure_ascii=False).encode("utf-8")

    preview = _upload(client, token, body)
    assert preview["counts"]["skipped"] == 1
    assert preview["rows"][0]["reason"] == "transfer_unsupported"


def test_json_snapshot_rejects_unknown_shape(client: TestClient) -> None:
    token = _token(client)
    response = client.post(
        "/api/imports/file",
        headers=auth_headers(token),
        files={"file": ("broken.json", b'{"foo": 1}', "application/json")},
    )
    assert response.status_code == 422, response.text
    assert response.json()["code"] == "import.json_invalid"
