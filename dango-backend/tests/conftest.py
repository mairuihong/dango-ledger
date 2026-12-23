"""pytest fixtures：每个用例使用独立的临时 SQLite。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.main import create_app  # noqa: E402

# v2 简化：下线模块的测试留在 tests/_legacy 备份，不参与收集
collect_ignore = ["_legacy"]


class FakeEmailSender:
    """测试用邮件通道：把验证码留在内存里，不发网络请求。"""

    def __init__(self) -> None:
        self.sent: list[dict[str, object]] = []

    def send(self, email: str, code: str, expires_minutes: int) -> None:
        self.sent.append({"email": email, "code": code, "expires_minutes": expires_minutes})


@pytest.fixture()
def email_outbox() -> FakeEmailSender:
    return FakeEmailSender()


@pytest.fixture()
def app(tmp_path: Path, email_outbox: FakeEmailSender):
    return create_app(
        database_path=tmp_path / "dango-test.db",
        dev_token_enabled=True,
        # 测试不写备份、也不清回收站：维护逻辑用直接调用函数的用例覆盖
        backup_enabled=False,
        trash_retention_days=0,
        email_sender=email_outbox,
    )


@pytest.fixture()
def client(app):
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def db(app):
    return app.state.db
