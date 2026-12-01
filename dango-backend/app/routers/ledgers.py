"""账本接口：多账本切换、家庭共享成员、邀请码。

- 默认账本 id 直接复用 user_id（见 db.ensure_default_ledger），前端不传 X-Ledger-Id 时就是它；
- 业务表（accounts / categories / transactions / budgets ...）都带 ledger_id，读写按当前账本隔离；
- 角色：owner 可改名 / 删除 / 邀请 / 移除成员；admin 可邀请 / 移除 member；member 只能记账看账。
"""

from __future__ import annotations

import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field, field_validator

from ..db import Database, now_iso
from ..deps import get_current_user, get_db
from ..errors import AppError
from ..notify import push_notification

router = APIRouter(prefix="/ledgers", tags=["账本"])

MAX_LEDGERS_PER_USER = 20
MAX_MEMBERS_PER_LEDGER = 20
INVITE_DAYS = 7
ROLE_RANK = {"owner": 3, "admin": 2, "member": 1}


class LedgerCreate(BaseModel):
    name: str = Field(min_length=1, max_length=30)
    icon: str = Field(default="📒", max_length=8)

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("账本名称不能为空")
        return cleaned


class LedgerPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=30)
    icon: str | None = Field(default=None, max_length=8)

    @field_validator("name")
    @classmethod
    def _clean_optional_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = " ".join(value.split())
        if not cleaned:
            raise ValueError("账本名称不能为空")
        return cleaned


class InviteJoin(BaseModel):
    code: str = Field(min_length=4, max_length=16)

    @field_validator("code")
    @classmethod
    def _upper(cls, value: str) -> str:
        return value.strip().upper()


def _iso_after(days: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days)).replace(microsecond=0).isoformat()


def _membership(db: Database, ledger_id: str, user_id: str) -> dict[str, Any] | None:
    row = db.fetchone(
        """
        SELECT m.role, l.owner_id, l.name, l.deleted_at AS ledger_deleted
        FROM ledger_members m
        JOIN ledgers l ON l.id = m.ledger_id
        WHERE m.ledger_id = ? AND m.user_id = ? AND m.deleted_at IS NULL
        """,
        (ledger_id, user_id),
    )
    if row is None or row["ledger_deleted"] is not None:
        return None
    return {"role": str(row["role"]), "owner_id": str(row["owner_id"])}


def require_role(db: Database, ledger_id: str, user_id: str, minimum: str) -> dict[str, Any]:
    membership = _membership(db, ledger_id, user_id)
    if membership is None:
        raise AppError("ledger.not_found", status.HTTP_404_NOT_FOUND, "账本不存在或没有访问权限")
    if ROLE_RANK.get(membership["role"], 0) < ROLE_RANK[minimum]:
        raise AppError("ledger.forbidden", status.HTTP_403_FORBIDDEN, "当前角色没有这个权限")
    return membership


def ledger_public(db: Database, row: Any, user_id: str) -> dict[str, Any]:
    ledger_id = str(row["id"])
    members = int(
        db.scalar(
            "SELECT COUNT(*) FROM ledger_members WHERE ledger_id = ? AND deleted_at IS NULL",
            (ledger_id,),
        )
        or 0
    )
    mine = db.fetchone(
        "SELECT role FROM ledger_members WHERE ledger_id = ? AND user_id = ? AND deleted_at IS NULL",
        (ledger_id, user_id),
    )
    return {
        "id": ledger_id,
        "name": row["name"],
        "icon": row["icon"] or "📒",
        "currency": row["currency"] or "CNY",
        "owner_id": row["owner_id"],
        "role": str(mine["role"]) if mine is not None else "",
        "members": members,
        "is_default": ledger_id == user_id,
        "sort": int(row["sort"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


@router.get("", summary="我参与的账本列表")
def list_ledgers(
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = str(user["id"])
    rows = db.fetchall(
        """
        SELECT l.id, l.name, l.icon, l.currency, l.owner_id, l.sort,
               l.created_at, l.updated_at
        FROM ledgers l
        JOIN ledger_members m
          ON m.ledger_id = l.id AND m.user_id = ? AND m.deleted_at IS NULL
        WHERE l.deleted_at IS NULL
        ORDER BY (l.id = ?) DESC, l.sort ASC, l.created_at ASC
        """,
        (user_id, user_id),
    )
    items = [ledger_public(db, row, user_id) for row in rows]
    return {"items": items, "total": len(items), "default_id": user_id}


@router.post("", summary="新建账本", status_code=status.HTTP_201_CREATED)
def create_ledger(
    payload: LedgerCreate,
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = str(user["id"])
    timestamp = now_iso()
    with db.transaction() as conn:
        total = int(
            conn.execute(
                """
                SELECT COUNT(*) AS n FROM ledgers l
                JOIN ledger_members m ON m.ledger_id = l.id AND m.user_id = ? AND m.deleted_at IS NULL
                WHERE l.deleted_at IS NULL
                """,
                (user_id,),
            ).fetchone()["n"]
        )
        if total >= MAX_LEDGERS_PER_USER:
            raise AppError(
                "ledger.limit",
                status.HTTP_409_CONFLICT,
                f"最多只能有 {MAX_LEDGERS_PER_USER} 个账本",
            )
        ledger_id = str(uuid.uuid4())
        next_sort = int(
            conn.execute(
                "SELECT COALESCE(MAX(sort), -1) + 1 AS s FROM ledgers WHERE owner_id = ?",
                (user_id,),
            ).fetchone()["s"]
        )
        conn.execute(
            """
            INSERT INTO ledgers (
                id, owner_id, name, icon, currency, sort, created_at, updated_at, deleted_at
            ) VALUES (?, ?, ?, ?, 'CNY', ?, ?, ?, NULL)
            """,
            (
                ledger_id,
                user_id,
                payload.name,
                payload.icon or "📒",
                next_sort,
                timestamp,
                timestamp,
            ),
        )
        conn.execute(
            """
            INSERT INTO ledger_members (
                ledger_id, user_id, role, created_at, updated_at, deleted_at
            ) VALUES (?, ?, 'owner', ?, ?, NULL)
            """,
            (ledger_id, user_id, timestamp, timestamp),
        )
        row = conn.execute(
            """
            SELECT id, name, icon, currency, owner_id, sort, created_at, updated_at
            FROM ledgers WHERE id = ?
            """,
            (ledger_id,),
        ).fetchone()
    assert row is not None
    return ledger_public(db, row, user_id)


@router.get("/{ledger_id}", summary="账本详情")
def get_ledger(
    ledger_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = str(user["id"])
    require_role(db, ledger_id, user_id, "member")
    row = db.fetchone(
        """
        SELECT id, name, icon, currency, owner_id, sort, created_at, updated_at
        FROM ledgers WHERE id = ? AND deleted_at IS NULL
        """,
        (ledger_id,),
    )
    if row is None:
        raise AppError("ledger.not_found", status.HTTP_404_NOT_FOUND, "账本不存在")
    return ledger_public(db, row, user_id)


# 微信小程序 wx.request 不支持 PATCH，补一个 PUT 别名，前端统一走 PUT
@router.put("/{ledger_id}", summary="改名 / 换图标", include_in_schema=False)
@router.patch("/{ledger_id}", summary="改名 / 换图标")
def patch_ledger(
    ledger_id: str,
    payload: LedgerPatch,
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = str(user["id"])
    require_role(db, ledger_id, user_id, "admin")
    fields: list[str] = []
    params: list[Any] = []
    if payload.name is not None:
        fields.append("name = ?")
        params.append(payload.name)
    if payload.icon is not None:
        fields.append("icon = ?")
        params.append(payload.icon)
    if not fields:
        raise AppError(
            "ledger.nothing_to_update", status.HTTP_400_BAD_REQUEST, "没有需要修改的内容"
        )
    fields.append("updated_at = ?")
    params.append(now_iso())
    params.append(ledger_id)
    with db.transaction() as conn:
        conn.execute(f"UPDATE ledgers SET {', '.join(fields)} WHERE id = ?", params)
    return get_ledger(ledger_id, user, db)


@router.delete("/{ledger_id}", summary="删除账本（软删）")
def delete_ledger(
    ledger_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = str(user["id"])
    require_role(db, ledger_id, user_id, "owner")
    if ledger_id == user_id:
        # 默认账本兜底承载「没选账本」时的记账，删掉会让历史数据无人认领
        raise AppError(
            "ledger.default_cannot_delete",
            status.HTTP_409_CONFLICT,
            "默认账本不能删除",
        )
    timestamp = now_iso()
    with db.transaction() as conn:
        total = int(
            conn.execute(
                """
                SELECT COUNT(*) AS n FROM ledgers l
                JOIN ledger_members m ON m.ledger_id = l.id AND m.user_id = ? AND m.deleted_at IS NULL
                WHERE l.deleted_at IS NULL
                """,
                (user_id,),
            ).fetchone()["n"]
        )
        if total <= 1:
            raise AppError("ledger.last_one", status.HTTP_409_CONFLICT, "至少要保留一个账本")
        conn.execute(
            "UPDATE ledgers SET deleted_at = ?, updated_at = ? WHERE id = ?",
            (timestamp, timestamp, ledger_id),
        )
    return {"id": ledger_id, "deleted": True}


@router.get("/{ledger_id}/members", summary="成员列表")
def list_members(
    ledger_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    require_role(db, ledger_id, str(user["id"]), "member")
    rows = db.fetchall(
        """
        SELECT m.user_id, m.role, m.created_at, u.username
        FROM ledger_members m
        JOIN users u ON u.id = m.user_id
        WHERE m.ledger_id = ? AND m.deleted_at IS NULL AND u.deleted_at IS NULL
        ORDER BY CASE m.role WHEN 'owner' THEN 0 WHEN 'admin' THEN 1 ELSE 2 END, m.created_at ASC
        """,
        (ledger_id,),
    )
    return {
        "items": [
            {
                "user_id": row["user_id"],
                "username": row["username"],
                "role": row["role"],
                "joined_at": row["created_at"],
            }
            for row in rows
        ]
    }


@router.post("/{ledger_id}/invites", summary="生成邀请码", status_code=status.HTTP_201_CREATED)
def create_invite(
    ledger_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = str(user["id"])
    require_role(db, ledger_id, user_id, "admin")
    members = int(
        db.scalar(
            "SELECT COUNT(*) FROM ledger_members WHERE ledger_id = ? AND deleted_at IS NULL",
            (ledger_id,),
        )
        or 0
    )
    if members >= MAX_MEMBERS_PER_LEDGER:
        raise AppError(
            "ledger.member_limit",
            status.HTTP_409_CONFLICT,
            f"一个账本最多 {MAX_MEMBERS_PER_LEDGER} 人",
        )
    code = secrets.token_hex(4).upper()
    timestamp = now_iso()
    expires_at = _iso_after(INVITE_DAYS)
    with db.transaction() as conn:
        conn.execute(
            """
            INSERT INTO ledger_invites (
                code, ledger_id, inviter_id, role, expires_at, used_at, used_by, created_at
            ) VALUES (?, ?, ?, 'member', ?, NULL, NULL, ?)
            """,
            (code, ledger_id, user_id, expires_at, timestamp),
        )
    return {"code": code, "ledger_id": ledger_id, "expires_at": expires_at}


@router.post("/join", summary="用邀请码加入账本")
def join_ledger(
    payload: InviteJoin,
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = str(user["id"])
    timestamp = now_iso()
    with db.transaction() as conn:
        invite = conn.execute(
            """
            SELECT code, ledger_id, role, expires_at, used_at
            FROM ledger_invites WHERE code = ?
            """,
            (payload.code,),
        ).fetchone()
        if invite is None:
            raise AppError("ledger.invite_invalid", status.HTTP_404_NOT_FOUND, "邀请码不存在")
        if invite["used_at"] is not None:
            raise AppError("ledger.invite_used", status.HTTP_409_CONFLICT, "邀请码已被使用")
        expires_at = invite["expires_at"]
        if expires_at is not None and expires_at < timestamp:
            raise AppError("ledger.invite_expired", status.HTTP_409_CONFLICT, "邀请码已过期")
        ledger_id = str(invite["ledger_id"])
        ledger = conn.execute(
            "SELECT id, owner_id, name, icon, currency, sort, created_at, updated_at FROM ledgers WHERE id = ? AND deleted_at IS NULL",
            (ledger_id,),
        ).fetchone()
        if ledger is None:
            raise AppError("ledger.not_found", status.HTTP_404_NOT_FOUND, "账本已被删除")
        members = int(
            conn.execute(
                "SELECT COUNT(*) AS n FROM ledger_members WHERE ledger_id = ? AND deleted_at IS NULL",
                (ledger_id,),
            ).fetchone()["n"]
        )
        existing = conn.execute(
            "SELECT deleted_at FROM ledger_members WHERE ledger_id = ? AND user_id = ?",
            (ledger_id, user_id),
        ).fetchone()
        if existing is None:
            if members >= MAX_MEMBERS_PER_LEDGER:
                raise AppError(
                    "ledger.member_limit",
                    status.HTTP_409_CONFLICT,
                    f"一个账本最多 {MAX_MEMBERS_PER_LEDGER} 人",
                )
            conn.execute(
                """
                INSERT INTO ledger_members (
                    ledger_id, user_id, role, created_at, updated_at, deleted_at
                ) VALUES (?, ?, ?, ?, ?, NULL)
                """,
                (ledger_id, user_id, str(invite["role"]), timestamp, timestamp),
            )
        elif existing["deleted_at"] is not None:
            conn.execute(
                """
                UPDATE ledger_members SET deleted_at = NULL, role = ?, updated_at = ?
                WHERE ledger_id = ? AND user_id = ?
                """,
                (str(invite["role"]), timestamp, ledger_id, user_id),
            )
        conn.execute(
            "UPDATE ledger_invites SET used_at = ?, used_by = ? WHERE code = ?",
            (timestamp, user_id, payload.code),
        )
        owner_id = str(ledger["owner_id"])
        if owner_id != user_id:
            push_notification(
                conn,
                user_id=owner_id,
                ledger_id=ledger_id,
                kind="ledger.member_joined",
                title="有成员加入账本",
                body=f"{user['username']} 加入了「{ledger['name']}」",
                payload={
                    "ledger_id": ledger_id,
                    "ledger": str(ledger["name"]),
                    "member_id": user_id,
                    "name": str(user["username"]),
                },
                timestamp=timestamp,
            )
    return ledger_public(db, ledger, user_id)


@router.delete("/{ledger_id}/members/{member_id}", summary="移除成员 / 退出账本")
def remove_member(
    ledger_id: str,
    member_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = str(user["id"])
    if member_id != user_id:
        require_role(db, ledger_id, user_id, "admin")
    else:
        require_role(db, ledger_id, user_id, "member")
    membership = _membership(db, ledger_id, member_id)
    if membership is None:
        raise AppError("ledger.member_not_found", status.HTTP_404_NOT_FOUND, "成员不存在")
    if membership["role"] == "owner":
        raise AppError("ledger.owner_cannot_leave", status.HTTP_409_CONFLICT, "账本创建者不能退出")
    timestamp = now_iso()
    with db.transaction() as conn:
        conn.execute(
            """
            UPDATE ledger_members SET deleted_at = ?, updated_at = ?
            WHERE ledger_id = ? AND user_id = ?
            """,
            (timestamp, timestamp, ledger_id, member_id),
        )
    return {"ledger_id": ledger_id, "user_id": member_id, "removed": True}
