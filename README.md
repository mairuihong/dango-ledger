# 🍡 Dango Ledger · 团子账本

在线账本：所有平台的数据都走 HTTP 接口，服务端 SQLite 是唯一数据源；前端不落盘、不做离线同步。

当前规模：**24 个页面**、**21 组后端接口**、**23 张表**、**5 种语言**、后端 **275 个 pytest 用例（覆盖率 89%）**、前端 **81 项单测 + 12 段静态检查**。

## 现在能做什么

| 模块 | 内容 |
| --- | --- |
| 记账 | 支出 / 收入 / 转账；四则运算键盘（`÷ × − + = %`）；账户可选（不绑账户只影响统计）；日期快捷（今天 / 昨天）；常用备注；标签；小票附件 |
| 账本 | 多账本切换与新建、按用户名添加成员、成员管理与角色（所有者 / 管理员 / 成员 / 只读）、操作记录、改名 / 删除；请求头 `X-Ledger-Id` 隔离数据 |
| AA 分账 | 一笔支出拆给多人、按人汇总应收应付、结清、删除；结清时给对方推通知 |
| 明细与统计 | 月份切换、类型 / 分类 / 标签筛选、关键词搜索、分页、长按多选批量改分类 / 删除、复制一笔；月度概览（含环比 / 储蓄率 / 月底预测）、分类排行、维度统计、近 6 月趋势、年度报告 |
| 预算 | 整月总额 + 按支出分类的单类额度，超支高亮 |
| 自动化 | 账单导入（支付宝 / 微信 / 通用 CSV / Excel / JSON 快照，指纹 + 内容双去重，可回灌导出文件）、周期账单（按月幂等补记）、模板（一键复用一笔） |
| 资产与负债 | 账户增删改、按流水重算、净资产 / 总资产 / 总负债；债务借入借出与分期结清；储蓄目标与存入 |
| 其他 | 每日自动备份（保留 7 份）、回收站 30 天自动清理、回收站、标签库、快捷备注置顶 / 重命名、外币汇率（`fx_rates`）、导出 CSV / JSON、账号安全（改密 / 刷新令牌 / 全端登出）、注销账号 |
| 通知 | 预算超支、债务逾期、目标达成、成员加入、AA 结清、信用卡还款提醒自动生成消息；点击深链到目标页、底栏未读红点、只看未读、全部已读、单条删除 |
| 体验 | 5 语言（简体 / 繁体 / English / 日本語 / 한국어）、浅色 / 深色 / 跟随系统、磨砂玻璃底栏、下拉刷新 / 触底续页、断网横幅、断网时首页 / 账单 / 报表回填离线缓存（账单页列表 + 页面级快照，分区到账本或用户名）、空态组件、记住登录、提交幂等 |

## 结构

```
dango-ledger/
├── dango-backend/       FastAPI + SQLite（21 组接口 / 23 张表 / 275 用例 / 89% 覆盖）
├── dango-frontend/      uni-app x 蒸汽模式（24 页面 / 31 个 .uvue / 5 语言）
├── design/icon/         三彩团子图标（SVG + 多尺寸 PNG）
├── deploy/              部署样例（Docker Compose / systemd / Caddy / nginx）
├── docs/                i18n 方案、体验优化记录、QA 报告、底栏规范、设计代币
├── scripts/             check / test-frontend / patch-dist / publish / serve-dist / lan-preview
├── tests/e2e/           H5 冒烟与多视口布局体检（CDP 驱动）
└── .github/workflows/   CI（后端 Ruff + pytest，前端静态检查 + 单测）
```

## 技术栈

- **后端**：Python 3.10+ / FastAPI / Uvicorn / 标准库 `sqlite3`（不用 ORM）/ PyJWT（HS256）/ Pydantic v2 / pytest
- **前端**：uni-app x 蒸汽模式（`"uni-app-x": { "vapor": true }`）、Vue3 组合式 API、`<script setup lang="uts">`、Pinia 2、vue-i18n 11
- **数据**：全部走 `/api/*`；前端无本地数据库、无业务数据缓存；token 只在内存
- **多语言**：zh-Hans（源语言）/ zh-Hant / en（兜底）/ ja / ko，各 **993 key**；H5 端非源语言按需拉 chunk，小程序 / App 静态打包
- **AI 记账**：拍照或一句话生成草稿（OpenAI 兼容接口），只回填表单、确认后才入账；模型地址 / 模型名 / 密钥 / 每日次数按用户配置，密钥掩码返回、图片不落盘

## 开发工具

- **前端**：HBuilderX（本机 `C:\Software\Code\HBuilderX\HBuilderX.exe`）。打开 `dango-frontend/`，运行到 H5 / 微信小程序 / Android；发行与 CLI 编译都靠它。另有 HBuilder V Alpha（`C:\Software\Code\HBuilderV-Alpha\HBuilderV-Alpha.exe`，基于 VS Code，只支持蒸汽模式、无 CLI），可用于日常编辑。
- **后端**：VS Code。打开 `dango-backend/`，选 `.venv` 解释器，配合 Python / Ruff 扩展跑 pytest 与 Ruff。

## 界面

参考「小青账」的轻量卡片式布局，配色来自团子图标（抹茶绿 / 樱花粉 / 乳白）。

| 页面 | 内容 |
| --- | --- |
| 首页 `index` | 本月支出大卡片、收入 / 结余 / 预算剩余、快捷入口、最近账单 |
| 账单 `list` | 月份切换、每日柱状图、搜索、类型 / 分类筛选、按日分组、下拉刷新 |
| 报表 `stats` | 支出 / 收入切换、分类排行、近 6 月趋势、预算入口 |
| 记一笔 `edit` | 三段类型切换、分类九宫格、固定数字键盘、标签、小票、再记 / 保存、返回拦截 |
| 日历 `calendar` | 月历热力（后端按日聚合）、选中日明细 |
| 资产 `accounts` | 净资产 / 总资产 / 总负债、账户增删改、重算 |
| 分类 `categories` | 支出 / 收入分类网格、自定义图标与颜色、系统分类只读 |
| 预算 `budget` | 整月总额 + 分类额度 |
| 导入 `import` | 粘贴 CSV → 预览 → 去重提交 |
| 周期 `recurring` | 规则增删、补齐到今天 |
| 年度报告 `annual` | 12 月收支双柱、分类排行、月均与亮点 |
| 回收站 `trash` | 恢复 / 彻底删除，转账按配对恢复 |
| 标签 `tags` | 标签库、重命名、删除 |
| 模板 `templates` | 常用一笔存模板、一键套用 |
| 债务 `debts` | 借入 / 借出、分期结清、超额校验 |
| 目标 `goals` | 储蓄目标、存入进度 |
| 外币 `fx` | 汇率表维护、记账时按汇率折算 |
| 账本 `ledgers` | 账本列表、成员、切换 |
| AA 分账 `splits` | 单笔拆分（`?tx=`）/ 总览两种模式、结清 |
| 账号安全 `security` | 改密码、刷新令牌、登出所有设备 |
| AI 记账 `ai` | 模型配置（预设 / 地址 / 模型 / 密钥 / 每日次数 / 连通测试）、当日用量、隐私说明 |
| 消息 `notifications` | 未读角标、只看未读、全部已读、逐条已读切换与删除、加载更多 |
| 我的 `mine` | 登录注册、概览、主题与语言切换、进阶入口、消息入口、导出、注销 |

底部导航是自定义组件 `components/DangoTabBar.uvue`：首页、账单、中间凸起「＋」、报表、我的。

![首页](docs/ui/home.png)

更多截图见 [docs/ui](docs/ui/README.md)。

## 快速开始

### 后端

```powershell
cd dango-backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python run.py
# http://127.0.0.1:8000/docs
python -m pytest tests -q
```

### 前端

用 HBuilderX 打开 `dango-frontend/`（uni-app x 蒸汽模式），运行到 H5 / 微信小程序 / Android。首次先装依赖：

```bash
cd dango-frontend
npm install
```

发行（生成 `unpackage/dist/build/`）需要登录 DCloud 账号：

```powershell
cd dango-ledger
.\scripts\publish.cmd                 # 三端一起发
.\scripts\publish.cmd -Platforms web  # 只发一端
node scripts\patch-dist.mjs --stamp    # 建立产物指纹基线
```

> 发行会把 `manifest.json` 的 `mp-weixin.appid` 改写成 `null`，`patch-dist.mjs` 会还原成 `""`。

最近一次实测（2026-12-02）：web **1017.8 KB** / mp-weixin **733.8 KB** / app-android（wgt 资源）**870.8 KB**。

把 H5 产物当静态站点跑起来（e2e 可直接对着它巡检）：

```powershell
node scripts\serve-dist.mjs            # http://127.0.0.1:4180，后端仍需在 8000
node tests\e2e\h5-smoke.mjs --base http://127.0.0.1:4180 --port 9410
node tests\e2e\h5-layout.mjs --base http://127.0.0.1:4180 --port 9411 --theme-shots --shots=<目录>
```

> 微信小程序发行包能出，但仓库里 `mp-weixin.appid` 是空串，微信开发者工具会提示「不存在此 AppID」，填自己的 AppID 才能预览与上传。

接口地址在 `dango-frontend/config.uts`：

| 端 | API_BASE |
| --- | --- |
| H5 | 同源优先；非 80/443 端口时用 `http://当前主机名:8000` |
| 小程序 / 真机 | `LAN_HOST`（电脑局域网 IP）: `API_PORT`，默认 8000 |

调试时想临时切后端，在 URL 后加 `?api=http://10.0.0.5:8000`。

## 配置与运维

环境变量（`dango-backend/.env` 或真实环境变量，前缀统一 `DANGO_`）：

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `DANGO_DATABASE` | `./data/dango.db` | SQLite 路径（唯一数据源） |
| `DANGO_HOST` / `DANGO_PORT` | `0.0.0.0` / `8000` | 监听地址；真机调试必须是 `0.0.0.0` |
| `DANGO_JWT_SECRET` | 开发默认值 | 生产必须换成 ≥32 位随机串，`prod` 下默认值直接启动失败 |
| `DANGO_TOKEN_EXPIRE_MINUTES` | 10080（7 天） | access token 有效期 |
| `DANGO_REFRESH_GRACE_MINUTES` | 1440（24 小时） | `/api/auth/refresh` 的过期宽限期；`0` 表示过期必须重登 |
| `DANGO_ENV` | `dev` | `prod` 时调试 token 与 `/docs` 默认关闭 |
| `DANGO_DEV_TOKEN` | 跟随 `DANGO_ENV` | `1` 强制开启调试 token |
| `DANGO_AUTH_RATE_LIMIT` | 20 | 登录 / 注册 / 调试 token 每 IP 每分钟上限，超限 429 + `Retry-After` |
| `DANGO_REQUEST_LOG` | `1` | 访问日志（每行带 `X-Request-Id`，与响应头对齐） |
| `DANGO_LOG_LEVEL` | `INFO` | `DEBUG` / `INFO` / `WARNING` |
| `DANGO_CORS_ORIGINS` | `*` | 逗号分隔；方法 / 头已收紧到白名单 |
| `DANGO_TRUST_PROXY` | `0` | 前面确有可信反代时才开，否则 XFF 可伪造绕过限速 |
| `DANGO_DOCS` | 跟随 `DANGO_ENV` | `0` 关闭 `/docs`、`/openapi.json` |
| `DANGO_RECURRING_SCHEDULER` | `1` | 后台按小时自动补齐周期账单 |
| `DANGO_RECURRING_INTERVAL` | `21600` | 补齐间隔（秒），最小 60 |
| `DANGO_AI` | `0` | 服务端统一提供 AI 模型（用户没配自己的密钥时用它） |
| `DANGO_AI_BASE_URL` / `DANGO_AI_MODEL` | 空 | OpenAI 兼容接口地址与服务端默认模型 |
| `DANGO_AI_API_KEY` | 空 | 服务端密钥，只在服务端配置；下发给前端的永远是掩码 |
| `DANGO_AI_TIMEOUT` | `20` | 单次模型调用超时（秒），最小 5 |
| `DANGO_AI_DAILY_QUOTA` | `30` | 每用户每日识别次数，`0` 表示不限 |
| `DANGO_AI_MAX_IMAGE` | 4MB | 送模型的小票图片上限 |

备份与清理：

```powershell
cd dango-backend
.venv\Scripts\python.exe scripts\backup_db.py --keep 7          # 热备份 + integrity_check
.venv\Scripts\python.exe scripts\purge_deleted.py --keep-days 30 --apply
```

AI 记账默认关闭：不配 `DANGO_AI_API_KEY` 也不会报错，用户可以在「我的 → AI 记账」里填自己的接口地址 / 模型 / 密钥，配额与用量记在 `ai_usage`。AI 只生成草稿（`POST /api/ai/text`、`POST /api/ai/receipt`），写库仍走普通记账接口，草稿落库前用户必须在编辑页核对；图片只在内存里转发给模型，不写磁盘、不进 `receipts` 表。

小票在 `dango-backend/data/receipts/<user_id>/`（单张 ≤ 4MB，仅 JPEG / PNG / WebP，只有本人可读），与数据库一起备份。库结构由 `app/db.py` 的 `MIGRATIONS`（当前 25 条）管理，启动自动迁移，版本记在 `schema_migrations`。

排障：客户端报错时先搜响应头带回的 `X-Request-Id`，一行日志即可定位方法、路径、状态与耗时。

## 检查与 CI

```powershell
cd dango-ledger
.\scripts\check.cmd             # 后端 ruff format/check + pytest --cov（275 passed，门槛 87%）
.\scripts\check.cmd -Frontend   # 上面 + 前端静态检查 + 单测 + 产物指纹
node scripts\check-frontend.mjs  # 只跑前端静态检查
node scripts\test-frontend.mjs   # 只跑前端单测（81 checks）
```

前端静态检查当前覆盖：manifest 蒸汽模式、24 页齐全、5 语言 993 key 占位符对齐与反向未引用检查、31 个 `.uvue` 语法、模板无中文硬编码、14 条关键 CSS 契约、toast 统一入口、引用一致性（868 处 `t()` key、102 个错误码文案、21 组接口、24 页注册）、包体预算（mp 733.8KB / 2048KB、web 1017.8KB、app 870.8KB、语言包 216.8KB）、`.ps1` 编码（含中文必须带 UTF-8 BOM）、8 条交互契约（含新页面必须进 e2e 清单、列表行统一 TransactionRow）。

CI（`.github/workflows/ci.yml`，Node 24 + Python 3.12）在 push / PR 到 `main` 时跑同样两步，并支持 `workflow_dispatch`。

## 部署

Docker Compose（api + nginx）、systemd、Caddy 自动 HTTPS、nginx + TLS 四套样例都在 [deploy/](deploy/README.md)，含生产变量清单、备份 / 清理命令、微信小程序上线（https + 备案域名）注意事项与排障表。

## 文档

- [CHANGELOG.md](CHANGELOG.md) 版本与变更
- [SECURITY.md](SECURITY.md) 漏洞报告流程与既有防护
- [LICENSE](LICENSE) MIT
- [docs/openapi.json](docs/openapi.json) 接口契约快照（`scripts/dump_openapi.py` 导出，pytest 守卫生效）
- [CONTRIBUTING.md](CONTRIBUTING.md) 代码规范、接口约定、i18n 规范
- [docs/i18n-plan.md](docs/i18n-plan.md) 多语言方案、分步实施与现状
- [docs/optimization-log.md](docs/optimization-log.md) 体验优化 ①→⑤ 落地记录
- [docs/qa-report.md](docs/qa-report.md) 全页面功能体检
- [docs/qa-p0-p1.md](docs/qa-p0-p1.md) P0 / P1 整改与底栏几何回归
- [docs/dock-spec.md](docs/dock-spec.md) 底栏尺寸 / 材质 / 适配规范
- [docs/ui/design-tokens.md](docs/ui/design-tokens.md) 色板、字号、圆角、阴影、暗色变量
- [tests/e2e/README.md](tests/e2e/README.md) H5 端到端冒烟与布局体检（24 页）
- [deploy/README.md](deploy/README.md) 部署与运维手册
- [design/icon/README.md](design/icon/README.md) 应用图标设计与导出

## 开发规范

- 代码风格、提交信息、接口约定见 [CONTRIBUTING.md](CONTRIBUTING.md)。
- 后端统一 Ruff（`dango-backend/pyproject.toml`）；提交前跑 `check.cmd`。
- 前端为 uni-app x 蒸汽模式：样式只用简单 class（BEM）、数据只走 Pinia → API、不落本地存储、更新用 PUT（微信 `wx.request` 不支持 PATCH）、所有新文案必须 5 语言同步。

## 命名

中文：团子账本；英文：Dango Ledger；代码前缀 `dango`；环境变量 `DANGO_*`；数据库 `dango.db`。
