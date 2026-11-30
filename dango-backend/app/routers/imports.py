"""账单导入接口：预览（解析 + 去重检查）与提交（幂等写入）。"""

from __future__ import annotations

import csv
import io
import sqlite3
import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, File, Query, UploadFile, status

from ..db import Database, now_iso
from ..deps import get_current_user, get_db, get_ledger_id
from ..errors import AppError
from ..importer import parse_bill
from ..schemas import ImportCommitRequest, ImportPreviewRequest

# 上传文件限制：账单导出常见几 MB，超过这个量先拒绝，避免内存被撑爆
MAX_UPLOAD_BYTES = 8 * 1024 * 1024
_ALLOWED_SUFFIXES = (".csv", ".txt", ".xlsx", ".xlsm")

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
            WHERE ledger_id = ?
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
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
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


def _decode_text(raw: bytes) -> str:
    """账单文件编码很杂：支付宝导出是 GBK，微信是 UTF-8 BOM，这里依次尝试。"""

    for encoding in ("utf-8-sig", "utf-8", "gb18030", "utf-16"):
        try:
            return raw.decode(encoding)
        except (UnicodeDecodeError, LookupError):
            continue
    raise AppError(
        "import.encoding_error",
        status.HTTP_422_UNPROCESSABLE_ENTITY,
        "文件编码无法识别，请另存为 UTF-8 或 GBK 的 CSV",
    )


def _xlsx_to_csv(raw: bytes) -> str:
    """把工作簿第一张工作表读成 CSV 文本，交给同一个解析器。"""

    from openpyxl import load_workbook

    try:
        book = load_workbook(io.BytesIO(raw), read_only=True, data_only=True)
    except Exception as exc:  # noqa: BLE001 - 第三方库的异常类型不稳定
        raise AppError(
            "import.file_invalid",
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Excel 文件打不开，请确认没有加密或损坏",
        ) from exc
    sheet = book.active
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    for row in sheet.iter_rows(values_only=True):
        writer.writerow(["" if cell is None else str(cell) for cell in row])
    book.close()
    return buffer.getvalue()


@router.post("/file", summary="上传账单文件（CSV / Excel）并预览")
async def preview_import_file(
    file: UploadFile = File(...),
    format: Literal["auto", "alipay", "wechat", "generic"] = Query(default="auto"),
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    """前端选文件后直接上传：服务端识别编码 / Excel，再走同一套解析与去重。"""

    filename = (file.filename or "").lower()
    if filename and not filename.endswith(_ALLOWED_SUFFIXES):
        raise AppError(
            "import.file_type",
            status.HTTP_400_BAD_REQUEST,
            "只支持 CSV / TXT / Excel 账单文件",
        )
    raw = await file.read()
    if not raw:
        raise AppError("import.file_empty", status.HTTP_400_BAD_REQUEST, "文件是空的")
    if len(raw) > MAX_UPLOAD_BYTES:
        raise AppError(
            "import.file_too_large",
            status.HTTP_413_CONTENT_TOO_LARGE,
            "文件太大了，请拆分后再导入",
        )

    if filename.endswith((".xlsx", ".xlsm")):
        content = _xlsx_to_csv(raw)
    else:
        content = _decode_text(raw)

    payload = ImportPreviewRequest(content=content, format=format)
    result = preview_import(payload, user=user, ledger_id=ledger_id, db=db)
    result["filename"] = file.filename or ""
    return result


def _validate_account(conn: sqlite3.Connection, user_id: str, account_id: str) -> None:
    row = conn.execute(
        """
        SELECT id FROM accounts
        WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL
        """,
        (account_id, user_id),
    ).fetchone()
    if row is None:
        raise AppError("import.account_not_found", status.HTTP_404_NOT_FOUND, "账户不存在")


@router.post("/commit", summary="提交流水（按指纹幂等，可选绑定账户）")
def commit_import(
    payload: ImportCommitRequest,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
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
                    id, user_id, ledger_id, account_id, to_account_id, category_id,
                    amount, type, occurred_at, note, source, fingerprint,
                    created_at, updated_at, deleted_at
                ) VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    transaction_id,
                    user_id,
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
