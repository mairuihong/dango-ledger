# 🍡 Dango Ledger · 团子账本

在线账本：所有平台的数据都走 HTTP 接口，服务端 SQLite 是唯一数据源；前端不落盘、不做离线同步。

当前规模：**7 个页面**、**24 个接口**、**7 张表**、**5 种语言 409 key**、后端 **152 个 pytest 用例（覆盖率 86.6%）**、前端 **59 项静态检查 + 81 项单测**。

> v2 简化（2026-12）把 24 页压到 7 页、108 个端点压到 24 个、22 张表压到 7 张、995 个文案 key 压到 409 个。裁剪思路与执行记录见 [docs/simplification-plan.md](docs/simplification-plan.md)。

## 现在能做什么

| 模块 | 内容 |
| --- | --- |
| 记账 | 支出 / 收入 / 转账；四则运算键盘（`÷ × − + = %`，金额以分为单位整数计算）；二级分类（九宫格 + 横滑细分）；账户可选（不绑账户只影响资产统计）；日期 chip + 自绘日历；备注 100 字 |
| 明细 | 月份切换、关键词搜索、类型 / 分类 / 账户筛选、按日分组与小计、触底续页、下拉刷新、点行进编辑、长按删除；回收站视图可恢复 |
| 统计 | 本月概览（支出 / 收入 / 结余 + 预算进度）、环比与储蓄率、月底预计、分类占比、近 6 月趋势 |
| 预算 | 整月总预算 + 按支出分类的单类额度，超支高亮，可结转上月余额 |
| 资产 | 账户增删改、按流水重算余额、净资产 / 总资产 / 总负债（含信用卡额度） |
| 分类 | 一二级分类的增删改、emoji 图标、系统分类只读且按语言显示 |
| 我的 | 登录 / 注册、本月概览、改密、语言与主题切换、导出 CSV / JSON / XLSX、注销账号 |
| 体验 | 5 语言（简体 / 繁体 / English / 日本語 / 한국어）、浅色 / 深色 / 跟随系统、磨砂玻璃底栏、下拉刷新、断网横幅、统一空态、提交幂等（`client_request_id`）、乐观并发（`expected_updated_at`） |

## 结构

```
dango-ledger/
├── dango-backend/       FastAPI + SQLite（24 个接口 / 7 张表 / 152 用例 / 86.6% 覆盖）
├── dango-frontend/      uni-app x 蒸汽模式（7 页面 / 5 语言）
├── design/icon/         三彩团子图标（SVG + 多尺寸 PNG）
├── deploy/              部署样例（Docker Compose / systemd / Caddy / nginx）
├── docs/                i18n 方案、简化方案、体验优化记录、QA 报告、底栏规范、设计代币
├── scripts/             check / test-frontend / patch-dist / publish / serve-dist / lan-preview
├── tests/e2e/           H5 冒烟与多视口布局体检（CDP 驱动）
└── .github/workflows/   CI（后端 Ruff + pytest，前端静态检查 + 单测）
```

后端 `app/` 只挂载 7 个 router：`auth` / `accounts` / `categories` / `transactions` / `budgets` / `stats` / `export`。下线模块的代码没有删，统一搬到 `app/_legacy/` 与 `app/routers/_legacy/`（不 import、不参与测试与覆盖率），观察两周后再物理删除。

## 技术栈

- **后端**：Python 3.10+ / FastAPI / Uvicorn / 标准库 `sqlite3`（不用 ORM）/ PyJWT（HS256）/ Pydantic v2 / pytest
- **前端**：uni-app x 蒸汽模式（`"uni-app-x": { "vapor": true }`）、Vue3 组合式 API、`<script setup lang="uts">`、Pinia 2、vue-i18n 11
- **数据**：全部走 `/api/*`；前端无本地数据库、无业务数据缓存；token 只在内存
- **多语言**：zh-Hans（源语言）/ zh-Hant / en（兜底）/ ja / ko，各 **409 key**；H5 端非源语言按需拉 chunk，小程序 / App 静态打包；系统分类走 `categories.i18n_key`，后端只返回稳定 key，翻译在前端

## 开发工具

- **前端**：HBuilderX（本机 `C:\Software\Code\HBuilderX\HBuilderX.exe`）。打开 `dango-frontend/`，运行到 H5 / 微信小程序 / Android；发行与 CLI 编译都靠它。另有 HBuilder V Alpha（基于 VS Code，只支持蒸汽模式、无 CLI），可用于日常编辑。
- **后端**：VS Code。打开 `dango-backend/`，选 `.venv` 解释器，配合 Python / Ruff 扩展跑 pytest 与 Ruff。

## 界面

参考「小青账」的轻量卡片式布局，配色来自团子图标（抹茶绿 / 樱花粉 / 乳白）。

| 页面 | 内容 |
| --- | --- |
| 账单 `list` | 首屏。月份切换、搜索、类型 / 分类 / 账户筛选、按日分组、下拉刷新、回收站视图 |
| 统计 `stats` | 本月概览卡（含预算进度）、环比与储蓄率、分类占比、近 6 月趋势 |
| 记一笔 `edit` | 收 / 支 / 转账三段切换、分类九宫格 + 二级横滑、固定数字键盘、日期日历、账户、备注、再记 / 保存、返回拦截 |
| 资产 `accounts` | 净资产 / 总资产 / 总负债、账户增删改、重算 |
| 分类 `categories` | 支出 / 收入分类网格、自定义图标与颜色、系统分类只读 |
| 预算 `budget` | 整月总额 + 分类额度、超支高亮、结转开关 |
| 我的 `mine` | 登录注册、本月概览、语言 / 主题 / 导出 / 关于、改密、退出、注销 |

底部导航是自定义组件 `components/DangoTabBar.uvue`：账单、中间凸起「＋」（直接进记账页）、统计、我的。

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

最近一次实测（v2 重发后）：web **721.8 KB** / mp-weixin **448.9 KB** / app-android（wgt 资源）**437.3 KB**。v2 之前分别是 1046.8 / 747.7 / 892.9 KB。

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

真机联调（微信小程序 / 手机 H5）：

1. 手机与电脑连同一个 Wi-Fi；`dango-frontend/config.uts` 的 `LAN_HOST` 填电脑 WLAN 的 IPv4（当前为 `192.168.0.6`），后端监听 `DANGO_HOST=0.0.0.0`。
2. 管理员权限放行入站端口：右键 `scripts\open-api-lan.cmd` 选择「以管理员身份运行」。脚本只放行本网段访问 TCP 8000，并停用冲突的 Python TCP 入站阻止规则；非管理员运行只会提示，不会改防火墙。
3. 先用手机浏览器打开脚本输出的 `http://<局域网IP>:8000/api/health`，返回 JSON 才说明网络和防火墙已通。
4. 微信开发者工具走「预览 / 真机调试」，并在真机小程序菜单中打开调试（不校验合法域名）。体验版和正式版仍需使用已备案的 HTTPS 域名并在微信公众平台配置 request 合法域名；`http://局域网IP:8000` 只用于开发调试。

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
| `DANGO_BACKUP` / `DANGO_BACKUP_DIR` / `DANGO_BACKUP_KEEP` | `1` / `data/backups` / 7 | 每日热备份与保留份数 |
| `DANGO_TRASH_RETENTION_DAYS` | 30 | 回收站软删数据保留天数，过期物理删除 |
| `DANGO_MAINTENANCE_INTERVAL` | 3600 | 后台维护（备份 + 清理）间隔（秒），最小 300 |
| `DANGO_RELOAD` | `0` | 开发时开热重载 |

备份与清理：

```powershell
cd dango-backend
.venv\Scripts\python.exe scripts\backup_db.py --keep 7          # 热备份 + integrity_check
.venv\Scripts\python.exe scripts\purge_deleted.py --keep-days 30 --apply
```

> 服务启动后也会按 `DANGO_MAINTENANCE_INTERVAL` 自动做这两件事，手动命令用于不想起服务或要立刻执行的场景。

库结构由 `app/db.py` 的 `MIGRATIONS`（当前 9 条）管理，启动自动迁移，版本记在 `schema_migrations`。v2 上线后用 `scripts/prune_legacy_tables.py` 清理历史表与列（默认只演练，`--apply` 才动库，动库前自动备份到 `data/backups/`）。

排障：客户端报错时先搜响应头带回的 `X-Request-Id`，一行日志即可定位方法、路径、状态与耗时。

## 检查与 CI

```powershell
cd dango-ledger
.\scripts\check.cmd             # 后端 ruff format/check + pytest --cov（152 passed，门槛 85%）
.\scripts\check.cmd -Frontend   # 上面 + 前端静态检查 + 单测 + 产物指纹
node scripts\check-frontend.mjs  # 只跑前端静态检查（59 项）
node scripts\test-frontend.mjs   # 只跑前端单测（81 checks）
```

前端静态检查当前覆盖：manifest 蒸汽模式、7 页齐全、5 语言 409 key 占位符对齐与反向未引用检查、13 个 `.uvue` 语法、模板无中文硬编码、底栏 / 键盘 / 热区 / 渐隐等关键 CSS 契约、toast 统一入口、引用一致性（311 处 `t()` key、36 个错误码文案、6 组接口、7 页注册）、包体预算（mp ≤ 2048KB、web / app ≤ 6144KB、单语言包 ≤ 50KB）、`.ps1` 编码（含中文必须带 UTF-8 BOM）、交互契约（字号白名单、tab 页下拉刷新、编辑页返回拦截、空态组件、每页都进 e2e 清单）。

CI（`.github/workflows/ci.yml`，Node 24 + Python 3.12）在 push / PR 到 `main` 时跑同样两步，并支持 `workflow_dispatch`。

## 部署

Docker Compose（api + nginx）、systemd、Caddy 自动 HTTPS、nginx + TLS 四套样例都在 [deploy/](deploy/README.md)，含生产变量清单、备份 / 清理命令、微信小程序上线（https + 备案域名）注意事项与排障表。

## 文档

- [CHANGELOG.md](CHANGELOG.md) 版本与变更
- [SECURITY.md](SECURITY.md) 漏洞报告流程与既有防护
- [LICENSE](LICENSE) MIT
- [docs/openapi.json](docs/openapi.json) 接口契约快照（`scripts/dump_openapi.py` 导出，pytest 守卫生效）
- [docs/simplification-plan.md](docs/simplification-plan.md) v2 简化方案与执行记录
- [CONTRIBUTING.md](CONTRIBUTING.md) 代码规范、接口约定、i18n 规范、防膨胀三条守则
- [docs/i18n-plan.md](docs/i18n-plan.md) 多语言方案、分步实施与现状
- [docs/optimization-log.md](docs/optimization-log.md) 体验优化 ①→⑤ 落地记录
- [docs/qa-report.md](docs/qa-report.md) 全页面功能体检
- [docs/qa-p0-p1.md](docs/qa-p0-p1.md) P0 / P1 整改与底栏几何回归
- [docs/dock-spec.md](docs/dock-spec.md) 底栏尺寸 / 材质 / 适配规范
- [docs/ui/design-tokens.md](docs/ui/design-tokens.md) 色板、字号、圆角、阴影、暗色变量
- [tests/e2e/README.md](tests/e2e/README.md) H5 端到端冒烟与布局体检（7 页）
- [deploy/README.md](deploy/README.md) 部署与运维手册
- [design/icon/README.md](design/icon/README.md) 应用图标设计与导出

## 开发规范

- 代码风格、提交信息、接口约定见 [CONTRIBUTING.md](CONTRIBUTING.md)。
- 后端统一 Ruff（`dango-backend/pyproject.toml`）；提交前跑 `check.cmd`。
- 前端为 uni-app x 蒸汽模式：样式只用简单 class（BEM）、数据只走 Pinia → API、不落本地存储、更新用 PUT（微信 `wx.request` 不支持 PATCH）、所有新文案必须 5 语言同步。
- **防膨胀三条守则**：不新增表、不新增页面、不新增依赖。加功能前先问一句「删掉它会怎样」——答不出代价，就别加。

## 命名

中文：团子账本；英文：Dango Ledger；代码前缀 `dango`；环境变量 `DANGO_*`；数据库 `dango.db`。
