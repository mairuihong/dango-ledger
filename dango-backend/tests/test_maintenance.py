"""后台维护：每日备份去重 + 回收站过期清理（含转账配对与引用保护）。"""

from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.maintenance import backup_if_due, purge_expired_trash
from tests.helpers import auth_headers, register

OLD = "2020-01-01T00:00:00Z"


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


def _expense(client: TestClient, token: str, account_id: str, amount: int = 3000) -> dict[str, Any]:
    response = client.post(
        "/api/transactions",
        headers=auth_headers(token),
        json={"type": "expense", "amount": amount, "account_id": account_id, "note": "晚饭"},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _soft_delete(client: TestClient, token: str, tx_id: str) -> None:
    response = client.delete(f"/api/transactions/{tx_id}", headers=auth_headers(token))
    assert response.status_code == 200, response.text


def _age(db, table: str, row_id: str, stamp: str = OLD) -> None:
    db.execute(f"UPDATE {table} SET deleted_at = ? WHERE id = ?", (stamp, row_id))


def test_purge_removes_only_expired_trash(client: TestClient, db) -> None:
    token = _token(client)
    account = _account(client, token)
    old_tx = _expense(client, token, account["id"], 3000)
    fresh_tx = _expense(client, token, account["id"], 5000)
    _soft_delete(client, token, old_tx["id"])
    _soft_delete(client, token, fresh_tx["id"])
    _age(db, "transactions", old_tx["id"])

    removed = purge_expired_trash(db, 30)
    assert removed["transaction"] == 1
    assert db.scalar("SELECT COUNT(*) FROM transactions WHERE id = ?", (old_tx["id"],)) == 0
    # 还在保留期内的照旧留在回收站
    assert db.scalar("SELECT COUNT(*) FROM transactions WHERE id = ?", (fresh_tx["id"],)) == 1


def test_purge_keeps_account_still_used_by_live_row(client: TestClient, db) -> None:
    token = _token(client)
    account = _account(client, token)
    _expense(client, token, account["id"], 4200)
    # 删除接口会拦住「还有流水」的账户，这里直接造一条过期的软删账户来验证清理侧的引用保护
    _age(db, "accounts", account["id"])

    removed = purge_expired_trash(db, 30)
    assert removed["account"] == 0
    assert db.scalar("SELECT COUNT(*) FROM accounts WHERE id = ?", (account["id"],)) == 1


def test_purge_removes_unreferenced_account(client: TestClient, db) -> None:
    token = _token(client)
    account = _account(client, token, "备用金")
    delete = client.delete(f"/api/accounts/{account['id']}", headers=auth_headers(token))
    assert delete.status_code == 200, delete.text
    _age(db, "accounts", account["id"])

    removed = purge_expired_trash(db, 30)
    assert removed["account"] == 1
    assert db.scalar("SELECT COUNT(*) FROM accounts WHERE id = ?", (account["id"],)) == 0


def test_purge_takes_both_sides_of_expired_transfer(client: TestClient, db) -> None:
    token = _token(client)
    source = _account(client, token, "工资卡")
    target = _account(client, token, "零钱")
    response = client.post(
        "/api/transactions",
        headers=auth_headers(token),
        json={
            "type": "transfer",
            "amount": 10000,
            "account_id": source["id"],
            "to_account_id": target["id"],
            "note": "转零钱",
        },
    )
    assert response.status_code == 200, response.text
    primary = response.json()
    rows = db.fetchall(
        "SELECT id FROM transactions WHERE type IN ('transfer', 'transfer_in') AND deleted_at IS NULL"
    )
    assert len(rows) == 2
    _soft_delete(client, token, primary["id"])
    # 只把一侧改成过期，另一侧仍是「刚删的」：清理时必须一起带走
    _age(db, "transactions", primary["id"])

    removed = purge_expired_trash(db, 30)
    assert removed["transaction"] == 2
    left = db.scalar("SELECT COUNT(*) FROM transactions WHERE type IN ('transfer', 'transfer_in')")
    assert left == 0


def test_purge_disabled_when_retention_is_zero(client: TestClient, db) -> None:
    assert purge_expired_trash(db, 0) == {}


def test_backup_if_due_writes_once_per_day(tmp_path: Path, client: TestClient, db) -> None:
    source = Path(client.app.state.settings.database_path)
    out_dir = tmp_path / "backups"
    now = datetime(2026, 12, 2, 3, 0, tzinfo=timezone.utc)

    first = backup_if_due(source, out_dir, keep=7, now=now)
    assert first is not None and first.is_file()
    # 同一天再调：不重复备份
    assert backup_if_due(source, out_dir, keep=7, now=now) is None
    # 换一天：会写新文件，并按 keep 轮转
    later = datetime(2026, 12, 3, 3, 0, tzinfo=timezone.utc)
    second = backup_if_due(source, out_dir, keep=1, now=later)
    assert second is not None
    assert len(list(out_dir.glob("*.db"))) == 1
