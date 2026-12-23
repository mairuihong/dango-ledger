"""AI 记账配置：环境变量给部署级默认，ai_settings 表存用户级覆盖。

优先级：用户自己的 api_key > 服务端 DANGO_AI_API_KEY（需 DANGO_AI_ENABLED=1）> 未配置。
接口地址与模型名同理，用户留空就沿用服务端默认。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from ...config import Settings
from ...db import Database, now_iso


@dataclass(frozen=True)
class AIConfig:
    """一次调用用的生效配置。"""

    enabled: bool
    base_url: str
    model: str
    api_key: str
    daily_quota: int
    timeout_seconds: int
    # user：用用户自己填的密钥；server：用环境变量里的密钥；none：还没配
    source: str

    @property
    def configured(self) -> bool:
        return bool(self.base_url and self.model and self.api_key)


def completions_url(base_url: str) -> str:
    """把用户填的 base_url 补成 chat/completions 完整地址。

    兼容三种写法：到 /v1 为止（OpenAI、DashScope、火山方舟都是这种）、
    已经带 /chat/completions 的完整地址、末尾多写一个斜杠。
    """

    text = (base_url or "").strip().rstrip("/")
    if text.endswith("/chat/completions"):
        return text
    return text + "/chat/completions"


def mask_key(api_key: str) -> str:
    """密钥只回掩码：能看出填没填、填的是不是同一把，但拿不到明文。"""

    text = (api_key or "").strip()
    if not text:
        return ""
    if len(text) <= 8:
        return "••••"
    return "••••" + text[-4:]


def load_row(db: Database, user_id: str) -> dict[str, Any] | None:
    row = db.fetchone(
        """
        SELECT user_id, enabled, base_url, model, api_key, daily_quota, updated_at
        FROM ai_settings
        WHERE user_id = ?
        """,
        (user_id,),
    )
    return dict(row) if row is not None else None


def resolve(db: Database, settings: Settings, user_id: str) -> AIConfig:
    row = load_row(db, user_id)

    user_key = str(row["api_key"] or "").strip() if row else ""
    server_key = settings.ai_api_key.strip() if settings.ai_enabled else ""
    if user_key:
        api_key, source = user_key, "user"
    elif server_key:
        api_key, source = server_key, "server"
    else:
        api_key, source = "", "none"

    base_url = (str(row["base_url"] or "").strip() if row else "") or settings.ai_base_url
    model = (str(row["model"] or "").strip() if row else "") or settings.ai_model
    quota = int(row["daily_quota"] or 0) if row else 0
    if quota <= 0:
        quota = settings.ai_daily_quota
    # 没存过设置行就当开关是开的：配了服务端密钥就能直接用
    enabled = bool(int(row["enabled"] or 0)) if row else True

    return AIConfig(
        enabled=enabled,
        base_url=base_url,
        model=model,
        api_key=api_key,
        daily_quota=max(0, quota),
        timeout_seconds=max(5, settings.ai_timeout_seconds),
        source=source,
    )


def save(
    db: Database,
    user_id: str,
    *,
    enabled: bool,
    base_url: str,
    model: str,
    api_key: str,
    clear_key: bool,
    daily_quota: int,
) -> None:
    """保存用户级配置；api_key 传空表示「沿用原来的」，要清掉得显式 clear_key。"""

    timestamp = now_iso()
    existing = load_row(db, user_id)
    current_key = str(existing["api_key"] or "") if existing else ""
    if clear_key:
        next_key = ""
    elif api_key.strip():
        next_key = api_key.strip()
    else:
        next_key = current_key

    with db.transaction() as conn:
        conn.execute(
            """
            INSERT INTO ai_settings (
                user_id, enabled, base_url, model, api_key, daily_quota,
                created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (user_id) DO UPDATE SET
                enabled = excluded.enabled,
                base_url = excluded.base_url,
                model = excluded.model,
                api_key = excluded.api_key,
                daily_quota = excluded.daily_quota,
                updated_at = excluded.updated_at
            """,
            (
                user_id,
                1 if enabled else 0,
                base_url.strip(),
                model.strip(),
                next_key,
                max(0, daily_quota),
                timestamp,
                timestamp,
            ),
        )
