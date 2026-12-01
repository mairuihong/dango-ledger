# 贡献规范

本文件是 Dango Ledger / 团子账本 的代码规范。提交前请先读一遍。

## 一、分支与提交

- 主分支 `main` 保持可运行；开发用 `feat/xxx`、`fix/xxx`、`docs/xxx`、`chore/xxx`。
- 提交信息用 **Conventional Commits**：

```
feat(backend): 新增多账本成员接口
fix(frontend): 修复分账页底部被底栏遮挡
docs: 更新部署手册环境变量
refactor(backend): 抽取余额变更函数
test: 补充转账编辑用例
chore: 升级 ruff
```

- 一个提交只做一件事；不要混入无关格式化。
- 不提交 `.venv/`、`node_modules/`、`unpackage/`、`data/`、`*.db`。

## 二、Python / 后端

- Python 3.10+；类型注解必须写；数据库用标准库 `sqlite3`，不引入 ORM。
- 格式与静态检查统一用 **Ruff**（配置在 `dango-backend/pyproject.toml`）：

```powershell
cd dango-backend
.venv\Scripts\python.exe -m ruff format .
.venv\Scripts\python.exe -m ruff check --fix .
.venv\Scripts\python.exe -m pytest tests -q     # 212 passed
```

- 行宽 100；双引号；LF；4 空格缩进。
- FastAPI 的 `Depends(...)` 默认参数是官方写法，Ruff 的 `B008` 已按文件忽略。
- 业务规则：
  - 金额一律整数「分」，禁止浮点入库；
  - 主键 UUID；删除写 `deleted_at` 墓碑；
  - 所有业务查询必须带 `user_id` **和** `ledger_id`（`LEDGER_SCOPED_TABLES` 里的 12 张表），当前账本用 `deps.get_ledger_id(request, user, db)` 从 `X-Ledger-Id` 取，缺省回落 `user_id`；
  - 系统分类固定 `user_id='__system__'` 且 `ledger_id` 为空串，查询条件写成 `(ledger_id=? OR user_id='__system__')`；
  - 余额变更、转账配对、编辑回滚、删除冲销、分账写入必须在同一个 SQLite 事务内；
  - 统计只算 `income` / `expense`，转账不计收支。
- 错误统一 `AppError(code, status, message, params=None, headers=None)`（`app/errors.py`），响应体为
  `{"detail": "中文兜底", "code": "account.not_found", "params": {}}`；新增错误要同步在 5 份语言包里加 `error.<code>`。
- 新增接口必须补 pytest 用例；测试用 `tmp_path` 临时数据库，不碰开发库。
- 覆盖率门禁 `fail_under = 87`（`pyproject.toml` 的 `[tool.coverage.report]`），本地 `check.cmd` 与 CI 都按 `--cov=app` 跑，掉下来直接失败。
- **改了接口就重导契约快照**：`.venv\\Scripts\\python.exe scripts\\dump_openapi.py`；`tests/test_openapi_snapshot.py` 会比对 `docs/openapi.json`，忘了导就红。
- 通知不要在服务端写文案：只发 `kind` + `payload`（如 `budget.over` 带 `month/limit/spent`），前端按 `notify.kinds.<kind>` 本地化；同事件用 `dedupe_key` 防重复。
- 按账本隔离的表（`db.LEDGER_SCOPED_TABLES`）都要有 `(ledger_id, ...)` 复合索引。
- SQL 字符串里不要写 `#` 注释（`sqlite3` 会报 `unrecognized token: "#"`）。

## 三、前端 / uni-app x

- 项目是 **uni-app x 蒸汽模式**，页面 `.uvue`，脚本用 `<script setup lang="uts">`；只有 `i18n/index.ts`、`utils/chrome.ts`、`utils/theme.ts` 等纯逻辑模块用 `.ts`。
- 只支持组合式 API，禁止选项式、`mixin`。
- **样式只用简单 class**，层级用 BEM（`.entry__title`）；禁止 `.a .b`、`>`、属性选择器。SCSS 可用，但产物必须落到简单 class。
- 组件样式默认隔离；需要外部控制时用 `defineOptions({ styleIsolation: 'app' })` 并写明原因。
- 数据流固定：

```
页面 .uvue → Pinia store → services/api.uts → 后端
```

  - 页面不直接 `uni.request`；
  - **所有业务数据走接口，禁止 localStorage / Storage 缓存账本数据**；
  - token 只放内存（重启重新登录）；
  - 账本切换由 `stores/books.uts` 负责，`services/api.uts` 自动注入 `X-Ledger-Id`。
- HTTP：更新用 **PUT**，不要用 PATCH（微信 `wx.request` 不支持 PATCH）；后端对关键资源保留 PATCH 别名只是为了 curl 调试。
- 金额只做展示格式化（`utils/money.uts`）；余额、统计、转账配对、分账合计以服务端返回为准。
- 并发请求用 `utils/async.uts` 的 `settleAll()`，不要直接 `Promise.all`（reject 会让其余失败变成 unhandled rejection）。

### 交互契约（`scripts/check-frontend.mjs` 强制）

1. 每个页面根节点挂 `:class="themeClass"`（漏一页切主题就露旧配色）。
2. 字号只用 13 档白名单：20 / 22 / 24 / 26 / 28 / 30 / 32 / 36 / 40 / 44 / 56 / 60 / 76rpx。
3. 四个 tab 页（index / list / stats / mine）必须在 `pages.json` 开 `enablePullDownRefresh`。
4. 编辑页必须有 `onBackPress`，有改动时二次确认。
5. 空态统一用 `<empty-state>`（`components/EmptyState.uvue`），页面里不许手写 `class="empty"`。
6. 页面外观走 `utils/chrome.ts` 的 `useChrome(titleKey)`，禁止裸调 `uni.setNavigationBarTitle`。
7. `pages.json` 的每个页面都必须出现在 `tests/e2e/h5-smoke.mjs` 与 `tests/e2e/h5-layout.mjs` 清单里（差集直接 FAIL）。
8. 列表行统一用 `components/TransactionRow.uvue`（`tx` / `showAccount` / `showMore`，事件 `select|hold|more`），不要再各页抄一份流水行。

另有：触控热区 ≥88rpx；`uni.showToast` 统一走 `utils/toast.ts`（H5 分支自己收尾）；底栏改动同步 `docs/dock-spec.md` 并跑 `_tools/dock-verify.mjs`。

## 四、i18n 规范

- 源语言 `zh-Hans`，兜底 `en`，当前 5 种：`zh-Hans` / `zh-Hant` / `en` / `ja` / `ko`，各 **880 key**、31 个顶层段；检查脚本会反向扫描未引用的 key（动态前缀 `nav.` / `language.` / `tag.` / `category.` / `error.` / `date.` / `import.format.` 除外）。
- 页面只 import 窄接口：`t` / `tn` / `formatDate` 等来自 `@/i18n`；**新增文案必须 5 份语言包同时补齐**，否则 `check-frontend.mjs` 的占位符对齐检查会 FAIL。
- key 命名：`页面.语义`（`list.emptyTitle`）、`category.<i18n_key>`、`error.<code>`；不要在 key 里带点号以外的前缀嵌套错误（`error` 段必须真正嵌套，字面含点的键永远命不中）。
- 模板里禁止中文字面量（检查脚本会扫）；`computed` 内调用 `t()` 才会随语言变化，普通函数只在调用时取值。
- 系统分类渲染 `t('category.' + i18n_key)`，自定义分类显示用户 `name`；筛选走 `category_id`，不受语言影响。
- 月份 / 星期 / 今天昨天走 `utils/date.uts` + `date.*` 语言包，不依赖 `Intl`；复数走 `tn(key, n)`。
- 占位符之间的空格是语言相关的：从源语言复制到其他语言时逐个核对（韩语曾把 `{entries} {kind}` 写成 `{entries}{kind}`）。
- 单语言 JSON ≤ 48KB（90% 预警）；H5 端 zh-Hant / ja / ko 走动态 `import()`，小程序 / App 端静态导入（这两端没有可靠的运行时 chunk，拆包收益不抵风险）。
- 通知文案放 `notify.kinds.<kind>.{title,body}`，用 `payload` 里的字段做占位符；金额用 `formatCents` 格式化，不要把格式化好的字符串塞进 payload。

## 五、接口约定

- 路径统一 `/api/...`；JSON 字段 snake_case。
- 认证：`Authorization: Bearer <token>`；401 统一清 token 并回登录页；`/api/auth/refresh` 在 `DANGO_REFRESH_GRACE_MINUTES` 内可续期。
- 多账本：业务请求带 `X-Ledger-Id`；缺省用默认账本（id = user_id）。
- 列表返回 `{items, total, page, page_size}`；账户列表额外带 `total_balance`；分类列表直接返回数组。
- 错误体固定 `{detail, code, params}`；422 统一 `validation.invalid` + `params.field`；可预期的业务失败用 4xx，不要 200 包错误。
- 金额字段一律整数分；时间用 ISO8601，月份 `YYYY-MM`。
- 写请求建议带 `client_request_id`（8–64 位），后端按 `(user_id, client_request_id)` 幂等。

## 六、目录约定

```
dango-backend/
  app/             config / db / deps / errors / auth / seed / schemas / main + services
  app/routers/     20 组路由（auth / ledgers / accounts / categories / transactions / splits /
                   budgets / stats / imports / recurring / tags / quick_notes / export / privacy /
                   receipts / trash / templates / debts / goals / fx）
  tests/           17 个 test_*.py + conftest.py + helpers.py
  pyproject.toml   Ruff 配置

dango-frontend/
  pages/           21 个页面（.uvue，一页一目录）
  components/      DangoTabBar / EmptyState / LoginHint / NetBanner / ReceiptBlock
  stores/          auth / books / budget / ledger / stats
  services/api.uts uni.request 封装 + 全部接口
  i18n/            index.ts + messages/{zh-Hans,zh-Hant,en,ja,ko}.json
  utils/           money / date / calc / category / tag / net / toast / theme / chrome / async / export-browser
  config.uts       API_BASE / LAN_HOST / API_PORT
  main.uts         Vue + Pinia
  App.uvue         全局样式与设计变量
  manifest.json    应用信息 + 蒸汽模式
  pages.json       路由（无原生 tabBar，底栏是自定义组件）
```

## 七、提交前检查

```powershell
# 后端格式 + lint + 测试
.\scripts\check.cmd

# 前端静态检查 + 单测 + 产物指纹（不触发编译）
.\scripts\check.cmd -Frontend

# 只跑前端
node scripts\check-frontend.mjs
node scripts\test-frontend.mjs
```

前端编译 / 运行在 **HBuilderX** 中完成：打开 `dango-frontend/`，运行到 H5 / 微信小程序 / Android。发行用 `scripts\publish.cmd`（需登录 DCloud），发行后跑 `node scripts\patch-dist.mjs --stamp` 建基线。

CI 与本地命令等价：`.github/workflows/ci.yml` 在 push / PR 到 `main` 时跑后端 Ruff + pytest、前端静态检查 + 单测（Node 24 / Python 3.12）。

也可安装 pre-commit（仓库根目录执行）：

```powershell
dango-backend\.venv\Scripts\python.exe -m pip install -r dango-backend\requirements-dev.txt
dango-backend\.venv\Scripts\pre-commit.exe install
dango-backend\.venv\Scripts\pre-commit.exe run --all-files
```

## 八、PR 检查清单

- [ ] `ruff format --check`、`ruff check`、`pytest` 全绿（212 passed）
- [ ] `node scripts\check-frontend.mjs` 与 `test-frontend.mjs` 全绿（71 checks）
- [ ] 前端 HBuilderX 编译 / 运行 H5 通过
- [ ] 新增 / 修改接口有测试或手测记录
- [ ] 金额、余额、转账、分账相关改动逐条验证
- [ ] 新文案 5 种语言齐全，模板无中文硬编码
- [ ] 页面满足 7 条交互契约（themeClass / 字号 / 下拉刷新 / 返回拦截 / 空态组件 / useChrome / e2e 覆盖）
- [ ] 新增页面同步了四处：`pages.json` 注册、`tests/e2e` 两份清单、5 语言文案、`docs` 里的页面表
- [ ] 没有提交密钥、`.env`、数据库文件、构建产物
- [ ] 提交信息符合 Conventional Commits
