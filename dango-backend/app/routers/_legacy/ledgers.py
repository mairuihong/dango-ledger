"""账本接口：多账本切换、家庭共享成员（按用户名添加）。

- 默认账本 id 直接复用 user_id（见 db.ensure_default_ledger），前端不传 X-Ledger-Id 时就是它；
- 业务表（accounts / categories / transactions / budgets ...）都带 ledger_id，读写按当前账本隔离；
- 角色：owner 可改名 / 删除 / 添加 / 调整 / 移除成员；admin 可添加 member、调整 member / viewer、移除 member；member 只能记账看账，viewer 只读。
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, Depends, status
from pydantic import BaseModel, Field, field_validator

from ..._legacy.audit import list_logs, record
from ...db import Database, now_iso
from ...deps import get_current_user, get_db
from ...errors import AppError
from ..._legacy.notify import push_notification

router = APIRouter(prefix="/ledgers", tags=["账本"])

MAX_LEDGERS_PER_USER = 20
MAX_MEMBERS_PER_LEDGER = 20
# viewer 是只读角色：能看账本与统计，所有写接口由 deps.get_ledger_id 拦下
ROLE_RANK = {"owner": 3, "admin": 2, "member": 1, "viewer": 0}
ASSIGNABLE_ROLES = ("admin", "member", "viewer")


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


class MemberAdd(BaseModel):
    """把已有账号直接拉进账本：不需要邀请码，也不需要对方先操作。"""

    username: str = Field(min_length=1, max_length=32)
    role: str = Field(default="member")

    @field_validator("username")
    @classmethod
    def _clean_username(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("用户名不能为空")
        return cleaned

    @field_validator("role")
    @classmethod
    def _check_role(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if cleaned not in ASSIGNABLE_ROLES:
            raise ValueError("角色只能是 admin / member / viewer")
        return cleaned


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
        record(
            conn,
            ledger_id=ledger_id,
            user_id=user_id,
            action="ledger.update",
            target=ledger_id,
            detail={"name": payload.name, "icon": payload.icon},
        )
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
        name = conn.execute("SELECT name FROM ledgers WHERE id = ?", (ledger_id,)).fetchone()
        conn.execute(
            "UPDATE ledgers SET deleted_at = ?, updated_at = ? WHERE id = ?",
            (timestamp, timestamp, ledger_id),
        )
        record(
            conn,
            ledger_id=ledger_id,
            user_id=user_id,
            action="ledger.delete",
            target=ledger_id,
            detail={"name": str(name["name"]) if name is not None else ""},
            timestamp=timestamp,
        )
    return {"id": ledger_id, "deleted": True}


@router.get("/{ledger_id}/members", summary="成员列表")
def list_members(
    ledger_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    # 只读成员也能看成员名单：名单是协作上下文，不属于写操作。
    require_role(db, ledger_id, str(user["id"]), "viewer")
    rows = db.fetchall(
        """
        SELECT m.user_id, m.role, m.created_at, u.username
        FROM ledger_members m
        JOIN users u ON u.id = m.user_id
        WHERE m.ledger_id = ? AND m.deleted_at IS NULL AND u.deleted_at IS NULL
        ORDER BY CASE m.role WHEN 'owner' THEN 0 WHEN 'admin' THEN 1 WHEN 'member' THEN 2 ELSE 3 END,
                 m.created_at ASC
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


@router.post(
    "/{ledger_id}/members",
    summary="按用户名添加成员",
    status_code=status.HTTP_201_CREATED,
)
def add_member(
    ledger_id: str,
    payload: MemberAdd,
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    """直接把已有账号加进账本 —— 不走邀请码，管理员输入用户名即可。

    - admin 只能加 member / viewer，只有 owner 能任命 admin；
    - 已在账本里的成员返回 409，不静默改角色（改角色走 PATCH）；
    - 被移除过的成员重新加入时复用原记录，避免成员表堆积重复行。
    """

    user_id = str(user["id"])
    mine = require_role(db, ledger_id, user_id, "admin")
    if mine["role"] != "owner" and ROLE_RANK[payload.role] >= ROLE_RANK["admin"]:
        raise AppError("ledger.forbidden", status.HTTP_403_FORBIDDEN, "只有创建者可以任命管理员")
    ledger = db.fetchone(
        "SELECT name FROM ledgers WHERE id = ? AND deleted_at IS NULL",
        (ledger_id,),
    )
    if ledger is None:
        raise AppError("ledger.not_found", status.HTTP_404_NOT_FOUND, "账本不存在")
    target = db.fetchone(
        "SELECT id, username, deleted_at FROM users WHERE username = ?",
        (payload.username,),
    )
    if target is None or target["deleted_at"] is not None:
        raise AppError("ledger.user_not_found", status.HTTP_404_NOT_FOUND, "用户名不存在")
    target_id = str(target["id"])
    if target_id == user_id:
        raise AppError("ledger.member_exists", status.HTTP_409_CONFLICT, "TA 已经在账本里了")
    timestamp = now_iso()
    with db.transaction() as conn:
        existing = conn.execute(
            "SELECT deleted_at FROM ledger_members WHERE ledger_id = ? AND user_id = ?",
            (ledger_id, target_id),
        ).fetchone()
        if existing is not None and existing["deleted_at"] is None:
            raise AppError("ledger.member_exists", status.HTTP_409_CONFLICT, "TA 已经在账本里了")
        members = int(
            conn.execute(
                "SELECT COUNT(*) AS n FROM ledger_members WHERE ledger_id = ? AND deleted_at IS NULL",
                (ledger_id,),
            ).fetchone()["n"]
        )
        if members >= MAX_MEMBERS_PER_LEDGER:
            raise AppError(
                "ledger.member_limit",
                status.HTTP_409_CONFLICT,
                f"一个账本最多 {MAX_MEMBERS_PER_LEDGER} 人",
            )
        if existing is None:
            conn.execute(
                """
                INSERT INTO ledger_members (
                    ledger_id, user_id, role, created_at, updated_at, deleted_at
                ) VALUES (?, ?, ?, ?, ?, NULL)
                """,
                (ledger_id, target_id, payload.role, timestamp, timestamp),
            )
        else:
            conn.execute(
                """
                UPDATE ledger_members SET deleted_at = NULL, role = ?, updated_at = ?
                WHERE ledger_id = ? AND user_id = ?
                """,
                (payload.role, timestamp, ledger_id, target_id),
            )
        record(
            conn,
            ledger_id=ledger_id,
            user_id=user_id,
            action="member.add",
            target=target_id,
            detail={"role": payload.role, "name": str(target["username"])},
            timestamp=timestamp,
        )
        push_notification(
            conn,
            user_id=target_id,
            ledger_id=ledger_id,
            kind="ledger.added",
            title="你被加入了一个账本",
            body=f"{user['username']} 把你加进了「{ledger['name']}」",
            payload={
                "ledger_id": ledger_id,
                "ledger": str(ledger["name"]),
                "member_id": target_id,
                "name": str(user["username"]),
                "role": payload.role,
            },
            timestamp=timestamp,
        )
    return {
        "user_id": target_id,
        "username": str(target["username"]),
        "role": payload.role,
        "joined_at": timestamp,
    }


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
        record(
            conn,
            ledger_id=ledger_id,
            user_id=user_id,
            action="member.leave" if member_id == user_id else "member.remove",
            target=member_id,
            detail={"role": membership["role"]},
            timestamp=timestamp,
        )
    return {"ledger_id": ledger_id, "user_id": member_id, "removed": True}


class MemberRolePatch(BaseModel):
    role: str

    @field_validator("role")
    @classmethod
    def _check_role(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if cleaned not in ASSIGNABLE_ROLES:
            raise ValueError("角色只能是 admin / member / viewer")
        return cleaned


@router.put("/{ledger_id}/members/{member_id}", summary="调整成员角色", include_in_schema=False)
@router.patch("/{ledger_id}/members/{member_id}", summary="调整成员角色")
def patch_member_role(
    ledger_id: str,
    member_id: str,
    payload: MemberRolePatch,
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    """owner 可以改任意非 owner 成员；admin 只能在自己的权限范围内调 member / viewer。"""

    user_id = str(user["id"])
    mine = require_role(db, ledger_id, user_id, "admin")
    target = _membership(db, ledger_id, member_id)
    if target is None:
        raise AppError("ledger.member_not_found", status.HTTP_404_NOT_FOUND, "成员不存在")
    if target["role"] == "owner" or member_id == target["owner_id"]:
        raise AppError(
            "ledger.owner_cannot_modify", status.HTTP_409_CONFLICT, "不能修改创建者的角色"
        )
    if mine["role"] != "owner" and ROLE_RANK[payload.role] >= ROLE_RANK["admin"]:
        raise AppError("ledger.forbidden", status.HTTP_403_FORBIDDEN, "只有创建者可以任命管理员")
    timestamp = now_iso()
    with db.transaction() as conn:
        conn.execute(
            "UPDATE ledger_members SET role = ?, updated_at = ? WHERE ledger_id = ? AND user_id = ?",
            (payload.role, timestamp, ledger_id, member_id),
        )
        record(
            conn,
            ledger_id=ledger_id,
            user_id=user_id,
            action="member.role",
            target=member_id,
            detail={"from": target["role"], "to": payload.role},
            timestamp=timestamp,
        )
    return {"ledger_id": ledger_id, "user_id": member_id, "role": payload.role}


@router.get("/{ledger_id}/audit", summary="操作记录")
def list_audit(
    ledger_id: str,
    limit: int = 50,
    before: str | None = None,
    user: dict[str, Any] = Depends(get_current_user),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    """只有 admin / owner 能看：member 与 viewer 没有审计视角。"""

    require_role(db, ledger_id, str(user["id"]), "admin")
    size = max(1, min(200, limit))
    items = list_logs(db, ledger_id, limit=size, before=before)
    return {"items": items, "next_before": items[-1]["created_at"] if len(items) == size else None}
