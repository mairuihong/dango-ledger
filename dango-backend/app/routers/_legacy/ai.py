"""AI 记账：一句话 / 小票照片 → 记账草稿，以及每用户一份模型配置。

红线：这里只产出草稿（金额、分类、账户、日期、备注），一行都不写 transactions。
图片只在这一层转 base64 送出去，不落盘、不进 receipts 表，调用完就丢。
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, Form, UploadFile, status

from ..._legacy.ai import draft, provider, quota
from ...ai.store import load_row, mask_key, resolve, save
from ...config import Settings
from ...db import Database
from ...deps import get_current_user, get_db, get_ledger_id, get_settings
from ...errors import AppError
from ..._legacy.schemas import AISettingsUpdate, AISuggestRequest, AITextRequest

router = APIRouter(prefix="/ai", tags=["AI 记账"])

# 图片类型与小票一致：只收 jpg / png / webp
ALLOWED_IMAGE_TYPES = {"image/jpeg", "image/png", "image/webp"}
# 分类建议只看最近这么多条带备注的流水，够用且不扫全表
SUGGEST_LOOKBACK = 400


def _ledger_categories(db: Database, ledger_id: str) -> list[dict[str, Any]]:
    """本账本能用的分类：系统分类（user_id 为 '__system__'）加用户自建。"""

    rows = db.fetchall(
        """
        SELECT id, name, i18n_key, kind, icon
        FROM categories
        WHERE (ledger_id = ? OR user_id = '__system__') AND deleted_at IS NULL
        ORDER BY sort ASC, name ASC
        """,
        (ledger_id,),
    )
    return [dict(row) for row in rows]


def _ledger_accounts(db: Database, ledger_id: str) -> list[dict[str, Any]]:
    rows = db.fetchall(
        """
        SELECT id, name
        FROM accounts
        WHERE ledger_id = ? AND deleted_at IS NULL
        ORDER BY sort ASC, name ASC
        """,
        (ledger_id,),
    )
    return [dict(row) for row in rows]


def _category_labels(categories: list[dict[str, Any]]) -> list[str]:
    """给模型看的分类清单：中文名后面带上 i18n_key，英文备注也能对上。"""

    labels: list[str] = []
    for row in categories:
        name = str(row["name"] or "").strip()
        key = str(row["i18n_key"] or "").strip()
        if not name:
            continue
        labels.append(f"{name}({key})" if key else name)
    return labels


def _status_payload(db: Database, settings: Settings, user_id: str) -> dict[str, Any]:
    cfg = resolve(db, settings, user_id)
    used = quota.used_today(db, user_id)
    return {
        "enabled": cfg.enabled,
        "configured": cfg.configured,
        "source": cfg.source,
        "base_url": cfg.base_url,
        "model": cfg.model,
        "has_key": bool(cfg.api_key),
        "api_key_masked": mask_key(cfg.api_key),
        "daily_quota": cfg.daily_quota,
        "used_today": used,
        "remaining": -1 if cfg.daily_quota <= 0 else max(0, cfg.daily_quota - used),
        # 服务端有没有兜底密钥：有的话用户不填也能用
        "server_available": bool(settings.ai_enabled and settings.ai_api_key),
    }


@router.get("/status", summary="AI 记账状态：能否使用、用的谁的密钥、今天还剩几次")
def read_status(
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return _status_payload(db, settings, str(user["id"]))


@router.get("/settings", summary="读取 AI 模型配置（密钥只回掩码）")
def read_settings(
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    user_id = str(user["id"])
    payload = _status_payload(db, settings, user_id)
    row = load_row(db, user_id)
    payload["has_custom"] = row is not None
    payload["custom_enabled"] = bool(int(row["enabled"] or 0)) if row else None
    return payload


@router.put("/settings", summary="保存 AI 模型配置（地址 / 模型 / 密钥 / 每日上限）")
def update_settings(
    payload: AISettingsUpdate,
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    user_id = str(user["id"])
    cfg = resolve(db, settings, user_id)

    # 增量更新：没传的字段沿用当前生效值（含服务端默认），显式 clear_key 才清空密钥
    enabled = cfg.enabled if payload.enabled is None else bool(payload.enabled)
    base_url = cfg.base_url if payload.base_url is None else payload.base_url
    model = cfg.model if payload.model_id is None else payload.model_id
    daily_quota = cfg.daily_quota if payload.daily_quota is None else payload.daily_quota

    save(
        db,
        user_id,
        enabled=enabled,
        base_url=base_url,
        model=model,
        api_key=(payload.api_key or "").strip(),
        clear_key=payload.clear_key,
        daily_quota=daily_quota,
    )
    return _status_payload(db, settings, user_id)


@router.post("/test", summary="连通性测试：用当前配置发一个最小请求")
async def test_connection(
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    cfg = resolve(db, settings, str(user["id"]))
    await provider.ping(cfg)
    return {"ok": True, "model": cfg.model, "base_url": cfg.base_url}


def _draft_payload(drafts: list[dict[str, Any]], limit: int, used: int) -> dict[str, Any]:
    return {
        "items": drafts,
        "count": len(drafts),
        "used_today": used,
        "daily_quota": limit,
    }


async def _generate(
    *,
    db: Database,
    settings: Settings,
    user_id: str,
    ledger_id: str,
    text: str,
    image: tuple[bytes, str] | None,
) -> dict[str, Any]:
    cfg = resolve(db, settings, user_id)
    quota.ensure_available(db, user_id, cfg.daily_quota)

    categories = _ledger_categories(db, ledger_id)
    accounts = _ledger_accounts(db, ledger_id)
    messages = draft.build_messages(
        text=text,
        image=image,
        today=quota.today(),
        categories=_category_labels(categories),
        accounts=[str(row["name"]) for row in accounts],
    )
    parsed = await provider.complete_json(cfg, messages)
    drafts = draft.normalize(
        parsed,
        today=quota.today(),
        categories=categories,
        accounts=accounts,
    )
    if not drafts:
        raise AppError(
            "ai.nothing_found",
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "没识别出可记账的内容，换个说法或拍清楚一点",
        )
    # 只有真拿到草稿才扣次数：上游抖动不占用户额度
    used = quota.consume(db, user_id)
    return _draft_payload(drafts, cfg.daily_quota, used)


@router.post("/text", summary="一句话记账：文字 → 记账草稿（不落库）")
async def draft_from_text(
    payload: AITextRequest,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    return await _generate(
        db=db,
        settings=settings,
        user_id=str(user["id"]),
        ledger_id=ledger_id,
        text=payload.text,
        image=None,
    )


@router.post("/receipt", summary="拍照记账：小票图片 → 记账草稿（不落库）")
async def draft_from_receipt(
    file: UploadFile = File(...),
    text: str = Form(default=""),
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:
    content_type = (file.content_type or "").split(";")[0].strip().lower()
    if content_type not in ALLOWED_IMAGE_TYPES:
        raise AppError(
            "ai.image_unsupported",
            status.HTTP_400_BAD_REQUEST,
            "只支持 jpg / png / webp 图片",
        )

    data = await file.read()
    if not data:
        raise AppError("ai.image_unsupported", status.HTTP_400_BAD_REQUEST, "图片内容为空")
    if len(data) > settings.ai_max_image_bytes:
        raise AppError(
            "ai.image_too_large",
            status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            "图片太大，先压缩再传",
            {"limit": settings.ai_max_image_bytes},
        )

    return await _generate(
        db=db,
        settings=settings,
        user_id=str(user["id"]),
        ledger_id=ledger_id,
        text=text.strip()[:200],
        image=(data, content_type),
    )


@router.post("/suggest-category", summary="按历史备注猜分类（纯本地，不调模型、不占额度）")
def suggest_category(
    payload: AISuggestRequest,
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    rows = db.fetchall(
        """
        SELECT t.note AS note, t.category_id AS category_id,
               c.name AS category_name, c.icon AS icon
        FROM transactions t
        JOIN categories c ON c.id = t.category_id
        WHERE t.ledger_id = ? AND t.type = ? AND t.deleted_at IS NULL
          AND c.deleted_at IS NULL AND t.note <> ''
        ORDER BY t.occurred_at DESC, t.created_at DESC
        LIMIT ?
        """,
        (ledger_id, payload.type, SUGGEST_LOOKBACK),
    )

    needle = payload.note.strip().casefold()
    scores: dict[str, dict[str, Any]] = {}
    for row in rows:
        note = str(row["note"] or "").casefold()
        if not note or not needle:
            continue
        if note == needle:
            weight = 3
        elif needle in note or note in needle:
            weight = 1
        else:
            continue
        category_id = str(row["category_id"])
        item = scores.setdefault(
            category_id,
            {
                "category_id": category_id,
                "name": str(row["category_name"] or ""),
                "icon": str(row["icon"] or ""),
                "score": 0,
            },
        )
        item["score"] += weight

    ranked = sorted(scores.values(), key=lambda item: int(item["score"]), reverse=True)[:3]
    total = sum(int(item["score"]) for item in ranked) or 1
    for item in ranked:
        item["confidence"] = round(int(item["score"]) / total, 2)
    return {"items": ranked, "scanned": len(rows)}
