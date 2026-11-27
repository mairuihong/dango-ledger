"""SQLite 在线备份与轮转。

用 sqlite3 的 backup API 做「热备份」：不需要停服务，也不会读到写了一半的页。
备份完立刻跑 PRAGMA integrity_check，坏的备份当场发现而不是等到恢复时。
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


@dataclass(frozen=True)
class BackupResult:
    path: Path
    bytes: int
    integrity: str
    removed: tuple[Path, ...]

    @property
    def ok(self) -> bool:
        return self.integrity == "ok"


def backup_database(
    database_path: str | Path,
    out_dir: str | Path,
    *,
    keep: int = 7,
    stamp: str | None = None,
) -> BackupResult:
    """把 database_path 热备份到 out_dir，只保留最近的 keep 份。"""

    source = Path(database_path).expanduser()
    if not source.is_file():
        raise FileNotFoundError(f"找不到数据库文件：{source}")

    target_dir = Path(out_dir).expanduser()
    target_dir.mkdir(parents=True, exist_ok=True)

    stamp = stamp or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = target_dir / f"{source.stem}-{stamp}.db"

    # 源库只读打开，避免备份过程给正式库加写锁
    src = sqlite3.connect(f"file:{source}?mode=ro", uri=True)
    try:
        dst = sqlite3.connect(target)
        try:
            src.backup(dst)
            integrity_row = dst.execute("PRAGMA integrity_check").fetchone()
            integrity = str(integrity_row[0]) if integrity_row else "unknown"
        finally:
            dst.close()
    finally:
        src.close()

    removed: list[Path] = []
    if keep > 0:
        siblings = sorted(target_dir.glob(f"{source.stem}-*.db"), key=lambda p: p.stat().st_mtime)
        for stale in siblings[: max(len(siblings) - keep, 0)]:
            try:
                stale.unlink()
            except OSError:
                continue
            removed.append(stale)

    return BackupResult(
        path=target, bytes=target.stat().st_size, integrity=integrity, removed=tuple(removed)
    )
