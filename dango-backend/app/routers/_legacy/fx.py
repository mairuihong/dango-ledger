"""汇率接口：读取参考汇率、按币种改汇率（CNY 固定 1，不允许改）。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, status

from ...db import Database, now_iso
from ...deps import get_current_user, get_db
from ...errors import AppError
from ..._legacy.fx import BASE_CURRENCY, ensure_fx_rates, fx_payload
from ..._legacy.schemas import FxRateSet

router = APIRouter(prefix="/fx", tags=["汇率"])


@router.get("", summary="汇率列表（1 单位外币折合多少人民币）")
def list_rates(
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    _ = user
    ensure_fx_rates(db)
    return fx_payload(db)


@router.put("/{code}", summary="修改某个币种的汇率")
def set_rate(
    code: str,
    payload: FxRateSet,
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    _ = user
    normalized = code.strip().upper()
    if len(normalized) != 3 or not normalized.isalpha():
        raise AppError("fx.invalid_code", status.HTTP_400_BAD_REQUEST, "币种代码需为 3 位字母")
    if normalized == BASE_CURRENCY:
        raise AppError("fx.base_locked", status.HTTP_400_BAD_REQUEST, "人民币汇率固定为 1")
    ensure_fx_rates(db)
    timestamp = now_iso()
    with db.transaction() as conn:
        conn.execute(
            "INSERT INTO fx_rates (code, rate, updated_at) VALUES (?, ?, ?) "
            "ON CONFLICT(code) DO UPDATE SET rate = excluded.rate, updated_at = excluded.updated_at",
            (normalized, payload.rate, timestamp),
        )
    items = fx_payload(db)["items"]
    current = next((item for item in items if item["code"] == normalized), None)
    return {
        "code": normalized,
        "rate": payload.rate,
        "updated_at": current and current["updated_at"],
    }
