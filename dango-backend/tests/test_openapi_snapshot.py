r"""OpenAPI 快照守卫：接口契约变了就必须重新导出 docs/openapi.json。

前端 services/api.uts 是手写映射，没有代码生成，接口一改就可能悄悄漂移。
这里把 create_app().openapi() 和仓库里的快照比字符串，改了没更新就失败。

更新快照：
    .venv\Scripts\python.exe scripts\dump_openapi.py
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "dump_openapi.py"


def _load_render():
    spec = importlib.util.spec_from_file_location("dump_openapi", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.render


def test_openapi_snapshot_matches_app():
    render = _load_render()
    snapshot = Path(__file__).resolve().parents[2] / "docs" / "openapi.json"
    assert snapshot.exists(), "docs/openapi.json 缺失，先跑 scripts/dump_openapi.py"
    current = render()
    saved = snapshot.read_text(encoding="utf-8")
    assert current == saved, "接口契约已变更，请重新导出快照：python scripts/dump_openapi.py"
