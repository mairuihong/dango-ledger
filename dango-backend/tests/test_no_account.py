"""记账不绑定账户：接口行为 + 旧库迁移。"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from fastapi.testclient import TestClient

from app.db import Database
from tests.helpers import (
    auth_headers,
    create_account,
    find_category,
    get_account,
    list_transactions,
    register,
)


def _register_and_account(client: TestClient):
    token = register(client)["token"]
    account = create_account(client, token, "现金", "cash", 10000)
    return token, account


def test_expense_without_account_keeps_balance(client: TestClient) -> None:
    token, account = _register_and_account(client)
    category = find_category(client, token, "餐饮", "expense")
    response = client.post(
        "/api/transactions",
        headers=auth_headers(token),
        json={"type": "expense", "amount": 4200, "account_id": None, "category_id": category["id"]},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["account_id"] is None
    assert body["account_name"] is None
    assert get_account(client, token, account["id"])["balance"] == 10000


def test_expense_with_blank_account_string(client: TestClient) -> None:
    token, account = _register_and_account(client)
    response = client.post(
        "/api/transactions",
        headers=auth_headers(token),
        json={"type": "income", "amount": 5000, "account_id": "  "},
    )
    assert response.status_code == 200, response.text
    assert response.json()["account_id"] is None
    assert get_account(client, token, account["id"])["balance"] == 10000


def test_stats_include_transaction_without_account(client: TestClient) -> None:
    token, _ = _register_and_account(client)
    client.post(
        "/api/transactions",
        headers=auth_headers(token),
        json={"type": "expense", "amount": 3300, "account_id": None},
    )
    response = client.get("/api/stats/overview", headers=auth_headers(token))
    assert response.status_code == 200, response.text
    assert response.json()["expense"] >= 3300


def test_update_and_delete_without_account(client: TestClient) -> None:
    token, account = _register_and_account(client)
    created = client.post(
        "/api/transactions",
        headers=auth_headers(token),
        json={"type": "expense", "amount": 800, "account_id": None},
    ).json()
    patched = client.put(
        f"/api/transactions/{created['id']}",
        headers=auth_headers(token),
        json={"amount": 1200, "note": "改过"},
    )
    assert patched.status_code == 200, patched.text
    assert patched.json()["amount"] == 1200
    deleted = client.delete(f"/api/transactions/{created['id']}", headers=auth_headers(token))
    assert deleted.status_code == 200, deleted.text
    assert list_transactions(client, token)["total"] == 0
    assert get_account(client, token, account["id"])["balance"] == 10000


def test_transfer_still_requires_account(client: TestClient) -> None:
    token, account = _register_and_account(client)
    target = create_account(client, token, "银行卡", "bank", 0)
    response = client.post(
        "/api/transactions",
        headers=auth_headers(token),
        json={
            "type": "transfer",
            "amount": 1000,
            "account_id": None,
            "to_account_id": target["id"],
        },
    )
    assert response.status_code == 422
    assert response.json()["code"] == "transaction.transfer_account_required"
    assert get_account(client, token, account["id"])["balance"] == 10000


_OLD_SCHEMA = """
CREATE TABLE users (id TEXT PRIMARY KEY, username TEXT NOT NULL UNIQUE, password_hash TEXT NOT NULL,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE accounts (id TEXT PRIMARY KEY, user_id TEXT NOT NULL, name TEXT NOT NULL,
    type TEXT NOT NULL DEFAULT 'cash', balance INTEGER NOT NULL DEFAULT 0,
    initial_balance INTEGER NOT NULL DEFAULT 0, sort INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL, updated_at TEXT NOT NULL, deleted_at TEXT);
CREATE TABLE transactions (id TEXT PRIMARY KEY, user_id TEXT NOT NULL, account_id TEXT NOT NULL,
    to_account_id TEXT, category_id TEXT, amount INTEGER NOT NULL, type TEXT NOT NULL,
    occurred_at TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL, deleted_at TEXT);
INSERT INTO users VALUES ('u1', 'alice', 'x', '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z');
INSERT INTO accounts VALUES ('a1', 'u1', '现金', 'cash', 9000, 10000, 0,
    '2026-01-01T00:00:00Z', '2026-01-01T00:00:00Z', NULL);
INSERT INTO transactions VALUES ('t1', 'u1', 'a1', NULL, NULL, 1000, 'expense',
    '2026-01-05T12:00:00', '', '2026-01-05T12:00:00Z', '2026-01-05T12:00:00Z', NULL);
"""


def test_old_schema_rebuilds_account_id_nullable(tmp_path: Path) -> None:
    path = tmp_path / "legacy.db"
    conn = sqlite3.connect(str(path))
    conn.executescript(_OLD_SCHEMA)
    conn.commit()
    before = {row[1]: row for row in conn.execute("PRAGMA table_info(transactions)")}
    assert before["account_id"][3] == 1, "旧库 account_id 应为 NOT NULL"
    conn.close()

    database = Database(path)
    database.initialize()

    with database.connection() as check:
        after = {
            row["name"]: row["notnull"] for row in check.execute("PRAGMA table_info(transactions)")
        }
        assert after["account_id"] == 0
        rows = check.execute("SELECT id, account_id, amount FROM transactions").fetchall()
        assert [tuple(row) for row in rows] == [("t1", "a1", 1000)]
        indexes = {row["name"] for row in check.execute("PRAGMA index_list(transactions)")}
        assert "idx_transactions_user_account" in indexes

    with database.transaction() as write:
        write.execute(
            "INSERT INTO transactions (id, user_id, account_id, amount, type, occurred_at, created_at, updated_at) "
            "VALUES ('t2', 'u1', NULL, 500, 'expense', '2026-01-06T12:00:00', 'x', 'x')"
        )
    with database.connection() as read:
        assert (
            read.execute("SELECT COUNT(*) FROM transactions WHERE account_id IS NULL").fetchone()[0]
            == 1
        )
