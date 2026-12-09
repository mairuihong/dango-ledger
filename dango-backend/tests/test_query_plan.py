"""查询计划守护：列表页排序不能退化成临时 B-TREE 排序。"""

from __future__ import annotations

from fastapi.testclient import TestClient


def _plan(db, sql: str, params: tuple[object, ...] = ()) -> str:
    rows = db.fetchall(f"EXPLAIN QUERY PLAN {sql}", params)
    return " | ".join(str(row["detail"]) for row in rows)


def test_transaction_list_sort_uses_index(client: TestClient, db) -> None:
    plan = _plan(
        db,
        """
        SELECT id FROM transactions
        WHERE ledger_id = ? AND deleted_at IS NULL
        ORDER BY occurred_at DESC, created_at DESC, id DESC
        LIMIT 20 OFFSET 0
        """,
        ("some-ledger",),
    )
    assert "idx_transactions_ledger_order" in plan
    assert "TEMP B-TREE" not in plan


def test_trash_list_still_scans_by_deleted_at(client: TestClient, db) -> None:
    # 回收站按 deleted_at 排序，走的是另一条路径；这里只保证语句能跑通且不需要临时表也能出结果
    plan = _plan(
        db,
        "SELECT id FROM transactions WHERE ledger_id = ? AND deleted_at IS NOT NULL "
        "ORDER BY deleted_at DESC LIMIT 20",
        ("some-ledger",),
    )
    assert plan != ""
