"""账单导入接口：预览（解析 + 去重检查）与提交（幂等写入）。"""

from __future__ import annotations

import sqlite3
import uuid
from typing import Any

from fastapi import APIRouter, Depends, status

from ..db import Database, now_iso
from ..deps import get_current_user, get_db
from ..errors import AppError
from ..importer import parse_bill
from ..schemas import ImportCommitRequest, ImportPreviewRequest

router = APIRouter(prefix="/imports", tags=["导入"])

_CHUNK = 400


def _existing_fingerprints(db: Database, user_id: str, values: list[str]) -> set[str]:
    existing: set[str] = set()
    unique = [value for value in dict.fromkeys(values) if value]
    for start in range(0, len(unique), _CHUNK):
        chunk = unique[start : start + _CHUNK]
        placeholders = ",".join("?" * len(chunk))
        rows = db.fetchall(
            f"""
            SELECT fingerprint
            FROM transactions
            WHERE user_id = ?
              AND deleted_at IS NULL
              AND fingerprint IS NOT NULL
              AND fingerprint IN ({placeholders})
            """,
            [user_id, *chunk],
        )
        existing.update(str(row["fingerprint"]) for row in rows)
    return existing


@router.post("/preview", summary="解析账单文本并标记重复项")
def preview_import(
    payload: ImportPreviewRequest,
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = str(user["id"])
    parsed = parse_bill(payload.content, payload.format)
    if parsed.header_index < 0:
        raise AppError(
            "import.header_not_found",
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "没有找到包含「交易时间」和「金额」的表头，请确认导出的 CSV 是否完整",
        )

    existing = _existing_fingerprints(
        db, user_id, [row.fingerprint for row in parsed.rows if row.status == "ok"]
    )

    rows: list[dict[str, Any]] = []
    duplicate_count = 0
    importable = 0
    for row in parsed.rows:
        duplicate = row.status == "ok" and row.fingerprint in existing
        if duplicate:
            duplicate_count += 1
        elif row.status == "ok":
            importable += 1
        rows.append(
            {
                "occurred_at": row.occurred_at,
                "amount": row.amount,
                "type": row.type,
                "note": row.note,
                "fingerprint": row.fingerprint,
                "duplicate": duplicate,
                "status": "duplicate" if duplicate else row.status,
                "reason": "" if duplicate else row.reason,
            }
        )

    return {
        "format": parsed.format,
        "header_index": parsed.header_index,
        "mapping": parsed.mapping,
        "total_lines": parsed.total_lines,
        "truncated": parsed.truncated,
        "counts": {
            "rows": len(parsed.rows),
            "importable": importable,
            "duplicates": duplicate_count,
            "skipped": parsed.skipped,
        },
        "rows": rows,
    }


def _validate_account(conn: sqlite3.Connection, user_id: str, account_id: str) -> None:
    row = conn.execute(
        """
        SELECT id FROM accounts
        WHERE id = ? AND user_id = ? AND deleted_at IS NULL
        """,
        (account_id, user_id),
    ).fetchone()
    if row is None:
        raise AppError("import.account_not_found", status.HTTP_404_NOT_FOUND, "账户不存在")


@router.post("/commit", summary="提交流水（按指纹幂等，可选绑定账户）")
def commit_import(
    payload: ImportCommitRequest,
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = str(user["id"])
    timestamp = now_iso()
    account_id = payload.account_id
    inserted_ids: list[str] = []
    skipped = 0

    with db.transaction() as conn:
        if account_id:
            _validate_account(conn, user_id, account_id)

        for row in payload.rows:
            if row.skip:
                skipped += 1
                continue
            fingerprint = row.fingerprint
            if not fingerprint:
                fingerprint = f"h:{uuid.uuid4().hex[:16]}"
            transaction_id = str(uuid.uuid4())
            cursor = conn.execute(
                """
                INSERT OR IGNORE INTO transactions (
                    id, user_id, account_id, to_account_id, category_id,
                    amount, type, occurred_at, note, source, fingerprint,
                    created_at, updated_at, deleted_at
                ) VALUES (?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    transaction_id,
                    user_id,
                    account_id if account_id else None,
                    row.category_id,
                    row.amount,
                    row.type,
                    row.occurred_at,
                    row.note,
                    payload.source,
                    fingerprint,
                    timestamp,
                    timestamp,
                ),
            )
            if cursor.rowcount == 0:
                skipped += 1
                continue
            inserted_ids.append(transaction_id)
            if account_id:
                delta = -row.amount if row.type == "expense" else row.amount
                conn.execute(
                    """
                    UPDATE accounts
                    SET balance = balance + ?, updated_at = ?
                    WHERE id = ? AND deleted_at IS NULL
                    """,
                    (delta, timestamp, account_id),
                )

    return {
        "inserted": len(inserted_ids),
        "skipped": skipped,
        "ids": inserted_ids,
    }
