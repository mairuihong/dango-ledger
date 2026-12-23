"""B4 小票图片：存到 database_path 同级的 receipts/<user_id>/ 目录，按用户隔离。"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, UploadFile, status
from fastapi.responses import FileResponse

from ...config import Settings
from ...db import Database, now_iso
from ...deps import get_current_user, get_db, get_ledger_id, get_settings
from ...errors import AppError

router = APIRouter(prefix="/transactions", tags=["流水"])

# 小票只做凭证看图，4MB 足够；再大就压一下再传。
MAX_RECEIPT_BYTES = 4 * 1024 * 1024
ALLOWED_TYPES = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}


def _receipt_dir(settings: Settings, user_id: str) -> Path:
    """按用户分目录，避免不同账号互相覆盖同名文件。"""

    root = Path(settings.database_path).expanduser().parent / "receipts"
    target = root / user_id
    target.mkdir(parents=True, exist_ok=True)
    return target


def _owned_transaction(db: Database, user_id: str, transaction_id: str) -> dict[str, Any]:
    row = db.fetchone(
        """
        SELECT id, receipt_path
        FROM transactions
        WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL
        """,
        (transaction_id, user_id),
    )
    if row is None:
        raise AppError("transaction.not_found", status.HTTP_404_NOT_FOUND, "流水不存在")
    return dict(row)


@router.post("/{transaction_id}/receipt", summary="上传小票图片（jpg/png/webp，≤4MB）")
async def upload_receipt(
    transaction_id: str,
    file: UploadFile = File(...),
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    user_id = ledger_id
    row = _owned_transaction(db, user_id, transaction_id)

    content_type = (file.content_type or "").split(";")[0].strip().lower()
    if content_type not in ALLOWED_TYPES:
        raise AppError(
            "receipt.unsupported_type",
            status.HTTP_400_BAD_REQUEST,
            "只支持 jpg / png / webp 图片",
        )

    data = await file.read()
    if not data:
        raise AppError("receipt.empty", status.HTTP_400_BAD_REQUEST, "图片内容为空")
    if len(data) > MAX_RECEIPT_BYTES:
        raise AppError(
            "receipt.too_large",
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            "图片超过 4MB，请先压缩",
        )

    suffix = ALLOWED_TYPES[content_type]
    directory = _receipt_dir(settings, user_id)
    name = f"{uuid.uuid4().hex}{suffix}"
    (directory / name).write_bytes(data)

    old = row["receipt_path"]
    with db.transaction() as conn:
        conn.execute(
            """
            UPDATE transactions
            SET receipt_path = ?, updated_at = ?
            WHERE id = ? AND ledger_id = ?
            """,
            (name, now_iso(), transaction_id, user_id),
        )
    if old and str(old) != name:
        stale = directory / str(old)
        stale.unlink(missing_ok=True)
    return {"transaction_id": transaction_id, "has_receipt": True}


@router.get("/{transaction_id}/receipt", summary="读取小票图片")
def read_receipt(
    transaction_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    user_id = ledger_id
    row = _owned_transaction(db, user_id, transaction_id)
    name = row["receipt_path"]
    if not name:
        raise AppError("receipt.not_found", status.HTTP_404_NOT_FOUND, "这笔流水没有小票")
    path = _receipt_dir(settings, user_id) / str(name)
    if not path.is_file():
        raise AppError("receipt.not_found", status.HTTP_404_NOT_FOUND, "小票文件已丢失")
    return FileResponse(path)


@router.delete("/{transaction_id}/receipt", summary="删除小票图片")
def delete_receipt(
    transaction_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    user_id = ledger_id
    row = _owned_transaction(db, user_id, transaction_id)
    name = row["receipt_path"]
    if not name:
        return {"transaction_id": transaction_id, "has_receipt": False}
    with db.transaction() as conn:
        conn.execute(
            """
            UPDATE transactions
            SET receipt_path = NULL, updated_at = ?
            WHERE id = ? AND ledger_id = ?
            """,
            (now_iso(), transaction_id, user_id),
        )
    stale = _receipt_dir(settings, user_id) / str(name)
    stale.unlink(missing_ok=True)
    return {"transaction_id": transaction_id, "has_receipt": False}


# ---------------------------------------------------------------------------
# 多张小票：一笔流水可以挂多张图（receipts 表一行一张），旧的单张端点保留兼容。
# ---------------------------------------------------------------------------

MAX_RECEIPTS_PER_TRANSACTION = 9


def _receipt_public(row: Any, transaction_id: str) -> dict[str, Any]:
    receipt_id = str(row["id"])
    return {
        "id": receipt_id,
        "transaction_id": transaction_id,
        "filename": row["filename"] or "",
        "size": int(row["size"]),
        "content_type": row["content_type"] or "",
        "created_at": row["created_at"],
        "url": f"/api/transactions/{transaction_id}/receipts/{receipt_id}/file",
    }


async def _read_image(file: UploadFile) -> tuple[bytes, str, str]:
    content_type = (file.content_type or "").split(";")[0].strip().lower()
    if content_type not in ALLOWED_TYPES:
        raise AppError(
            "receipt.unsupported_type",
            status.HTTP_400_BAD_REQUEST,
            "只支持 jpg / png / webp 图片",
        )
    data = await file.read()
    if not data:
        raise AppError("receipt.empty", status.HTTP_400_BAD_REQUEST, "图片内容为空")
    if len(data) > MAX_RECEIPT_BYTES:
        raise AppError(
            "receipt.too_large",
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            "图片超过 4MB，请先压缩",
        )
    return data, content_type, ALLOWED_TYPES[content_type]


@router.get("/{transaction_id}/receipts", summary="列出这笔流水的全部小票")
def list_receipts(
    transaction_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    _owned_transaction(db, user_id, transaction_id)
    rows = db.fetchall(
        """
        SELECT id, filename, size, content_type, created_at FROM receipts
        WHERE ledger_id = ? AND transaction_id = ? AND deleted_at IS NULL
        ORDER BY created_at ASC, rowid ASC
        """,
        (user_id, transaction_id),
    )
    items = [_receipt_public(row, transaction_id) for row in rows]
    return {"transaction_id": transaction_id, "total": len(items), "items": items}


@router.post("/{transaction_id}/receipts", summary="追加一张小票（最多 9 张）")
async def upload_receipt_multi(
    transaction_id: str,
    file: UploadFile = File(...),
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    user_id = ledger_id
    _owned_transaction(db, user_id, transaction_id)
    existing = int(
        db.scalar(
            """
            SELECT COUNT(*) AS total FROM receipts
            WHERE ledger_id = ? AND transaction_id = ? AND deleted_at IS NULL
            """,
            (user_id, transaction_id),
        )
        or 0
    )
    if existing >= MAX_RECEIPTS_PER_TRANSACTION:
        raise AppError(
            "receipt.limit",
            status.HTTP_400_BAD_REQUEST,
            f"每笔流水最多 {MAX_RECEIPTS_PER_TRANSACTION} 张小票",
        )

    data, content_type, suffix = await _read_image(file)
    receipt_id = str(uuid.uuid4())
    name = f"{receipt_id}{suffix}"
    directory = _receipt_dir(settings, user_id)
    (directory / name).write_bytes(data)
    timestamp = now_iso()

    with db.transaction() as conn:
        conn.execute(
            """
            INSERT INTO receipts (
                id, user_id, ledger_id, transaction_id, path, filename, size,
                content_type, created_at, updated_at, deleted_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
            """,
            (
                receipt_id,
                user_id,
                user_id,
                transaction_id,
                name,
                file.filename or "",
                len(data),
                content_type,
                timestamp,
                timestamp,
            ),
        )
        cover = conn.execute(
            "SELECT receipt_path FROM transactions WHERE id = ? AND ledger_id = ?",
            (transaction_id, user_id),
        ).fetchone()
        # 第一张小票同时作为列表封面，旧客户端只看 receipt_path 也能显示
        if cover is None or not cover["receipt_path"]:
            conn.execute(
                "UPDATE transactions SET receipt_path = ?, updated_at = ? WHERE id = ?",
                (name, timestamp, transaction_id),
            )

    return {
        "transaction_id": transaction_id,
        "item": {
            "id": receipt_id,
            "transaction_id": transaction_id,
            "filename": file.filename or "",
            "size": len(data),
            "content_type": content_type,
            "created_at": timestamp,
            "url": f"/api/transactions/{transaction_id}/receipts/{receipt_id}/file",
        },
    }


@router.get("/{transaction_id}/receipts/{receipt_id}/file", summary="读取指定小票图片")
def read_receipt_file(
    transaction_id: str,
    receipt_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    user_id = ledger_id
    _owned_transaction(db, user_id, transaction_id)
    row = db.fetchone(
        """
        SELECT path FROM receipts
        WHERE id = ? AND ledger_id = ? AND transaction_id = ? AND deleted_at IS NULL
        """,
        (receipt_id, user_id, transaction_id),
    )
    if row is None:
        raise AppError("receipt.not_found", status.HTTP_404_NOT_FOUND, "小票不存在")
    path = _receipt_dir(settings, user_id) / str(row["path"])
    if not path.is_file():
        raise AppError("receipt.not_found", status.HTTP_404_NOT_FOUND, "小票文件已丢失")
    return FileResponse(path)


@router.delete("/{transaction_id}/receipts/{receipt_id}", summary="删除指定小票")
def delete_receipt_multi(
    transaction_id: str,
    receipt_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    user_id = ledger_id
    _owned_transaction(db, user_id, transaction_id)
    row = db.fetchone(
        """
        SELECT path FROM receipts
        WHERE id = ? AND ledger_id = ? AND transaction_id = ? AND deleted_at IS NULL
        """,
        (receipt_id, user_id, transaction_id),
    )
    if row is None:
        raise AppError("receipt.not_found", status.HTTP_404_NOT_FOUND, "小票不存在")
    name = str(row["path"])
    (_receipt_dir(settings, user_id) / name).unlink(missing_ok=True)

    timestamp = now_iso()
    with db.transaction() as conn:
        conn.execute(
            """
            UPDATE receipts SET deleted_at = ?, updated_at = ?
            WHERE id = ? AND ledger_id = ?
            """,
            (timestamp, timestamp, receipt_id, user_id),
        )
        cover = conn.execute(
            "SELECT receipt_path FROM transactions WHERE id = ? AND ledger_id = ?",
            (transaction_id, user_id),
        ).fetchone()
        if cover is not None and str(cover["receipt_path"] or "") == name:
            latest = conn.execute(
                """
                SELECT path FROM receipts
                WHERE ledger_id = ? AND transaction_id = ? AND deleted_at IS NULL
                ORDER BY created_at DESC, rowid DESC LIMIT 1
                """,
                (user_id, transaction_id),
            ).fetchone()
            conn.execute(
                "UPDATE transactions SET receipt_path = ?, updated_at = ? WHERE id = ?",
                (latest["path"] if latest is not None else None, timestamp, transaction_id),
            )
    return {"transaction_id": transaction_id, "id": receipt_id, "deleted": True}
