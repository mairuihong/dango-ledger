"""v2 简化：清理数据库里的遗留表与遗留列（默认只演练，不落盘）。

用法::

    .venv\\Scripts\\python.exe scripts\\prune_legacy_tables.py            # 只打印计划
    .venv\\Scripts\\python.exe scripts\\prune_legacy_tables.py --apply    # 先备份再执行

做的事：
1. 把 data/*.db 复制一份到 data/backups/（带时间戳）；
2. DROP 掉 16 张已下线功能的表；
3. 先删掉建在待删列上的旧索引，再删列（SQLite 不允许删被索引引用的列）；
4. 删掉 transactions 上已下线功能的列（source / fingerprint / receipt_path /
   currency / original_amount / rate）。

代码里已经不再建这些表和列，这里只是把老库的残留物理清掉，属于「观察期结束后的收尾」。
"""

from __future__ import annotations

import argparse
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
BACKUP_DIR = DATA_DIR / "backups"

LEGACY_TABLES = (
    "ledger_members",
    "ledger_invites",
    "transaction_splits",
    "notifications",
    "transaction_tags",
    "recurring_rules",
    "quick_notes",
    "user_tags",
    "templates",
    "debts",
    "goals",
    "receipts",
    "fx_rates",
    "audit_logs",
    "ai_settings",
    "ai_usage",
)

LEGACY_COLUMNS = (
    ("transactions", "source"),
    ("transactions", "fingerprint"),
    ("transactions", "receipt_path"),
    ("transactions", "currency"),
    ("transactions", "original_amount"),
    ("transactions", "rate"),
)


def _tables(conn: sqlite3.Connection) -> set[str]:
    return {
        str(row[0]) for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {str(row[1]) for row in conn.execute(f"PRAGMA table_info({table})")}


def _stale_indexes(conn: sqlite3.Connection, columns: list[tuple[str, str]]) -> list[str]:
    """找出建在待删列上的索引：SQLite 不允许「索引引用了被删列」的 DROP COLUMN。"""

    doomed = {(table, column) for table, column in columns}
    names: list[str] = []
    for row in conn.execute(
        "SELECT name, tbl_name FROM sqlite_master WHERE type='index'"
    ).fetchall():
        name, table = str(row[0]), str(row[1])
        if table not in {t for t, _ in doomed}:
            continue
        used = {str(info[2]) for info in conn.execute(f"PRAGMA index_info({name})")}
        if any((table, column) in doomed for column in used):
            names.append(name)
    return names


def plan(conn: sqlite3.Connection) -> tuple[list[str], list[tuple[str, str]]]:
    present = _tables(conn)
    tables = [name for name in LEGACY_TABLES if name in present]
    columns = [
        (table, column)
        for table, column in LEGACY_COLUMNS
        if table in present and column in _columns(conn, table)
    ]
    return tables, columns


def main() -> int:
    parser = argparse.ArgumentParser(description="清理 v2 简化后的遗留表与列")
    parser.add_argument("--db", default=str(DATA_DIR / "dango.db"), help="数据库路径")
    parser.add_argument("--apply", action="store_true", help="真正执行（默认只演练）")
    args = parser.parse_args()

    path = Path(args.db)
    if not path.exists():
        print(f"数据库不存在：{path}")
        return 1

    conn = sqlite3.connect(str(path))
    try:
        tables, columns = plan(conn)
        print(f"待删表 {len(tables)} 张：{', '.join(tables) or '（无）'}")
        print(f"待删列 {len(columns)} 个：{', '.join(f'{t}.{c}' for t, c in columns) or '（无）'}")
        if not args.apply:
            print("演练模式：未修改任何数据。加 --apply 执行。")
            return 0
        if not tables and not columns:
            print("没有需要清理的内容。")
            return 0

        BACKUP_DIR.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = BACKUP_DIR / f"{path.stem}-prune-{stamp}.db"
        shutil.copyfile(path, backup)
        print(f"已备份到 {backup}")

        conn.execute("PRAGMA foreign_keys = OFF")
        stale = _stale_indexes(conn, columns)
        for name in stale:
            conn.execute(f"DROP INDEX IF EXISTS {name}")
        for name in tables:
            conn.execute(f"DROP TABLE IF EXISTS {name}")
        for table, column in columns:
            conn.execute(f"ALTER TABLE {table} DROP COLUMN {column}")
        conn.commit()
        print("清理完成。")
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
