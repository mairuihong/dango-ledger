"""B4 小票图片：存到 database_path 同级的 receipts/<user_id>/ 目录，按用户隔离。"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, File, UploadFile, status
from fastapi.responses import FileResponse

from ..config import Settings
from ..db import Database, now_iso
from ..deps import get_current_user, get_db, get_settings
from ..errors import AppError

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
        WHERE id = ? AND user_id = ? AND deleted_at IS NULL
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
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    user_id = str(user["id"])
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
            WHERE id = ? AND user_id = ?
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
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    user_id = str(user["id"])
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
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    user_id = str(user["id"])
    row = _owned_transaction(db, user_id, transaction_id)
    name = row["receipt_path"]
    if not name:
        return {"transaction_id": transaction_id, "has_receipt": False}
    with db.transaction() as conn:
        conn.execute(
            """
            UPDATE transactions
            SET receipt_path = NULL, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (now_iso(), transaction_id, user_id),
        )
    stale = _receipt_dir(settings, user_id) / str(name)
    stale.unlink(missing_ok=True)
    return {"transaction_id": transaction_id, "has_receipt": False}
