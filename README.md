# 🍡 Dango Ledger · 团子账本

在线账本：所有平台的数据都走 HTTP 接口，服务端 SQLite 是唯一数据源；前端不落盘、不做离线同步。

## 结构

```
dango-ledger/
├── dango-backend/       Python + FastAPI + SQLite（CRUD / 统计 / 预算）
├── dango-frontend/      uni-app x 蒸汽模式（HBuilderX 项目根目录）
├── design/icon/         三彩团子图标（SVG + 多尺寸 PNG）
├── deploy/              部署样例（Docker Compose / systemd / Caddy）
├── scripts/check.ps1    后端格式/lint/测试 + 可选前端静态检查
├── CONTRIBUTING.md      代码规范 / 提交规范
└── README.md
```

## 技术栈

- 后端：Python 3.10+ / FastAPI / Uvicorn / 标准库 sqlite3 / PyJWT / pytest
- 前端：uni-app x 蒸汽模式、Vue3 组合式 API、Pinia、内置组件（暂未引入 uni-ui x）
- 数据：全部走 `/api/*` 接口；前端无本地数据库、无业务数据缓存

## 开发工具

- 前端：**HBuilderX**（本机路径 `C:\Software\Code\HBuilderX\HBuilderX.exe`）。用它打开 `dango-frontend/`，运行到 H5 / 微信小程序 / Android；HBuilderX 自带 CLI（`cli.exe`）与 UTS 插件调试，编译可脚本化。
- 后端：**VS Code**。用它打开 `dango-backend/`，选择 `.venv` 解释器，配合 Python / Ruff 扩展运行 `pytest` 和 Ruff。

## 界面

参考「小青账」的轻量卡片式布局，结合团子图标的抹茶绿 / 樱花粉 / 乳白：

- 首页：本月支出大卡片、预算剩余、快捷入口、最近账单
- 账单：月切换、每日柱状图、搜索、类型筛选、按日分组
- 记一笔：分类图标网格、固定数字键盘、常用备注、再记 / 保存；账户可选（不绑定账户时记入统计但不影响余额），转账必须选转出与转入账户
- 报表：支出/收入分类占比与排行、近 6 个月趋势、预算设置
- 日历：月历热力、每日收支
- 资产：净资产 / 总资产 / 总负债、账户增删改
- 分类：图标网格、自定义颜色、长按删除
- 我的：登录注册、本月概览、功能入口；进阶入口（账单导入 / 周期账单 / 年度报告 / 回收站）、导出（CSV / JSON）、注销账号
- 预算：整月总额 + 按支出分类的单类额度，超支高亮
- 账单导入：粘贴支付宝 / 微信 / 通用 CSV，预览后按指纹去重提交（最多 2000 行）
- 周期账单：每月几号自动记录，点「补齐到今天」按月幂等补记
- 年度报告：12 个月收支双柱、分类排行、月均支出与亮点
- 回收站：删除的流水可恢复（转账按配对一起恢复）
- 账号安全：改密码、刷新令牌、登出所有设备（旧令牌立刻作废）
- 小票：记账页可拍照存档一张小票，账单详情可查看或删除
- 断网提示：无网络时页面顶部红色横幅，恢复后自动消失；写操作带 `client_request_id`，网络抖动重放不会重复记账
- 底部导航：自定义底栏，中间凸起「＋」直接进入记一笔

![首页](docs/ui/home.png)

更多截图见 [docs/ui](docs/ui/README.md)。

## 快速开始

### 后端

```bash
cd dango-backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python run.py
# http://127.0.0.1:8000/docs
python -m pytest tests -v
```

### 前端

用 [HBuilderX](https://www.dcloud.io/hbuilderx.html) 打开 `dango-frontend/`（uni-app x 蒸汽模式），运行到 H5 / 微信小程序 / Android。

> HBuilderX 提供 CLI：先启动 HBuilderX，再 `cli.exe launch web --project <项目目录> --compile true`；也可在「运行 / 发行」菜单中手动编译。微信小程序需另外安装微信开发者工具。
>
> 正式发行（生成 `unpackage/dist/build/` 产物）需要登录 DCloud 账号：`cd dango-ledger` 后跑 `.` + `scripts\publish.cmd`，三端一起发；只发一端用 `-Platforms web`。发行后 `node scripts\patch-dist.mjs --stamp` 建立漂移基线。

```bash
cd dango-frontend
npm install
```

接口地址在 `dango-frontend/config.uts` 中配置：

| 端 | API_BASE |
|---|---|
| H5 | `http://127.0.0.1:8000` |
| 小程序 / 真机 | `http://<电脑局域网IP>:8000` |

## 配置与运维

环境变量（后端 `dango-backend/.env` 或真实环境变量，前缀统一 `DANGO_`）：

| 变量 | 默认 | 说明 |
|---|---|---|
| `DANGO_DATABASE` | `./data/dango.db` | SQLite 路径（唯一数据源） |
| `DANGO_HOST` / `DANGO_PORT` | `0.0.0.0` / `8000` | 监听地址；局域网预览见「本地预览」 |
| `DANGO_JWT_SECRET` | 开发默认值 | 生产必须自行设置，否则启动会告警 |
| `DANGO_TOKEN_EXPIRE_MINUTES` | 10080（7 天） | JWT 有效期 |
| `DANGO_ENV` | `dev` | 设为 `prod` 时调试 token 默认关闭 |
| `DANGO_DEV_TOKEN` | 跟随 `DANGO_ENV` | `1` 强制开启调试 token（生产会告警） |
| `DANGO_AUTH_RATE_LIMIT` | 20 | 登录/注册/调试 token 每 IP 每分钟上限，超限 429 + `Retry-After` |
| `DANGO_REQUEST_LOG` | `1` | 访问日志（每行带 `X-Request-Id`，与响应头对齐） |
| `DANGO_LOG_LEVEL` | `INFO` | `DEBUG` / `INFO` / `WARNING` |
| `DANGO_CORS_ORIGINS` | `*` | 逗号分隔；方法/头已收紧到明确白名单 |
| `DANGO_TRUST_PROXY` | `0` | 前面确有可信反代时才开，否则 XFF 可被伪造绕过限速 |
| `DANGO_DOCS` | 跟随 `DANGO_ENV` | `0` 关闭 `/docs`、`/openapi.json`（生产默认关闭） |
| `DANGO_RECURRING_SCHEDULER` | `1` | 后台按小时自动补齐周期账单，`0` 关闭 |
| `DANGO_RECURRING_INTERVAL` | `21600` | 补齐间隔（秒），最小 60 |

备份（服务不用停，备份后自动 `PRAGMA integrity_check`）：

```powershell
cd dango-backend
.venv\Scripts\python.exe scripts\backup_db.py --keep 7   # → data/backups/dango-<UTC时间戳>.db
```

小票图片存放在 `dango-backend/data/receipts/<user_id>/`（单张 ≤ 4MB，只接受 JPEG / PNG / WebP，只有本人可读），和数据库一起备份即可。

清理过期墓碑数据（默认只统计，加 `--apply` 才真删）：

```powershell
cd dango-backend
.venv\Scripts\python.exe scripts\purge_deleted.py --keep-days 30           # 预览
.venv\Scripts\python.exe scripts\purge_deleted.py --keep-days 30 --apply   # 真删
```

库结构由 `app/db.py` 里的 `MIGRATIONS` 管理，启动自动迁移，版本记在 `schema_migrations` 表。

排障：客户端报错时先在日志里搜响应头带回的 `X-Request-Id`，一行日志即可定位方法、路径、状态与耗时。

## 部署

Docker Compose（api + nginx）、systemd 常驻服务、Caddy 自动 HTTPS 三套样例都在 [deploy/](deploy/README.md)，
含生产环境变量清单、备份/清理命令、微信小程序上线（https + 备案域名）注意事项与排障表。

## 文档

- [CHANGELOG.md](CHANGELOG.md)
- [docs/dock-spec.md](docs/dock-spec.md) 底栏尺寸/材质/适配规范
- [docs/i18n-plan.md](docs/i18n-plan.md) 多语言方案与分步实施
- [docs/qa-p0-p1.md](docs/qa-p0-p1.md) P0/P1 整改与几何回归数据
- [deploy/README.md](deploy/README.md) 部署与运维手册

## 开发规范

- 代码风格、提交信息、接口约定见 [CONTRIBUTING.md](CONTRIBUTING.md)。
- 后端统一 Ruff（`pyproject.toml`）；提交前跑：

```powershell
.\scripts\check.cmd             # ruff format/check + pytest
.\scripts\check.cmd -Frontend   # 前端静态检查 + 单测 + 产物指纹（不触发编译）
```

- 前端为 uni-app x 蒸汽模式：样式只用简单 class（BEM），数据只走 Pinia → API，不落本地存储，更新接口用 PUT。

## 命名

中文：团子账本；英文：Dango Ledger；代码前缀 `dango`；环境变量 `DANGO_*`；数据库 `dango.db`。
