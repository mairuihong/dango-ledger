# Dango Ledger 后端服务

FastAPI + SQLite 单体后端，为 uni-app x 客户端提供全部业务接口。金额一律整数「分」，时间 ISO8601，主键 UUID。

## 技术栈

| 组件 | 版本 / 说明 |
| --- | --- |
| Python | 3.10+（本机验证 3.12） |
| FastAPI | `>=0.110,<1.0` |
| Uvicorn | `>=0.29,<1.0`（`[standard]`） |
| Pydantic | `>=2.6,<3.0` |
| PyJWT | `>=2.8,<3.0`，HS256 |
| 数据库 | 标准库 `sqlite3`，单文件，WAL |
| 测试 | pytest + httpx `TestClient`，**275 passed**；`pytest-cov` 门禁 `fail_under = 87`（当前 89%） |
| 静态检查 | Ruff（format + check） |
| 其他 | `python-multipart`（上传）、`openpyxl`（Excel 导入）、`httpx`（AI 模型调用 + 测试） |

没有 ORM、没有 Alembic、没有 Redis、没有队列。迁移是 `app/db.py` 里的 `MIGRATIONS` 列表（27 条，幂等 `ALTER`/`CREATE`），启动时按 `schema_migrations` 表逐条施加。

## 目录结构

```
dango-backend/
├─ app/
│  ├─ main.py              应用装配、CORS、静态挂载、启动钩子
│  ├─ config.py            Settings（env 覆盖）+ get_settings()
│  ├─ db.py                连接、PRAGMA、23 张表 DDL、27 条迁移、辅助函数
│  ├─ deps.py              鉴权、get_ledger_id()、分页参数
│  ├─ auth.py              密码哈希、JWT 签发/校验、宽限期解码
│  ├─ errors.py            AppError + 全局异常处理器
│  ├─ schemas.py           Pydantic 请求/响应模型
│  ├─ seed.py              32 条系统分类（i18n_key）
│  ├─ hardening.py         请求 ID、访问日志、限流、生产环境校验
│  ├─ ratelimit.py         滑动窗口限流
│  ├─ notify.py            通知落库与推送入口
│  ├─ importer.py          CSV/Excel 解析、列语义识别、去重
│  ├─ fx.py                汇率折算
│  ├─ recurring_service.py 周期账单补齐
│  ├─ backup.py            SQLite 在线热备份
│  ├─ ai/                  模型配置存储、OpenAI 兼容客户端、草稿归一化、配额
│  └─ routers/             22 个路由模块（见下）
├─ tests/                  27 个 test_*.py + conftest.py + helpers.py
├─ scripts/                backup_db.py / purge_deleted.py / dump_openapi.py
├─ requirements.txt / requirements-dev.txt
├─ pyproject.toml          Ruff 配置
└─ run.py                  本地启动入口
```

## 快速开始

```powershell
cd dango-backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r requirements-dev.txt

python run.py                  # 默认 http://127.0.0.1:8000
```

- 健康检查：`GET /api/health` → `{"status": "ok", ...}`
- 交互式文档：`http://127.0.0.1:8000/docs`（`DANGO_DOCS=0` 可关）
- 数据库文件默认 `dango-backend/data/dango.db`，首次启动自动建表并写入系统分类。

前端联调：手机预览时后端需监听局域网，`DANGO_HOST=0.0.0.0`，前端 `config.uts` 填局域网 IP。

## 配置

全部可用环境变量覆盖（`app/config.py`）：

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `DANGO_DATABASE` / `DANGO_DB` | `data/dango.db` | SQLite 路径 |
| `DANGO_JWT_SECRET` / `DANGO_SECRET_KEY` | 开发默认值 | 生产必须设置，否则启动失败 |
| `DANGO_TOKEN_EXPIRE_MINUTES`（旧 `DANGO_JWT_HOURS`） | `10080`（7 天） | 访问令牌有效期 |
| `DANGO_REFRESH_GRACE_MINUTES` | `1440`（24 小时） | 令牌过期后的续期宽限期；`0` 表示过期必须重登 |
| `DANGO_DEV_TOKEN` | 生产关闭 | `/api/auth/dev-token` 调试令牌 |
| `DANGO_HOST` / `DANGO_PORT` | `127.0.0.1` / `8000` | 监听地址 |
| `DANGO_RELOAD` | `0` | 热重载 |
| `DANGO_CORS_ORIGINS` / `DANGO_CORS` | H5 调试来源 | 逗号分隔 |
| `DANGO_ENV` | `dev` | `prod` 时收紧调试入口 |
| `DANGO_LOG_LEVEL` | `info` | 日志级别 |
| `DANGO_REQUEST_LOG` | 开 | 访问日志一行一条 |
| `DANGO_AUTH_RATE_LIMIT` | `20` | 登录/注册每 IP 每分钟次数 |
| `DANGO_DOCS` | 开 | `/docs`、`/openapi.json` |
| `DANGO_TRUST_PROXY` | 关 | 信任 `X-Forwarded-For` |
| `DANGO_RECURRING_SCHEDULER` | 开 | 内置周期账单调度 |
| `DANGO_RECURRING_INTERVAL` | `21600`（6h，最小 60s） | 调度间隔 |
| `DANGO_AI` | `0` | 服务端统一提供 AI 模型（用户没填自己的密钥时生效） |
| `DANGO_AI_BASE_URL` / `DANGO_AI_MODEL` | 空 | OpenAI 兼容地址与服务端默认模型 |
| `DANGO_AI_API_KEY` | 空 | 服务端密钥；接口只回掩码，日志不写 |
| `DANGO_AI_TIMEOUT` | `20`（最小 5） | 单次模型调用超时（秒） |
| `DANGO_AI_DAILY_QUOTA` | `30` | 每用户每日识别次数，`0` 不限 |
| `DANGO_AI_MAX_IMAGE` | 4MB（最小 64KB） | 送模型的小票图片上限 |
| `DANGO_EMAIL_PROVIDER` | `console` | `console` 打日志 / `webhook` 调邮件网关 / `smtp` 直连邮箱服务商；`prod` 下仍为 `console` 时发码返回 502 |
| `DANGO_EMAIL_WEBHOOK_URL` / `DANGO_EMAIL_WEBHOOK_TOKEN` | 空 | 邮件网关地址与 Bearer 令牌 |
| `DANGO_SMTP_HOST` / `DANGO_SMTP_PORT` / `DANGO_SMTP_FROM` | 空 / `587` / 空 | SMTP 服务器、端口与发件人（`email_provider=smtp` 时生效） |
| `DANGO_SMTP_USERNAME` / `DANGO_SMTP_PASSWORD` / `DANGO_SMTP_STARTTLS` | 空 / 空 / `true` | SMTP 认证与 STARTTLS 开关 |
| `DANGO_EMAIL_DEV_CODE` | 非 prod 开 | 发码响应回 `dev_code`，仅供联调 |
| `DANGO_EMAIL_CODE_EXPIRE_MINUTES` | `5` | 验证码有效期 |
| `DANGO_EMAIL_CODE_RESEND_SECONDS` | `60` | 同一邮箱重发冷却 |
| `DANGO_EMAIL_CODE_HOURLY_LIMIT` | `5` | 同一邮箱每小时上限 |
| `DANGO_EMAIL_CODE_MAX_ATTEMPTS` | `5` | 单条验证码最多试错次数 |
| `DANGO_EMAIL_TOKEN_EXPIRE_MINUTES` | `10` | 验证通过后的 `email_token` 有效期 |

## 接口一览

22 个路由模块，全部挂在 `/api` 下（OpenAPI 快照：79 条路径 / 107 个操作）。除 `/api/health`、`/api/auth/register|login|refresh|email/*` 外都需要 `Authorization: Bearer <token>`；业务请求还建议带 `X-Ledger-Id`。

### 认证 `routers/auth.py`
| 方法 | 路径 | 说明 |
| --- | --- | --- |
| POST | `/api/auth/register` | 注册，成功即建默认账本 |
| POST | `/api/auth/login` | 登录，接受用户名或邮箱，返回 token + 用户 |
| GET | `/api/auth/me` | 当前用户 |
| POST | `/api/auth/password` | 改密码，校验旧密码并轮换令牌 |
| POST | `/api/auth/refresh` | 续期，宽限期内可用过期令牌换新 |
| POST | `/api/auth/logout-all` | 登出所有设备（`token_version` +1） |
| POST | `/api/auth/email/code` | 发验证码：60s 冷却、每小时 5 条，已绑定直接 409 |
| POST | `/api/auth/email/verify` | 校验验证码，返回 10 分钟 `email_token` 与默认用户名 |
| POST | `/api/auth/email/register` | 用 `email_token` 建账号，成功即建默认账本并登录 |
| POST | `/api/auth/email/bind` | 用 `email_token` + 用户名密码绑定已有账号 |

### 账本 `routers/ledgers.py`（10）
`GET /`、`POST /`、`GET /{id}`、`PUT /{id}`、`PATCH /{id}`（别名，微信不支持 PATCH）、`DELETE /{id}`、`GET /{id}/members`、`POST /{id}/members`（按用户名添加）、`PUT/PATCH /{id}/members/{member_id}`（改角色）、`DELETE /{id}/members/{member_id}`、`GET /{id}/audit`。
限额 20 个账本 / 20 名成员；添加成员只需对方用户名，不需要邀请码；默认账本（id = user_id）不可删。

### 账户 `routers/accounts.py`（5）
`GET /`（含 `total_balance`）、`POST /`、`POST /recalc`（按流水重算余额）、`PUT /{id}`、`DELETE /{id}`。

### 分类 `routers/categories.py`（3）
`GET /`（系统分类 + 本账本自定义）、`POST /`、`DELETE /{id}`。系统分类只读，带 `i18n_key` 与 `is_system`。

### 流水 `routers/transactions.py`（7）
`GET /`（多条件筛选 + 分页）、`GET /detail/{id}`（单条详情，编辑页用）、`POST /`、`PUT /{id}`、`DELETE /{id}`（软删）、`GET /deleted`、`POST /{id}/restore`。

### 分账 `routers/splits.py`（6）
`GET /`、`GET /summary`、`GET /transaction/{id}`、`PUT /transaction/{id}`（整体替换）、`POST /{id}/settle`、`DELETE /{id}`。

### 预算 `routers/budgets.py`（2）
`GET /`（可带 `month`）、`PUT /`（整月总额或按分类）。

### 统计 `routers/stats.py`（5）
`GET /overview`、`/categories`、`/dimensions`、`/monthly-trend`、`/annual`。

### 导入 `routers/imports.py`（3）
`POST /preview`（解析预览）、`POST /file`（上传 CSV/Excel）、`POST /commit`（按 sha256 指纹去重落库，单次 ≤2000 行）。

### 周期账单 `routers/recurring.py`（5）
`GET /`、`POST /`、`PUT /{id}`、`DELETE /{id}`、`POST /apply`（补齐到今天，单次 ≤24 个月，幂等）。

### 标签 `routers/tags.py`（5）
`GET /`、`GET /library`、`POST /`、`PATCH /{id}`、`DELETE /{id}`。一条流水最多 8 个标签、每个 16 字。

### 快捷备注 `routers/quick_notes.py`（4）
`GET /`、`POST /`、`PATCH /{id}/pin`、`DELETE /{id}`。列表按 `pinned DESC, use_count DESC, updated_at DESC, rowid DESC` 排序（兜底方向与 `updated_at` 一致，避免同秒内乱序）。

### 导出 / 注销 `routers/export.py`、`routers/privacy.py`
`GET /api/export?format=csv|json`（CSV 带 BOM、支出记负数）；`DELETE /api/me?confirm=delete`。

### 小票 `routers/receipts.py`（7）
`POST|GET|DELETE /{tx}/receipt`、`GET|POST /{tx}/receipts`、`GET /{tx}/receipts/{rid}/file`、`DELETE /{tx}/receipts/{rid}`。文件存 `data/receipts/<user_id>/`，仅本人可读；JPEG/PNG/WebP ≤4MB。

### 通知 `routers/notifications.py`（5）
`GET /`（`unread_only`、分页、返 `total/unread/has_more`）、`GET /unread`、`POST /read-all`、`POST /{id}/read`（切换已读）、`DELETE /{id}`（软删）。按真实 `user_id` 查询，每人最多保留最近 300 条。

产生通知的触发点：预算超支（`budget.over`）、债务逾期（`debt.overdue`，打开债务列表时惰性生成）、目标达成（`goal.achieved`）、成员加入账本（`ledger.member_joined`）、AA 结清（`split.settled`）。文字由前端按 `kind` + `payload` 本地化，服务端中文只作兜底。

### AI 记账 `routers/ai.py`（6）
`GET /status`（启用状态 + 密钥来源 + 当日用量）、`GET|PUT /settings`（密钥只回掩码 `••••1234`）、`POST /test`（连通测试）、`POST /text`（一句话 → 草稿）、`POST /receipt`（小票图片 → 草稿，multipart）、`POST /suggest-category`（纯本地按历史备注推荐分类，不耗配额）。
草稿只返回 `items[]`（type / amount 分 / occurred_at / note / category_id / account_id / confidence），**从不写 `transactions`**；写库仍走 `POST /api/transactions`（可带 `source="ai"`）。图片只在内存中转给模型，不落盘、不进 `receipts` 表。错误码 `ai.disabled|not_configured|quota_exceeded|upstream_failed|timeout|bad_response|image_unsupported|image_too_large|nothing_found`。

### 回收站 `routers/trash.py`（3）
`GET /`（≤100 条）、`POST /{kind}/{id}/restore`、`DELETE /{kind}/{id}`（彻底删）。

### 模板 / 债务 / 目标 / 外币 `routers/templates.py`、`debts.py`、`goals.py`、`fx.py`
模板 `GET /`、`POST /`、`PUT /{id}`、`POST /{id}/use`、`DELETE /{id}`；
债务 `GET /`、`POST /`、`PUT /{id}`、`POST /{id}/settlements`、`DELETE /{id}`；
目标 `GET /`、`POST /`、`PUT /{id}`、`POST /{id}/deposit`、`DELETE /{id}`；
外币 `GET /api/fx`、`PUT /api/fx/{code}`（基准币种锁定，非法币种码拒绝）。

## 数据库

23 张表 + `schema_migrations`：

`users`、`accounts`、`ledgers`、`ledger_members`、`ledger_invites`（历史表，已停用）、`transaction_splits`、`notifications`、`categories`、`transactions`、`budgets`、`transaction_tags`、`recurring_rules`、`quick_notes`、`user_tags`、`templates`、`debts`、`goals`、`receipts`、`fx_rates`、`audit_logs`、`ai_settings`、`ai_usage`、`schema_migrations`。

- 连接 PRAGMA：`foreign_keys=ON`、`journal_mode=WAL`、`synchronous=NORMAL`、`busy_timeout`。
- 12 张按账本隔离的表登记在 `db.LEDGER_SCOPED_TABLES`，查询必须同时带 `user_id` 与 `ledger_id`；这 12 张表都建了 `(ledger_id, ...)` 复合索引。
- 系统分类固定 `user_id='__system__'`、`ledger_id` 空串，故分类查询条件是 `(ledger_id=? OR user_id='__system__')`。

## 关键规则

**余额**：账户余额不是累加日志，而是每次写入时就地修正，并提供 `POST /api/accounts/recalc` 全量重算兜底。
- 收入：`balance += amount`
- 支出：`balance -= amount`
- 转账：源 `-= amount`，目标 `+= amount`，并生成配对流水

**转账**：一条转账 = 两条流水（`transfer` + `transfer_in`，`pair_id` 互相指向）。编辑或删除必须成对处理。

**删除与统计**：删除写 `deleted_at` 墓碑，回收站可还原；统计、余额、列表一律过滤 `deleted_at IS NULL`。统计只算 `income` / `expense`，转账不计收支。

**分账**：只有 `expense` 可拆；参与方合计必须等于流水金额；已结清锁定；参与方必须是本账本成员并按 casefold 去重。删流水级联软删分账，还原一并恢复。

**幂等**：写请求可带 `client_request_id`（8–64 位），后端按 `(user_id, client_request_id)` 判重，重放只返回既有结果并带 `idempotent: true`。前端只在 `GET` 或带该字段的写请求上自动重放 401。

**错误**：统一 `AppError(code, status, message, params, headers)`，响应体

```json
{"detail": "账户不存在", "code": "account.not_found", "params": {}}
```

客户端按 `code` 本地化，`detail` 只作兜底。401 透传 `WWW-Authenticate: Bearer`；422 统一 `validation.invalid` + `params.field`。新增错误码要同步 5 份前端语言包的 `error.<code>`。

**加固**：每响应带 `X-Request-Id`；访问日志一行一条；登录/注册/调试令牌按 IP 滑动窗口限流（默认 20/min，超限 429 + `Retry-After`）；`DANGO_ENV=prod` 时调试令牌默认关闭、默认 JWT 密钥直接拒绝启动。

**调度**：`recurring_service` 在应用启动后按 `DANGO_RECURRING_INTERVAL` 补齐到期周期账单，单进程内运行（多副本部署需只开一个实例或置 `DANGO_RECURRING_SCHEDULER=0`）。

## 测试

```powershell
cd dango-backend
.venv\Scripts\python.exe -m ruff format --check .
.venv\Scripts\python.exe -m ruff check .
.venv\Scripts\python.exe -m pytest tests -q
```

当前 **275 passed**、覆盖率 **89.09%**（门禁 87%）。覆盖命令：

```powershell
.venv\Scripts\python.exe -m pytest -q --cov=app --cov-report=term-missing
.venv\Scripts\python.exe scripts\dump_openapi.py   # 契约变了要重导 docs/openapi.json
```

测试用 `tmp_path` 临时库，互不干扰：

| 文件 | 覆盖 |
| --- | --- |
| `test_auth.py` / `test_token_refresh_grace.py` | 注册登录、令牌轮换、宽限期续期 |
| `test_accounts.py` / `test_no_account.py` | 账户 CRUD、不绑账户的支出 |
| `test_categories.py` | 系统分类只读、自定义分类 |
| `test_transactions.py` / `test_transaction_detail.py` | 筛选、转账配对、详情接口 |
| `test_ledgers.py` / `test_splits.py` | 多账本、成员、邀请、AA 分账 |
| `test_a_features.py` / `test_b_features.py` | 导入、周期、回收站、标签、导出、注销 |
| `test_p1_features.py` / `test_p2_features.py` | 小票、模板、债务、目标、外币 |
| `test_budgets_stats.py` | 预算、统计口径、年度报告 |
| `test_errors.py` / `test_hardening.py` | 错误码契约、请求 ID、限流、生产校验 |
| `test_tags_quick_notes.py` | 标签筛选、备注置顶 |
| `test_ai.py` | 模型配置往返、密钥掩码、文字 / 图片草稿、配额、上游异常、本地分类建议 |

## 部署

生产部署（Docker、systemd、Caddy/nginx 反代、备份轮转、排障）见 [`../deploy/README.md`](../deploy/README.md)。速记：

- 单进程 `uvicorn`（SQLite 写并发有限，多 worker 收益低、调度会重复）。
- 备份：`python scripts/backup_db.py`（在线备份 + `integrity_check` + 按份数轮转）。
- 反向代理必须转发 `Authorization`、`X-Ledger-Id`、`X-Request-Id`。

## 不做的事

- 不做离线同步与本地数据库：服务端是唯一数据源，前端不落盘。
- 不做本地 OCR：小票识别交给可配置的视觉模型，且只产草稿、不自动入库。
- 不做银行直连。
- 不做多币种记账（只做汇率折算展示，本位币 CNY）。
- 不引入 ORM / 消息队列 / Redis：SQLite + 进程内调度足够当前规模。
