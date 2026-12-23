"""AI 调用配额：按用户 + 本地日期计数，落在 ai_usage 表。

计价按次算，所以这里只管次数上限：先查余量再放行，成功后再 +1，
失败的调用不扣次数（用户不该为上游抖动买单）。
"""

from __future__ import annotations

from datetime import date

from ...db import Database
from ...errors import AppError


def today() -> str:
    return date.today().isoformat()


def used_today(db: Database, user_id: str, day: str | None = None) -> int:
    row = db.fetchone(
        "SELECT count FROM ai_usage WHERE user_id = ? AND day = ?",
        (user_id, day or today()),
    )
    return int(row["count"]) if row is not None else 0


def ensure_available(db: Database, user_id: str, limit: int) -> int:
    """余量不足直接抛 429；返回已用次数。"""

    used = used_today(db, user_id)
    if limit > 0 and used >= limit:
        raise AppError(
            "ai.quota_exceeded",
            429,
            "今天的 AI 识别次数用完了，可在设置里调高上限",
            {"limit": limit, "used": used},
        )
    return used


def consume(db: Database, user_id: str, day: str | None = None) -> int:
    """记一次成功调用，返回当天累计次数。"""

    stamp = day or today()
    with db.transaction() as conn:
        conn.execute(
            """
            INSERT INTO ai_usage (user_id, day, count) VALUES (?, ?, 1)
            ON CONFLICT (user_id, day) DO UPDATE SET count = count + 1
            """,
            (user_id, stamp),
        )
        row = conn.execute(
            "SELECT count FROM ai_usage WHERE user_id = ? AND day = ?",
            (user_id, stamp),
        ).fetchone()
        return int(row["count"]) if row is not None else 0
