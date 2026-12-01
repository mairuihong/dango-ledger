r"""导出 OpenAPI 快照，供前端手写映射核对、CI 契约比对使用。

用法（在 dango-backend 目录）：
    .venv\Scripts\python.exe scripts\dump_openapi.py

会把 app.openapi() 写到 ../docs/openapi.json（排序稳定，便于 diff）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.main import create_app  # noqa: E402

SNAPSHOT = Path(__file__).resolve().parents[2] / "docs" / "openapi.json"


def render() -> str:
    schema = create_app().openapi()
    return json.dumps(schema, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def main() -> int:
    SNAPSHOT.parent.mkdir(parents=True, exist_ok=True)
    text = render()
    SNAPSHOT.write_text(text, encoding="utf-8")
    schema = json.loads(text)
    print(f"wrote {SNAPSHOT} ({len(text)} bytes, {len(schema['paths'])} paths)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
