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

### 横滑行（备注 / 标签 / 细分）必须放开裁剪

`scroll-view[scroll-x]` 里的行容器如果不是 `overflow: visible`，uni-app x 的 view 默认 `overflow: hidden` 会把整行裁到可视宽度，外层 `.uni-scroll-view` 因此算不出溢出，表现为「内容明明超宽却滑不动」，且三端都这样，只有真去拖才看得出来。

- 行容器（`pages/edit/edit.uvue` 的 `.tag-chips` / `.suggest-row` / `.sub-chips`）保留 `flex-wrap: nowrap` + `overflow: visible`；chip 自己 `flex-shrink: 0`，否则会被压扁。
- `scripts/check-frontend.mjs` 的「横滑行容器放开裁剪」项会盯这三处，新增同类行容器一并登记。
- 验证方式：H5 用 `_tools/edit-row-probe.mjs`（量 `scrollWidth > clientWidth` 且 `scrollLeft` 能动），小程序用 `_tools/mp-auto/scroll-probe.js`（`el.scrollTo(200, 0)` 后读 `scrollLeft`）。

### 能滑 ≠ 看得出能滑：滚动区必须有渐隐提示

滚动条一律 `:show-scrollbar="false"`，光靠「chip 被直切」用户会当成排版 bug。所有可滚动区都要有可见提示：

- 横滑行（备注 / 标签 / 细分）：行外面套一层 `.hscroll`（`position: relative` + `margin-top`），行内 `<scroll-view>` 之后放 `<view class="hscroll-fade"></view>`；`.hscroll-fade` 是右缘 56rpx 的 `linear-gradient(90deg, var(--surface-0), var(--surface))`，加 `pointer-events: none` 才不会吃掉右缘的点击和拖拽。
- 纵向滚动区（记账页分类九宫格）：`.cat-box` 高度要「两行 + 第三行露半截」（386rpx），再叠一层底边 `.cat-fade` 渐隐，用户才知道下面还有 4 行。
- 渐隐色用 `--surface-0`（各主题 `--surface` 的 0 透明版本），内容不溢出时渐隐层与卡片同色、等于隐形。
- `mask-image` 在 uni-app x 上不可用（`@dcloudio/uni-nvue-styler/lib/css.json` 里没有），只能用「同色渐变层 + pointer-events: none」。
- 验证方式：`_tools/scroll-affordance.mjs`（H5 无头 Edge，量渐隐层数量/计算色、`elementFromPoint` 证明渐隐层没挡住 chip 的命中、分类区可见项数）。

#### 滑到尽头必须把渐隐收掉

渐隐层哪怕 `pointer-events: none`，也仍是半遮挡的一层色块：滚到尽头时最后一枚 chip 会被压在渐变下，看起来像被切掉。所以渐隐要跟着滚动位置收放，**不能用 `@scrolltolower` / `@scrolltoupper`**：

- H5 的横向 `scroll-view` 滚到最右**不触发** `scrolltolower`（`deltaX` 判据与事件节流都对不上），实测只有竖向会触发；微信小程序端能触发，但两端行为不一致等于没法用。
- `detail` 里只有 `scrollLeft/scrollWidth/scrollHeight/scrollTop`，**没有 `clientWidth/clientHeight`**，可视宽高必须自己量：`uni.createSelectorQuery().select('.tag-scroll').boundingClientRect()`，结果写进 `tagViewW` 之类的 ref。
- 判定：`e.detail.scrollLeft + viewW >= e.detail.scrollWidth - 2`（竖向用 `scrollTop + viewH >= scrollHeight - 2`）。留 2px 容差，因为 rpx 换算到 mp 会有 0.5px 级的小数，卡 `- 1` 时永远差一点点收不掉。
- **内容行量不出长度**：`.tag-chips` / `.sub-chips` 的 `width` 恒等于可视宽（子元素是溢出而不是撑开盒子），只有 `scrollWidth` 是真长度。判断「这一行到底溢不溢出」要用 `selectAll('.sub-chip')` 拿最后一枚的 `right`，跟 `view.left + viewW` 比。
- 分类/子分类/标签变化后行内容会变，必须在 `init()`、`selectParent`、`addTagValue`、`removeTag`、保存后再记之后调 `refreshRowFades()`；它连量两遍（`setTimeout(..., 120)`），第一遍还在旧布局上。
- 契约：`scripts/check-frontend.mjs` 的「渐隐随滚动到尽头收掉」会盯 `v-if="!catAtEnd"`、三行 `!subAtEnd/!suggestAtEnd/!tagAtEnd`、`createSelectorQuery` 与 `scrollLeft + viewW >= scrollWidth` 判定。
- 探针：`_tools/fade-atend-probe.mjs`（430×930）、`_tools/fade-atend-wide-probe.mjs`（900×900）、`_tools/fade-subrow-probe.mjs`（逐父分类量子行溢出）、`_tools/mp-auto/subend.js`（小程序逐行滑到底数渐隐）。

### 发布：必须全量重编

HBuilderX 5.38 的**增量编译**偶尔会产出「新 `pages/x/x.wxml` + 旧 `pages/x/x.js`」，两份产物里的短变量表不一致。小程序端表现为插值渲染成编译器内部 id，例如 `💱 e34_4a`、`💳 chip-soft`、`¥ e83_98`、`Object,Object,Object`；H5 与 App 不受影响，H5 一切正常最容易让人误判成「只是模拟器缓存」。

- `scripts/publish.cmd` 已在每次 `publish` 前删除对应产物目录（web / mp-weixin / app-android），别把这个清理删掉。
- 手动跑 `cli.exe publish` 时也要先删目录；删不掉多半是微信开发者工具占着，先 `cli.bat close --project <产物目录>`。
- 判断是否踩坑：`pages/x/x.wxml` 里 `{{V}}` 之类的短名与 `pages/x/x.js` 的 data 键必须对得上；对不上就重编。

### .ps1 必须是 UTF-8 with BOM

PowerShell 5.1 按 ANSI 读没有 BOM 的脚本，中文注释会直接把文件解析成一片 `Unexpected token`。改完 `scripts/*.ps1` 用 `fs.writeFileSync(p, "\uFEFF" + src, "utf8")` 补回 BOM。

## 四、i18n 规范

- 源语言 `zh-Hans`，兜底 `en`，当前 5 种：`zh-Hans` / `zh-Hant` / `en` / `ja` / `ko`，各 **993 key**、34 个顶层段；检查脚本会反向扫描未引用的 key（动态前缀 `nav.` / `language.` / `tag.` / `category.` / `error.` / `date.` / `import.format.` 除外）。
- 页面只 import 窄接口：`t` / `tn` / `formatDate` 等来自 `@/i18n`；**新增文案必须 5 份语言包同时补齐**，否则 `check-frontend.mjs` 的占位符对齐检查会 FAIL。
- key 命名：`页面.语义`（`list.emptyTitle`）、`category.<i18n_key>`、`error.<code>`；不要在 key 里带点号以外的前缀嵌套错误（`error` 段必须真正嵌套，字面含点的键永远命不中）。
- 模板里禁止中文字面量（检查脚本会扫）；`computed` 内调用 `t()` 才会随语言变化，普通函数只在调用时取值。
- 系统分类渲染 `t('category.' + i18n_key)`，自定义分类显示用户 `name`；筛选走 `category_id`，不受语言影响。
- 月份 / 星期 / 今天昨天走 `utils/date.uts` + `date.*` 语言包，不依赖 `Intl`；复数走 `tn(key, n)`。
- 占位符之间的空格是语言相关的：从源语言复制到其他语言时逐个核对（韩语曾把 `{entries} {kind}` 写成 `{entries}{kind}`）。
- 单语言 JSON ≤ 50KB（90% 预警）；H5 端 zh-Hant / ja / ko 走动态 `import()`，小程序 / App 端静态导入（这两端没有可靠的运行时 chunk，拆包收益不抵风险）。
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
- [ ] 页面满足 8 条交互契约（themeClass / 字号 / 下拉刷新 / 返回拦截 / 空态组件 / useChrome / e2e 覆盖 / 列表行用 TransactionRow）
- [ ] 新增页面同步了四处：`pages.json` 注册、`tests/e2e` 两份清单、5 语言文案、`docs` 里的页面表
- [ ] 没有提交密钥、`.env`、数据库文件、构建产物
- [ ] 提交信息符合 Conventional Commits
