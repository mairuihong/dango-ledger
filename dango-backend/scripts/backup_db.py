"""命令行备份入口：python scripts/backup_db.py [--keep N] [--out DIR]"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.backup import backup_database  # noqa: E402
from app.config import BASE_DIR, Settings  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="团子账本 SQLite 热备份")
    parser.add_argument("--db", default=None, help="数据库路径，默认取 DANGO_DATABASE")
    parser.add_argument("--out", default=str(BASE_DIR / "data" / "backups"), help="备份目录")
    parser.add_argument("--keep", type=int, default=7, help="保留份数")
    args = parser.parse_args()

    database = Path(args.db).expanduser() if args.db else Settings.from_env().database_path
    result = backup_database(database, args.out, keep=args.keep)
    print(f"备份: {result.path}  {result.bytes / 1024:.1f} KiB  integrity={result.integrity}")
    for stale in result.removed:
        print(f"清理: {stale.name}")
    return 0 if result.ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
