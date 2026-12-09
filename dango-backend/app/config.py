"""团子账本 · Dango Ledger 配置。

配置优先级：真实环境变量 > 当前目录下的 .env > 代码默认值。
不引入 python-dotenv，保持依赖精简。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

# dango-backend/ 目录：app/config.py 的上一级
BASE_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BASE_DIR / ".env"


def _load_dotenv(path: Path = ENV_FILE) -> None:
    """读取简单的 KEY=VALUE 格式 .env 文件，不覆盖已存在的环境变量。"""

    if not path.is_file():
        return

    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return

    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export ") :].strip()
        if "=" not in line:
            continue

        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip()
        if not key:
            continue
        # 去掉成对的引号
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        os.environ.setdefault(key, value)


def _env_bool(name: str, default: bool) -> bool:
    """把 0/1、true/false、yes/no 等写法解析为布尔值。"""

    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() not in {"0", "false", "no", "off", "none", ""}


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return int(raw.strip())
    except (TypeError, ValueError):
        return default


def _resolve_database_path(raw: str) -> Path:
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = (BASE_DIR / path).resolve()
    return path


_load_dotenv()


@dataclass(frozen=True)
class Settings:
    """运行期配置快照。

    测试可以通过 create_app(database_path=...) 覆盖数据库路径，避免污染正式库。
    """

    database_path: Path
    jwt_secret: str = "dango-ledger-dev-secret-change-me"
    jwt_algorithm: str = "HS256"
    token_expire_minutes: int = 60 * 24 * 7
    # 令牌过期后仍能换新令牌的宽限期（分钟）；0 表示过期就必须重新登录
    refresh_grace_minutes: int = 60 * 24
    dev_token_enabled: bool = True
    host: str = "0.0.0.0"
    port: int = 8000
    reload: bool = False
    cors_origins: tuple[str, ...] = ("*",)
    # 运行环境标记：prod/production 时调试 token 默认关闭、日志更严
    env: str = "dev"
    log_level: str = "INFO"
    request_log: bool = True
    # 认证类接口（登录/注册/调试 token）每 IP 每分钟允许次数
    auth_rate_limit_per_minute: int = 20
    # /docs /redoc /openapi.json：生产默认关闭，避免暴露接口结构
    docs_enabled: bool = True
    trust_forwarded_for: bool = False
    # 周期账单后台调度：没人打开前端时也按小时级周期自动补记（测试里关掉）
    recurring_scheduler: bool = True
    recurring_interval_seconds: int = 6 * 60 * 60
    # 后台维护：每天热备份一次（保留 backup_keep 份），回收站软删数据保留 trash_retention_days 天
    backup_enabled: bool = True
    backup_dir: Path = BASE_DIR / "backups"
    backup_keep: int = 7
    trash_retention_days: int = 30
    # 信用卡还款提醒：还款日前 N 天推送（0 表示关闭）
    credit_remind_days: int = 3
    # AI 记账：服务端默认模型配置。留空则由用户在「AI 设置」页填自己的 Key
    ai_enabled: bool = False
    ai_base_url: str = ""
    ai_model: str = ""
    ai_api_key: str = ""
    ai_timeout_seconds: int = 20
    # 每人每天 AI 识别次数上限（0 表示不限）
    ai_daily_quota: int = 30
    ai_max_image_bytes: int = 4 * 1024 * 1024
    maintenance_interval_seconds: int = 60 * 60
    app_name: str = "团子账本 · Dango Ledger"
    version: str = "1.0.0"

    @classmethod
    def from_env(cls) -> Settings:
        database_raw = os.getenv("DANGO_DATABASE") or os.getenv("DANGO_DB") or "./data/dango.db"
        database_path = _resolve_database_path(database_raw.strip() or "./data/dango.db")

        # 同时兼容 DANGO_JWT_SECRET 与旧名 DANGO_SECRET_KEY
        jwt_secret = (
            os.getenv("DANGO_JWT_SECRET")
            or os.getenv("DANGO_SECRET_KEY")
            or "dango-ledger-dev-secret-change-me"
        )

        origins_raw = os.getenv("DANGO_CORS_ORIGINS") or os.getenv("DANGO_CORS") or "*"
        cors_origins = tuple(
            origin.strip() for origin in origins_raw.split(",") if origin.strip()
        ) or ("*",)

        port = _env_int("DANGO_PORT", 8000)
        if not 1 <= port <= 65535:
            port = 8000

        env_name = (os.getenv("DANGO_ENV") or "dev").strip().lower()
        is_prod = env_name in {"prod", "production"}

        expire_minutes = _env_int("DANGO_TOKEN_EXPIRE_MINUTES", 0)
        if expire_minutes <= 0:
            # 兼容旧配置 DANGO_JWT_HOURS
            expire_hours = _env_int("DANGO_JWT_HOURS", 0)
            expire_minutes = expire_hours * 60 if expire_hours > 0 else 60 * 24 * 7

        return cls(
            database_path=database_path,
            jwt_secret=jwt_secret,
            token_expire_minutes=expire_minutes,
            refresh_grace_minutes=max(0, _env_int("DANGO_REFRESH_GRACE_MINUTES", 60 * 24)),
            # 生产环境默认关闭调试 token：没显式打开就不会有这条后门
            dev_token_enabled=_env_bool("DANGO_DEV_TOKEN", not is_prod),
            env=env_name,
            log_level=(os.getenv("DANGO_LOG_LEVEL") or "INFO").strip().upper() or "INFO",
            request_log=_env_bool("DANGO_REQUEST_LOG", True),
            auth_rate_limit_per_minute=max(1, _env_int("DANGO_AUTH_RATE_LIMIT", 20)),
            trust_forwarded_for=_env_bool("DANGO_TRUST_PROXY", False),
            host=os.getenv("DANGO_HOST", "0.0.0.0").strip() or "0.0.0.0",
            port=port,
            reload=_env_bool("DANGO_RELOAD", False),
            cors_origins=cors_origins,
            docs_enabled=_env_bool("DANGO_DOCS", not is_prod),
            recurring_scheduler=_env_bool("DANGO_RECURRING_SCHEDULER", True),
            recurring_interval_seconds=max(60, _env_int("DANGO_RECURRING_INTERVAL", 6 * 60 * 60)),
            backup_enabled=_env_bool("DANGO_BACKUP", True),
            # 备份默认丢在库文件旁边的 backups/，部署时跟着数据卷走
            backup_dir=_resolve_database_path(
                os.getenv("DANGO_BACKUP_DIR") or str(database_path.parent / "backups")
            ),
            backup_keep=max(1, _env_int("DANGO_BACKUP_KEEP", 7)),
            trash_retention_days=max(0, _env_int("DANGO_TRASH_RETENTION_DAYS", 30)),
            credit_remind_days=max(0, _env_int("DANGO_CREDIT_REMIND_DAYS", 3)),
            ai_enabled=_env_bool("DANGO_AI", False),
            ai_base_url=(os.getenv("DANGO_AI_BASE_URL") or "").strip(),
            ai_model=(os.getenv("DANGO_AI_MODEL") or "").strip(),
            ai_api_key=(os.getenv("DANGO_AI_API_KEY") or "").strip(),
            ai_timeout_seconds=max(5, _env_int("DANGO_AI_TIMEOUT", 20)),
            ai_daily_quota=max(0, _env_int("DANGO_AI_DAILY_QUOTA", 30)),
            ai_max_image_bytes=max(64 * 1024, _env_int("DANGO_AI_MAX_IMAGE", 4 * 1024 * 1024)),
            maintenance_interval_seconds=max(300, _env_int("DANGO_MAINTENANCE_INTERVAL", 60 * 60)),
        )
