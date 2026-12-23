"""后台维护任务：每日热备份 + 回收站过期清理。

两件事都是「没人操作时才该发生」的活，所以挂在 FastAPI 的 lifespan 里按小时轮询：
- 备份：同一天只做一次，失败只记日志，不影响接口；
- 清理：超过保留期的软删数据彻底删除，释放空间并从回收站列表里消失。
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.backup import backup_database
from app.db import Database

logger = logging.getLogger("dango.maintenance")


def backup_if_due(
    database_path: str | Path,
    out_dir: str | Path,
    *,
    keep: int = 7,
    now: datetime | None = None,
) -> Path | None:
    """当天还没备份过就做一次，返回新备份路径；已有当天备份时返回 None。"""

    source = Path(database_path)
    if not source.is_file():
        return None
    # 命名与去重必须用同一个时间基准：备份文件名一旦走真实时钟，
    # 注入 now 的调用就永远查不到自己刚写的那份，同一天会重复备份。
    moment = now or datetime.now(timezone.utc)
    stamp_day = moment.strftime("%Y%m%d")
    target_dir = Path(out_dir)
    if target_dir.is_dir() and any(target_dir.glob(f"{source.stem}-{stamp_day}T*.db")):
        return None
    result = backup_database(source, target_dir, keep=keep, stamp=moment.strftime("%Y%m%dT%H%M%SZ"))
    if not result.ok:
        logger.error("备份完整性校验失败：%s（integrity=%s）", result.path, result.integrity)
        return None
    logger.info("每日备份完成：%s（%d 字节）", result.path, result.bytes)
    return result.path


def purge_expired_trash(
    db: Database, retention_days: int, *, now: datetime | None = None
) -> dict[str, int]:
    """彻底删除超过保留期的回收站数据；仍被在线数据引用的账户/分类跳过。"""

    if retention_days <= 0:
        return {}
    cutoff = ((now or datetime.now(timezone.utc)) - timedelta(days=retention_days)).strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    removed = {"transaction": 0, "account": 0, "category": 0}
    with db.transaction() as conn:
        expired = conn.execute(
            """
            SELECT id, type, account_id, to_account_id FROM transactions
            WHERE deleted_at IS NOT NULL AND deleted_at < ?
            """,
            (cutoff,),
        ).fetchall()
        ids: list[str] = []
        for row in expired:
            ids.append(str(row["id"]))
            if row["type"] not in ("transfer", "transfer_in"):
                continue
            # 转账是一对两条：另一半即使还没到期也一起清，免得到期后剩个孤儿
            pair = conn.execute(
                """
                SELECT id FROM transactions
                WHERE deleted_at IS NOT NULL AND type IN ('transfer', 'transfer_in')
                  AND account_id = ? AND to_account_id = ?
                """,
                (row["to_account_id"], row["account_id"]),
            ).fetchall()
            for found in pair:
                ids.append(str(found["id"]))
        ids = sorted(set(ids))
        if ids:
            placeholders = ",".join("?" * len(ids))
            conn.execute(f"DELETE FROM transactions WHERE id IN ({placeholders})", tuple(ids))
            removed["transaction"] = len(ids)

        expired_accounts = conn.execute(
            "SELECT id FROM accounts WHERE deleted_at IS NOT NULL AND deleted_at < ?", (cutoff,)
        ).fetchall()
        for row in expired_accounts:
            account_id = str(row["id"])
            used = conn.execute(
                """
                SELECT COUNT(*) AS n FROM transactions
                WHERE deleted_at IS NULL AND (account_id = ? OR to_account_id = ?)
                """,
                (account_id, account_id),
            ).fetchone()
            if used is not None and int(used["n"] or 0) > 0:
                continue
            conn.execute(
                "UPDATE transactions SET account_id = NULL WHERE account_id = ?", (account_id,)
            )
            conn.execute(
                "UPDATE transactions SET to_account_id = NULL WHERE to_account_id = ?",
                (account_id,),
            )
            conn.execute("DELETE FROM accounts WHERE id = ?", (account_id,))
            removed["account"] += 1

        expired_categories = conn.execute(
            "SELECT id FROM categories WHERE deleted_at IS NOT NULL AND deleted_at < ?", (cutoff,)
        ).fetchall()
        for row in expired_categories:
            category_id = str(row["id"])
            used = conn.execute(
                "SELECT COUNT(*) AS n FROM transactions WHERE deleted_at IS NULL AND category_id = ?",
                (category_id,),
            ).fetchone()
            if used is not None and int(used["n"] or 0) > 0:
                continue
            children = conn.execute(
                "SELECT COUNT(*) AS n FROM categories WHERE parent_id = ?", (category_id,)
            ).fetchone()
            if children is not None and int(children["n"] or 0) > 0:
                continue
            conn.execute(
                "UPDATE transactions SET category_id = NULL WHERE category_id = ?", (category_id,)
            )
            conn.execute("DELETE FROM categories WHERE id = ?", (category_id,))
            removed["category"] += 1

    if any(removed.values()):
        logger.info("回收站清理完成：%s", removed)
    return removed


async def maintenance_loop(application: Any, interval_seconds: int) -> None:
    """启动即跑一次，之后按 interval 轮询；任何异常都只记日志，不拖垮进程。"""

    state = application.state
    settings = state.settings
    db: Database = state.db
    interval = max(300, interval_seconds)
    while True:
        try:
            if settings.backup_enabled:
                backup_if_due(
                    settings.database_path, settings.backup_dir, keep=settings.backup_keep
                )
            purge_expired_trash(db, settings.trash_retention_days)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - 维护任务不能因为一次失败就停摆
            logger.exception("维护任务执行失败")
        # 必须让 CancelledError 冒出去：吞掉它会让 cancel 失效，
        # lifespan 关闭时 await task 永远等不到结束（表现为测试挂死）。
        await asyncio.sleep(interval)
