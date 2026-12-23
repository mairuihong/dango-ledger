# 贡献规范

本文件是 Dango Ledger / 团子账本 的代码规范。提交前请先读一遍。

---

## 一、先读这条：防膨胀三条守则

v2 把项目从 24 页 / 108 端点 / 22 表砍到 **7 页 / 24 端点 / 7 表**，代价是两天。让它长回去，只需要每个 PR 加一点点。

**三条硬守则，违反任意一条的 PR 先讨论，不要直接写代码：**

1. **不新增表**。现有 7 张（users / accounts / categories / transactions / budgets / ledgers / schema_migrations）之外的字段先问：能不能塞进 `note` 或 JSON？真需要就加列，不加表。
2. **不新增页面**。页面只能从现有 7 页里取：账单 list、统计 stats、记一笔 edit、我的 mine、资产 accounts、分类 categories、预算 budget。新需求先想「能不能是这个页面上的一个区块 / 一个 sheet」。
3. **不新增依赖**。前端只允许 `vue` / `pinia` / `vue-i18n`；后端只允许 `fastapi` / `uvicorn` / `pydantic` / `pyjwt` / `pytest` + 标准库（SQLite 用 `sqlite3`，不上 ORM）。

**准入问句（每次想加功能都问一遍）：**

> 删掉它，用户会怎样？
> 答「他会少一个入口」→ 别加。
> 答「他记不了账」→ 加。

配套判断：*需要新增一张表、或新增一个页面、或新增一次点击的功能，就不属于「比基础记账多一点点」。*

被砍掉的功能（AI 记账、多账本、分账、债务、目标、周期记账、模板、常用备注、小票 OCR、标签、通知中心、审计/安全/隐私页、汇率、日历页、年度报告、JSON 导入、批量选择）代码都在 `app/routers/_legacy/`、`app/_legacy/`、`tests/_legacy/`，**不 import、不参与测试与覆盖率**，观察两周后删。要复活其中某个功能，先改 `docs/simplification-plan.md` 的能力边界，再动代码。

---

## 二、分支与提交

- 主分支 `main` 保持可运行；开发用 `feat/xxx`、`fix/xxx`、`docs/xxx`、`chore/xxx`。
- 提交信息用 **Conventional Commits**：

```
feat(backend): 预算接口返回 over_budget 标记
fix(frontend): 修复账单页回收站视图下拉不刷新
docs: 更新环境变量表
refactor(backend): 抽取余额变更函数
test: 补充转账编辑用例
chore: 升级 ruff
```

- 一个提交只做一件事；不要混入无关格式化。
- 不提交 `.venv/`、`node_modules/`、`unpackage/`、`data/`、`*.db`。

---

## 三、Python / 后端

- Python 3.10+；类型注解必须写；数据库用标准库 `sqlite3`，不引入 ORM。
- 格式与静态检查统一用 **Ruff**（配置在 `dango-backend/pyproject.toml`）：

```powershell
cd dango-backend
.venv\Scripts\python.exe -m ruff format .
.venv\Scripts\python.exe -m ruff check --fix .
.venv\Scripts\python.exe -m pytest tests -q     # 152 passed
```

- 行宽 100；双引号；LF；4 空格缩进。
- FastAPI 的 `Depends(...)` 默认参数是官方写法，Ruff 的 `B008` 已按文件忽略。
- 业务规则：
  - 金额一律整数「分」，禁止浮点入库；
  - 主键 UUID；删除写 `deleted_at` 墓碑，回收站在账单页筛「已删除」；
  - 单账本语义：`deps.get_ledger_id(user)` 直接返回 `user["id"]`，`ledger_id` 恒等于 `user_id`（保留该列只为将来可能的多账本，`X-Ledger-Id` 请求头已忽略）；
  - 所有业务查询必须带 `user_id` 与 `ledger_id`（`db.LEDGER_SCOPED_TABLES` 现在是 4 张：accounts / categories / transactions / budgets）；
  - 系统分类固定 `user_id='__system__'` 且 `ledger_id` 为空串，查询条件写成 `(ledger_id=? OR user_id='__system__')`；
  - 余额变更、转账配对、编辑回滚、删除冲销必须在同一个 SQLite 事务内；
  - 统计只算 `income` / `expense`，转账（`transfer` / `transfer_in`）不计收支。
- 错误统一 `AppError(code, status, message, params=None, headers=None)`（`app/errors.py`），响应体为
  `{"detail": "中文兜底", "code": "account.not_found", "params": {}}`；新增错误要同步在 5 份语言包里加 `error.<code>`，否则 `check-frontend.mjs` 的「后端错误码缺文案」会 FAIL。
- 新增接口必须补 pytest 用例；测试用 `tmp_path` 临时数据库，不碰开发库。
- 覆盖率门禁 `fail_under = 85`（`pyproject.toml` 的 `[tool.coverage.report]`），`app/_legacy/*` 与 `app/routers/_legacy/*` 已 omit。当前 86.6%，余量很小——新增代码顺手写测试。
- **改了接口就重导契约快照**：`.venv\Scripts\python.exe scripts\dump_openapi.py`；`tests/test_openapi_snapshot.py` 会比对 `docs/openapi.json`，忘了导就红。
- 不要在服务端写用户可见文案：错误给 `code`、通知给 `kind` + `payload`，前端按 key 本地化。
- SQL 字符串里不要写 `#` 注释（`sqlite3` 会报 `unrecognized token: "#"`）。
- `db.py` 的迁移是**只增不改**：往 `MIGRATIONS` 末尾追加编号（当前 9 条，历史编号 1/4/6/7/8/11/18/20/22 保留不重排），加列走 `_COLUMN_MIGRATIONS`，不要改已发布的旧编号。
- 真实库清理由 `scripts/prune_legacy_tables.py` 负责：**默认演练**，`--apply` 才动库且先备份到 `data/backups/`；它会先删索引再 DROP 表/列（索引引用待删列时 SQLite 会报 `error in index ... after drop column`）。

---

## 四、前端 / uni-app x

- 项目是 **uni-app x 蒸汽模式**，页面 `.uvue`，脚本用 `<script setup lang="uts">`；只有 `i18n/index.ts`、`utils/chrome.ts`、`utils/theme.ts` 等纯逻辑模块用 `.ts`。
- 只支持组合式 API，禁止选项式、`mixin`。
- **样式只用简单 class**，层级用 BEM（`.entry__title`）；禁止 `.a .b`、`>`、属性选择器。SCSS 可用，但产物必须落到简单 class。
- 组件样式默认隔离；需要外部控制时用 `defineOptions({ styleIsolation: 'app' })` 并写明原因。
  - 反例：`TransactionRow.uvue` 里的 `.icon-circle` / `.amount` 曾只写在 `App.uvue`，小程序端组件不穿透，图标塌成灰块——组件自己的样式必须写在组件自己的 `<style>` 里。
- 数据流固定：

```
页面 .uvue → Pinia store → services/api.uts → 后端
```

  - 页面不直接 `uni.request`；
  - **所有业务数据走接口，禁止 localStorage / Storage 缓存账本数据**；
  - token 只放内存（`utils/session.uts`），重启重新登录；
  - 现有 store 只有 4 个：`auth`（登录态）、`ledger`（账户/分类/流水）、`stats`、`budget`。
- HTTP：更新用 **PUT**，不要用 PATCH（微信 `wx.request` 不支持 PATCH）；后端对关键资源保留 PATCH 别名只是为了 curl 调试。
- 金额只做展示格式化（`utils/money.uts`）；余额、统计、转账配对以服务端返回为准。
- 并发请求用 `utils/async.uts` 的 `settleAll()`，不要直接 `Promise.all`（reject 会让其余失败变成 unhandled rejection）。
- 账号可不绑定：记账时 `account_id` 允许 `null`（`edit.accountUnbound` → 传 `null`），后端已放开。

### 交互契约（`scripts/check-frontend.mjs` 强制）

1. 每个页面根节点挂 `:class="themeClass"`（漏一页切主题就露旧配色）。
2. 字号只用 13 档白名单：20 / 22 / 24 / 26 / 28 / 30 / 32 / 36 / 40 / 44 / 56 / 60 / 76rpx。
3. 四个 tab 页（list / categories / stats / mine）必须在 `pages.json` 开 `enablePullDownRefresh`。
4. 编辑页必须有 `onBackPress`，有改动时二次确认。
5. 空态统一用 `<empty-state>`（`components/EmptyState.uvue`），页面里不许手写 `class="empty"`。
6. 页面外观走 `utils/chrome.ts` 的 `useChrome(titleKey)`，禁止裸调 `uni.setNavigationBarTitle`。
7. `pages.json` 的每个页面都必须出现在 `tests/e2e/h5-smoke.mjs` 与 `tests/e2e/h5-layout.mjs` 清单里（差集直接 FAIL）。
8. 列表行统一用 `components/TransactionRow.uvue`（`tx` / `showAccount` / `showMore`，事件 `select|hold|more`）。

另有：触控热区 ≥88rpx（文本小按钮纵向 padding ≥12rpx）；`uni.showToast` 统一走 `utils/toast.ts`；`/static/` 引用必须存在；`scripts/*.ps1` 必须带 UTF-8 BOM；UTS 不得使用 JS 专有写法（`any` 断言、可选链兜底类型等，规则在检查脚本里）。

### 横滑行必须放开裁剪

`scroll-view[scroll-x]` 里的行容器如果不是 `overflow: visible`，uni-app x 的 view 默认 `overflow: hidden` 会把整行裁到可视宽度，外层 `.uni-scroll-view` 因此算不出溢出，表现为「内容明明超宽却滑不动」，且三端都这样，只有真去拖才看得出来。

- 行容器（`pages/edit/edit.uvue` 的 `.sub-chips`）保留 `flex-wrap: nowrap` + `overflow: visible`；chip 自己 `flex-shrink: 0`，否则会被压扁。
- `check-frontend.mjs` 的「横滑行容器被裁剪」会盯这些容器，新增同类行容器一并登记到 `hscrollRows`。

### 能滑 ≠ 看得出能滑：滚动区必须有渐隐提示

滚动条一律 `:show-scrollbar="false"`，光靠「chip 被直切」用户会当成排版 bug。所有可滚动区都要有可见提示：

- 横滑行：行外面套一层 `.hscroll`，行内 `<scroll-view>` 之后放 `<view class="hscroll-fade"></view>`；`.hscroll-fade` 是右缘 56rpx 的 `linear-gradient(90deg, var(--surface-0), var(--surface))`，加 `pointer-events: none` 才不会吃掉右缘的点击和拖拽。
- 纵向滚动区（记账页分类九宫格）：`.cat-box` 高度要「两行 + 第三行露半截」（492rpx），再叠一层底边 `.cat-fade` 渐隐，用户才知道下面还有内容。
- 渐隐色用 `--surface-0`（各主题 `--surface` 的 0 透明版本），内容不溢出时渐隐层与卡片同色、等于隐形；`.hscroll-fade` / `.cat-fade` 必须在 `.theme-light` 与 `.theme-dark` 都有定义。
- `mask-image` 在 uni-app x 上不可用（`@dcloudio/uni-nvue-styler/lib/css.json` 里没有），只能用「同色渐变层 + pointer-events: none」。

#### 滑到尽头必须把渐隐收掉

渐隐层哪怕 `pointer-events: none`，也仍是半遮挡的一层色块：滚到尽头时最后一枚 chip 会被压在渐变下，看起来像被切掉。所以渐隐要跟着滚动位置收放，**不能用 `@scrolltolower` / `@scrolltoupper`**：

- H5 的横向 `scroll-view` 滚到最右**不触发** `scrolltolower`，实测只有竖向会触发；微信小程序端能触发，但两端行为不一致等于没法用。
- `detail` 里只有 `scrollLeft/scrollWidth/scrollHeight/scrollTop`，**没有 `clientWidth/clientHeight`**，可视宽高必须自己量：`uni.createSelectorQuery().select('.sub-scroll').boundingClientRect()`。
- 判定：`e.detail.scrollLeft + viewW >= e.detail.scrollWidth - 2`。留 2px 容差，因为 rpx 换算到 mp 会有 0.5px 级小数，卡 `- 1` 会永远差一点点收不掉。
- **内容行量不出长度**：`.sub-chips` 的 `width` 恒等于可视宽（子元素是溢出而不是撑开盒子），只有 `scrollWidth` 是真长度。判断「溢不溢出」要用 `selectAll('.sub-chip')` 拿最后一枚的 `right` 跟 `view.left + viewW` 比。
- 分类切换 / 键盘态变化后行内容会变，必须在 `selectParent`、保存后再记之后调 `refreshRowFades()`；它连量两遍（`setTimeout(..., 120)`），第一遍还在旧布局上。
- 契约：`check-frontend.mjs` 的「渐隐到尽头不收」会盯 `v-if="!subAtEnd"`、`createSelectorQuery` 与 `scrollLeft + viewW >= scrollWidth` 判定。

### 记账页四条硬规矩

1. **顶部 chip 是胶囊**（`.chip` 高 56rpx、`border-radius: 999rpx`，外面套 `.chip-hit` 撑到 44px 热区），emoji 与文字拆成 `.chip-ic` / `.chip-tx` 两段，靠 flex 居中——写成一行文本时 emoji 的字形 bearing 会让整体偏移 0.5px。
2. **日期走自绘日历**（`.cal-sheet` + `.cal-grid`，7 列 `width: 14.2857%`），不用原生日期选择器。
3. **分类九宫格是纵向滚动区**，`.cat-box` 与 `.cat-vscroll` 必须同高（不同高整行会被外层裁掉），键盘展开时 `.edit-keys .cat-box` 收窄到 310rpx 并把 `.sub-head` 隐藏。
4. **键盘金额不换行**：`.keypad-amount` 带 `white-space: nowrap`，字号用 `amountFontSize` 自适应；保存按钮按 `canSubmit` 切 `.key-save-off`。

细节见 `docs/ui/design-tokens.md`。

### 发布：必须全量重编

HBuilderX 的**增量编译**偶尔会产出「新 `pages/x/x.wxml` + 旧 `pages/x/x.js`」，两份产物里的短变量表不一致。小程序端表现为插值渲染成编译器内部 id，例如 `💳 chip-soft`、`¥ e83_98`、`Object,Object,Object`；H5 与 App 不受影响，H5 一切正常最容易让人误判成「只是模拟器缓存」。

- `scripts/publish.cmd` 已在每次 `publish` 前删除对应产物目录（web / mp-weixin / app-android），别把这个清理删掉。
- 手动跑 `cli.exe publish` 时也要先删目录；删不掉多半是微信开发者工具占着，先 `cli.bat close --project <产物目录>`。
- 发行会把 `manifest.json` 的 `mp-weixin.appid` 写成 `null`，必须用 `node scripts/patch-dist.mjs --api-base ... --stamp` 还原，并给产物 `project.config.json` 写回 appid `wx6415beb469b4c865`（写 JSON 必须走 node `fs`，PowerShell `Set-Content` 会按 GBK 读并带 BOM，中文被破坏后报 `PROJECT_CONFIG_JSON_ERROR`）。

### .ps1 必须是 UTF-8 with BOM

PowerShell 5.1 按 ANSI 读没有 BOM 的脚本，中文注释会直接把文件解析成一片 `Unexpected token`。改完 `scripts/*.ps1` 用 `fs.writeFileSync(p, String.fromCharCode(0xfeff) + src, "utf8")` 补回 BOM。

---

## 五、i18n 规范

- 源语言 `zh-Hans`，兜底 `en`，当前 5 种：`zh-Hans` / `zh-Hant` / `en` / `ja` / `ko`，各 **409 key**；检查脚本会反向扫描未引用的 key（动态前缀 `nav.` / `language.` / `category.` / `error.` / `date.` 除外）。
- 页面只 import 窄接口：`t` / `tn` / `formatDate` 等来自 `@/i18n`；**新增文案必须 5 份语言包同时补齐**，否则占位符对齐检查会 FAIL。
- key 命名：`页面.语义`（`list.emptyTitle`）、`category.<i18n_key>`、`error.<code>`；`error` 段必须真正嵌套，字面含点的键永远命不中。
- 模板里禁止中文字面量（检查脚本会扫）；`computed` 内调用 `t()` 才会随语言变化，普通函数只在调用时取值。
- 系统分类渲染 `t('category.' + i18n_key)`，自定义分类显示用户 `name`；筛选走 `category_id`，不受语言影响。74 个 `category.*` key 与 `app/seed.py` 的 `SYSTEM_CATEGORIES` / `SYSTEM_SUB_CATEGORIES` 一一对应，加分类必须同时加 5 份文案。
- 月份 / 星期 / 今天昨天走 `utils/date.uts` + `date.*` 语言包，不依赖 `Intl`；复数走 `tn(key, n)`。
- 占位符之间的空格是语言相关的：从源语言复制到其他语言时逐个核对（韩语曾把 `{entries} {kind}` 写成 `{entries}{kind}`）。
- 单语言 JSON ≤ 50KB（90% 预警）；H5 端 zh-Hant / ja / ko 走动态 `import()`，小程序 / App 端静态导入（这两端没有可靠的运行时 chunk，拆包收益不抵风险）。
- **删除功能时同步删文案**：后端不再抛的错误码、页面不再用的段一起清掉，否则「未引用 key」警告会越堆越多。

---

## 六、接口约定

- 路径统一 `/api/...`；JSON 字段 snake_case。
- 认证：`Authorization: Bearer <token>`；401 统一清 token 并回登录页；`/api/auth/refresh` 在 `DANGO_REFRESH_GRACE_MINUTES` 内可续期；401 重放只对幂等请求（GET，或带 `client_request_id` 的写请求）生效。
- 账本：单账本，`ledger_id == user_id`，前端不再发送 `X-Ledger-Id`。
- 列表返回 `{items, total, page, page_size}`；账户列表额外带 `total_balance`；分类列表直接返回数组。
- 错误体固定 `{detail, code, params}`；422 统一 `validation.invalid` + `params.field`；可预期的业务失败用 4xx，不要 200 包错误。
- 金额字段一律整数分；时间用 ISO8601，月份 `YYYY-MM`。
- 写请求建议带 `client_request_id`（8–64 位），后端按 `(user_id, client_request_id)` 幂等。
- 当前 24 个路径（见 `docs/openapi.json`）：auth 8、accounts 3、categories 2、transactions 5（含 `deleted` / `restore`）、budgets 1、stats 3、export 1、health 1。加了接口就重导快照。

---

## 七、目录约定

```
dango-backend/
  app/             config / db / deps / errors / auth / seed / schemas / maintenance / main
  app/routers/     7 个活跃路由：auth / accounts / categories / transactions / budgets / stats / export
  app/routers/_legacy/   15 个已下线路由（不 import，观察两周后删）
  app/_legacy/     已下线服务：ai / audit / fx / importer / json_import / notify /
                   recurring_service / seed_tags / schemas（同样不 import）
  tests/           测试（tests/_legacy/ 不收集）
  scripts/         dump_openapi.py / prune_legacy_tables.py
  pyproject.toml   Ruff + pytest + coverage 配置

dango-frontend/
  pages/           7 个页面（.uvue，一页一目录）：list / stats / edit / mine / accounts / categories / budget
  components/      DangoTabBar / EmptyState / LoginHint / NetBanner / TransactionRow
  stores/          auth / budget / ledger / stats
  services/api.uts uni.request 封装 + 全部接口
  i18n/            index.ts + messages/{zh-Hans,zh-Hant,en,ja,ko}.json
  utils/           money / date / calc / category / net / offline / session / toast / theme /
                   chrome / async / export-browser
  config.uts       API_BASE / LAN_HOST / API_PORT
  main.uts         Vue + Pinia
  App.uvue         全局样式与设计变量
  manifest.json    应用信息 + 蒸汽模式
  pages.json       路由（无原生 tabBar，底栏是自定义组件）
```

---

## 八、提交前检查

```powershell
# 后端格式 + lint + 测试 + 覆盖率
.\scripts\check.cmd

# 前端静态检查 + 单测 + 产物指纹（不触发编译）
.\scripts\check.cmd -Frontend

# 只跑前端
node scripts\check-frontend.mjs
node scripts\test-frontend.mjs
```

`check.cmd` 第一步是 `ruff format --check`，**任何未格式化文件都会让整个门禁 exit 1**——本地先跑一次 `.venv\Scripts\python.exe -m ruff format .`。

前端编译 / 运行在 **HBuilderX** 中完成：打开 `dango-frontend/`，运行到 H5 / 微信小程序 / Android。发行用 `scripts\publish.cmd`（需登录 DCloud），发行后跑 `node scripts\patch-dist.mjs --api-base http://127.0.0.1:8000 --stamp` 建基线。

CI 与本地命令等价：`.github/workflows/ci.yml` 在 push / PR 到 `main` 时跑后端 Ruff + pytest、前端静态检查 + 单测（Node 24 / Python 3.12）。

也可安装 pre-commit（仓库根目录执行）：

```powershell
dango-backend\.venv\Scripts\python.exe -m pip install -r dango-backend\requirements-dev.txt
dango-backend\.venv\Scripts\pre-commit.exe install
dango-backend\.venv\Scripts\pre-commit.exe run --all-files
```

---

## 九、PR 检查清单

- [ ] `ruff format --check`、`ruff check`、`pytest` 全绿（152 passed，覆盖率 ≥85%）
- [ ] `node scripts\check-frontend.mjs` 与 `test-frontend.mjs` 全绿（59 项 + 81 项）
- [ ] 前端 HBuilderX 编译 / 运行 H5 通过
- [ ] 没有违反防膨胀三条守则（不新增表 / 页面 / 依赖）；真需要，先在 `docs/simplification-plan.md` 改边界
- [ ] 新增 / 修改接口有测试，且重导了 `docs/openapi.json`
- [ ] 金额、余额、转账相关改动逐条验证
- [ ] 新文案 5 种语言齐全，模板无中文硬编码
- [ ] 页面满足 8 条交互契约（themeClass / 字号 / 下拉刷新 / 返回拦截 / 空态组件 / useChrome / e2e 覆盖 / 列表行用 TransactionRow）
- [ ] 新增页面同步了四处：`pages.json` 注册、`tests/e2e` 两份清单、5 语言文案、README 的页面表
- [ ] 删除功能时同步清了文案、样式、接口、测试与文档
- [ ] 没有提交密钥、`.env`、数据库文件、构建产物
- [ ] 提交信息符合 Conventional Commits
