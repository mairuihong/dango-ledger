"""后台维护任务：每日热备份 + 回收站过期清理 + 信用卡还款提醒。

两件事都是「没人操作时才该发生」的活，所以挂在 FastAPI 的 lifespan 里按小时轮询：
- 备份：同一天只做一次，失败只记日志，不影响接口；
- 清理：超过保留期的软删数据彻底删除，释放空间并从回收站列表里消失；
- 提醒：还款日前 N 天给账本成员推一条通知，同一张卡同一个还款日只推一次。
"""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from app.backup import backup_database
from app.db import Database
from app.notify import push_ledger_notification

logger = logging.getLogger("dango.maintenance")

# 还款日提前几天开始提醒；到期当天与逾期（余额仍为负）各再提醒一次。
CREDIT_REMIND_WITHIN_DAYS = 3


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
    removed = {"transaction": 0, "account": 0, "category": 0, "recurring": 0}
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
            conn.execute(
                f"DELETE FROM transaction_tags WHERE transaction_id IN ({placeholders})", tuple(ids)
            )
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
            conn.execute(
                "UPDATE recurring_rules SET account_id = NULL WHERE account_id = ?", (account_id,)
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
            conn.execute(
                "UPDATE recurring_rules SET category_id = NULL WHERE category_id = ?",
                (category_id,),
            )
            conn.execute("DELETE FROM categories WHERE id = ?", (category_id,))
            removed["category"] += 1

        cursor = conn.execute(
            "DELETE FROM recurring_rules WHERE deleted_at IS NOT NULL AND deleted_at < ?", (cutoff,)
        )
        removed["recurring"] = int(cursor.rowcount or 0)

    if any(removed.values()):
        logger.info("回收站清理完成：%s", removed)
    return removed


def _next_due(today: date, due_day: int) -> date:
    """下一次还款日：本月还没到就是本月，否则顺延到下月（一律按 28 号封顶，避开 31 号）。"""

    day = min(max(1, due_day), 28)
    if day >= today.day:
        return today.replace(day=day)
    year = today.year + (1 if today.month == 12 else 0)
    month = 1 if today.month == 12 else today.month + 1
    return date(year, month, day)


def notify_credit_due(
    db: Database, *, within_days: int = CREDIT_REMIND_WITHIN_DAYS, now: datetime | None = None
) -> int:
    """给「还款日临近且有欠款」的信用卡推通知，返回写入的条数。

    信用卡余额为负表示欠款（与 account_public 的 credit_used 一致）；
    同一张卡同一个还款日只推一次，靠 dedupe_key + payload 去重。
    """

    if within_days < 0:
        return 0
    moment = now or datetime.now(timezone.utc)
    today = moment.date()
    stamp = moment.strftime("%Y-%m-%dT%H:%M:%SZ")
    written = 0
    with db.transaction() as conn:
        rows = conn.execute(
            """
            SELECT id, ledger_id, name, balance, due_day
            FROM accounts
            WHERE type = 'credit' AND deleted_at IS NULL AND due_day > 0 AND balance < 0
            """
        ).fetchall()
        for row in rows:
            due = _next_due(today, int(row["due_day"]))
            days_left = (due - today).days
            if days_left > within_days:
                continue
            owed = abs(int(row["balance"]))
            written += push_ledger_notification(
                conn,
                ledger_id=str(row["ledger_id"]),
                kind="credit.due",
                title="信用卡还款提醒",
                body=f"{row['name']} 还有 {days_left} 天到还款日，待还 {owed / 100:.2f} 元",
                payload={
                    "account_id": str(row["id"]),
                    "account_name": str(row["name"]),
                    "days_left": days_left,
                    "due_date": due.isoformat(),
                    "amount": owed,
                },
                timestamp=stamp,
                dedupe_key=f"credit:{row['id']}:{due.isoformat()}",
            )
    if written:
        logger.info("信用卡还款提醒已推送 %d 条", written)
    return written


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
            notify_credit_due(db, within_days=settings.credit_remind_days)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - 维护任务不能因为一次失败就停摆
            logger.exception("维护任务执行失败")
        # 必须让 CancelledError 冒出去：吞掉它会让 cancel 失效，
        # lifespan 关闭时 await task 永远等不到结束（表现为测试挂死）。
        await asyncio.sleep(interval)
