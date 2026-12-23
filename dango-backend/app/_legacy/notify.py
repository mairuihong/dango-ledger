"""通知中心：把预算、账单、成员、分账等事件落成一条记录，前端按需拉取。

设计要点：
- 后端只负责「发生了什么」（kind + 参数），文案由前端按语言包渲染；
- title/body 保留一段中文兜底，方便日志与老客户端；
- dedupe_key 相同的未读通知不重复堆积（例如同一条预算超支每天触发）。
"""

from __future__ import annotations

import json
import sqlite3
import uuid
from typing import Any

from ..db import now_iso


def push_notification(
    conn: sqlite3.Connection,
    *,
    user_id: str,
    ledger_id: str,
    kind: str,
    title: str = "",
    body: str = "",
    payload: dict[str, Any] | None = None,
    timestamp: str | None = None,
    dedupe_key: str | None = None,
) -> str | None:
    """写入一条通知；命中未读去重键时返回 None。"""

    created_at = timestamp or now_iso()
    payload_text = json.dumps(payload or {}, ensure_ascii=False, sort_keys=True)
    if dedupe_key:
        existing = conn.execute(
            """
            SELECT id
            FROM notifications
            WHERE user_id = ? AND ledger_id = ? AND kind = ? AND payload = ?
              AND read_at IS NULL AND deleted_at IS NULL
            """,
            (user_id, ledger_id, kind, payload_text),
        ).fetchone()
        if existing is not None:
            return None

    note_id = str(uuid.uuid4())
    conn.execute(
        """
        INSERT INTO notifications (
            id, user_id, ledger_id, kind, title, body, payload, read_at, created_at, deleted_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, NULL)
        """,
        (note_id, user_id, ledger_id, kind, title, body, payload_text, created_at),
    )
    _prune(conn, user_id, timestamp=created_at)
    return note_id


MAX_PER_USER = 300


def ledger_user_ids(conn: sqlite3.Connection, ledger_id: str) -> list[str]:
    """账本里的所有真人：所有者 + 有效成员；默认账本的 id 就是所有者 id。"""

    rows = conn.execute(
        """
        SELECT owner_id AS user_id FROM ledgers WHERE id = ? AND deleted_at IS NULL
        UNION
        SELECT user_id FROM ledger_members WHERE ledger_id = ? AND deleted_at IS NULL
        """,
        (ledger_id, ledger_id),
    ).fetchall()
    ids = [str(row["user_id"]) for row in rows if row["user_id"]]
    return ids or [ledger_id]


def push_ledger_notification(
    conn: sqlite3.Connection,
    *,
    ledger_id: str,
    kind: str,
    title: str = "",
    body: str = "",
    payload: dict[str, Any] | None = None,
    timestamp: str | None = None,
    dedupe_key: str | None = None,
    exclude: str | None = None,
) -> int:
    """广播给账本成员，返回真正写入的条数；exclude 用来跳过操作者自己。"""

    written = 0
    for user_id in ledger_user_ids(conn, ledger_id):
        if exclude and user_id == exclude:
            continue
        if (
            push_notification(
                conn,
                user_id=user_id,
                ledger_id=ledger_id,
                kind=kind,
                title=title,
                body=body,
                payload=payload,
                timestamp=timestamp,
                dedupe_key=dedupe_key,
            )
            is not None
        ):
            written += 1
    return written


def _prune(conn: sqlite3.Connection, user_id: str, *, timestamp: str) -> None:
    """每个用户只留最近 MAX_PER_USER 条：超出的旧通知软删，避免按天触发的提醒无限堆积。"""

    conn.execute(
        """
        UPDATE notifications SET deleted_at = ?
        WHERE user_id = ? AND deleted_at IS NULL
          AND id NOT IN (
            SELECT id FROM notifications
            WHERE user_id = ? AND deleted_at IS NULL
            ORDER BY created_at DESC, rowid DESC
            LIMIT ?
          )
        """,
        (timestamp, user_id, user_id, MAX_PER_USER),
    )
