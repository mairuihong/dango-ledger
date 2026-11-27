"""清理软删墓碑：把 deleted_at 早于保留期的行真正删除。

所有删除都是墓碑（deleted_at 非空），库里只增不减。这个脚本按保留期
把过期墓碑物理删除，同时清掉它们的小票图片，避免数据与磁盘无限增长。

用法：
  python scripts/purge_deleted.py --keep-days 30            # 默认只统计，不删
  python scripts/purge_deleted.py --keep-days 30 --apply    # 真的执行
  python scripts/purge_deleted.py --include-users --apply   # 连注销账号一起删
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import BASE_DIR, Settings  # noqa: E402

# 只处理带 deleted_at 的表：budgets / transaction_tags 没有墓碑列，
# 注销账号时它们是被直接 DELETE 的，库里不会留过期行。
# 按依赖顺序清理：先删子表，再删父表。
# users 默认保留：注销后行还在，能挡住用户名被重复占用（所有接口都过滤 deleted_at）。
TABLES = (
    "transactions",
    "recurring_rules",
    "accounts",
    "categories",
)


def iso_before(days: int) -> str:
    """保留期截止时间，格式与库里 deleted_at 一致（UTC ISO8601 + Z）。"""

    cutoff = datetime.now(timezone.utc) - timedelta(days=days)
    return cutoff.strftime("%Y-%m-%dT%H:%M:%SZ")


def count_expired(conn: sqlite3.Connection, table: str, cutoff: str) -> int:
    row = conn.execute(
        f"SELECT COUNT(*) FROM {table} WHERE deleted_at IS NOT NULL AND deleted_at < ?",
        (cutoff,),
    ).fetchone()
    return int(row[0])


def receipt_files(conn: sqlite3.Connection, cutoff: str) -> list[str]:
    """待删除流水关联的小票文件名。"""

    rows = conn.execute(
        "SELECT receipt_path FROM transactions "
        "WHERE deleted_at IS NOT NULL AND deleted_at < ? AND receipt_path IS NOT NULL",
        (cutoff,),
    ).fetchall()
    return [str(row[0]) for row in rows if row[0]]


def main() -> int:
    parser = argparse.ArgumentParser(description="清理过期软删墓碑")
    parser.add_argument("--db", default=None, help="数据库路径，默认取 DANGO_DATABASE")
    parser.add_argument("--keep-days", type=int, default=30, help="保留最近多少天的墓碑（默认 30）")
    parser.add_argument("--apply", action="store_true", help="真的执行删除（默认只统计）")
    parser.add_argument("--include-users", action="store_true", help="连已注销账号一并删除")
    args = parser.parse_args()

    if args.keep_days < 0:
        print("--keep-days 不能为负")
        return 2

    database = Path(args.db).expanduser() if args.db else Settings.from_env().database_path
    if not database.is_file():
        print(f"数据库不存在: {database}")
        return 1

    cutoff = iso_before(args.keep_days)
    tables = list(TABLES)
    if args.include_users:
        tables.append("users")

    conn = sqlite3.connect(str(database), timeout=30.0, isolation_level=None)
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA foreign_keys = ON")

    # 老库可能缺列：只清理确实有墓碑列的表
    def has_tombstone(table: str) -> bool:
        columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        return "deleted_at" in columns

    for table in list(tables):
        if not has_tombstone(table):
            tables.remove(table)
            print(f"跳过 {table}：没有 deleted_at 列")
    try:
        pending = {table: count_expired(conn, table, cutoff) for table in tables}
        receipts = receipt_files(conn, cutoff)
        total = sum(pending.values())

        mode = "执行" if args.apply else "预演"
        print(f"{mode}: 保留 {args.keep_days} 天，截止 {cutoff}，共 {total} 行")
        for table in tables:
            print(f"  {table:20s} {pending[table]:6d}")
        print(f"  小票文件          {len(receipts):6d}")

        if not args.apply:
            print()
            print("加 --apply 才会真正删除；建议先跑 python scripts/backup_db.py")
            return 0

        if total == 0 and not receipts:
            print("没有需要清理的数据")
            return 0

        conn.execute("BEGIN IMMEDIATE")
        try:
            for table in tables:
                if pending[table]:
                    conn.execute(
                        f"DELETE FROM {table} WHERE deleted_at IS NOT NULL AND deleted_at < ?",
                        (cutoff,),
                    )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
    finally:
        conn.close()

    removed = 0
    for name in receipts:
        for candidate in (BASE_DIR / "data" / "receipts" / name, BASE_DIR / "data" / name):
            if candidate.is_file():
                candidate.unlink()
                removed += 1
                break
    print(f"已删除 {total} 行墓碑、{removed} 个小票文件")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
