# Dango Ledger 前端（uni-app x 蒸汽模式）

团子账本 / Dango Ledger 的客户端。**uni-app x 蒸汽模式**（`manifest.json` 里 `"uni-app-x": { "vapor": true }`），Vue 3 组合式 API + Pinia，页面全部 `.uvue`，脚本用 `<script setup lang="uts">`。

- 所有业务数据走 HTTP，**前端不落盘、不做离线同步**，服务端 SQLite 是唯一数据源。
- token 存在本地 storage（`utils/session.uts`），启动即 `auth.restore()` 并用 `/api/auth/me` 校验；退出登录与全端登出会清掉。
- 离线只有只读快照：首页 / 账单 / 报表断网时回填上次缓存，不排队、不补传。
- 5 种语言：简体中文 / 繁體中文 / English / 日本語 / 한국어。

## 目录结构

```
dango-frontend/
├─ pages/            24 个页面（一页一目录，页面文件与目录同名）
├─ components/       DangoTabBar / EmptyState / LoginHint / NetBanner / ReceiptBlock / TransactionRow
├─ stores/           auth / books / budget / ledger / stats（Pinia）
├─ services/
│  └─ api.uts        uni.request 封装 + 全部接口 + X-Ledger-Id 注入 + 401 重放
├─ i18n/
│  ├─ index.ts       t / tn / formatDate / setLocale / SUPPORTED_LOCALES
│  └─ messages/      zh-Hans.json / zh-Hant.json / en.json / ja.json / ko.json
├─ utils/
│  ├─ money.uts      分 ↔ 元、千分位、符号
│  ├─ date.uts       月份、周起始日、shiftDate、日历空位
│  ├─ calc.uts       记账键盘算式（整数分）
│  ├─ category.uts   系统分类 i18n_key → 文案、图标、颜色
│  ├─ tag.uts        标签解析与去重
│  ├─ net.ts         网络状态订阅
│  ├─ toast.ts       统一 toast（H5 分支收尾）
│  ├─ theme.ts       主题令牌与切换
│  ├─ chrome.ts      useChrome：主题刷新 + 本地化标题
│  ├─ async.uts      settleAll：并发等全部结束再抛首个错误
│  ├─ ai-presets.uts 预置模型供应商（放 .uvue 里会被静态检查当成接口调用）
│  ├─ offline.uts    离线只读快照（列表 + 页面级 scope）
│  ├─ session.uts    token / 当前账本持久化
│  └─ export-browser.ts  H5 导出下载
├─ config.uts        API_BASE / LAN_HOST / API_PORT
├─ main.uts          createSSRApp + Pinia
├─ App.uvue          全局样式、设计变量、主题
├─ manifest.json     应用信息、蒸汽模式开关
└─ pages.json        路由（无原生 tabBar）
```

## 页面（24）

| 页面 | 路径 | 做什么 |
| --- | --- | --- |
| 首页 | `pages/index/index` | 本月收支概览、账户余额、最近流水、快捷入口 |
| 账单 | `pages/list/list` | 按月流水、类型/分类/账户/标签筛选、搜索、日历入口 |
| 报表 | `pages/stats/stats` | 分类占比、维度对比、月度趋势 |
| AI 记账 | `pages/ai/ai` | 模型预设、地址 / 模型 / 密钥 / 每日次数、连通测试、当日用量 |
| 消息 | `pages/notifications/notifications` | 未读角标、只看未读、全部已读、逐条切换与删除、加载更多 |
| 我的 | `pages/mine/mine` | 账本切换、主题、语言、消息入口、各功能入口、账号 |
| 记账/编辑 | `pages/edit/edit` | 算式键盘、分类/账户/标签/日期、小票、分账入口 |
| 账户 | `pages/accounts/accounts` | 账户列表、新建、余额重算 |
| 账本 | `pages/ledgers/ledgers` | 账本切换、新建改名、成员（按用户名添加 / 改角色 / 移除） |
| AA 分账 | `pages/splits/splits` | 无参=总览；`?tx=<id>`=单笔分账编辑 |
| 分类 | `pages/categories/categories` | 系统分类（只读）+ 自定义分类 |
| 日历 | `pages/calendar/calendar` | 每月每日收支，点选看当日明细 |
| 预算 | `pages/budget/budget` | 整月总额与分类预算、超支提示 |
| 导入 | `pages/import/import` | 支付宝/微信/通用 CSV、Excel，预览后提交 |
| 周期账单 | `pages/recurring/recurring` | 规则管理、补齐到今天 |
| 年度报告 | `pages/annual/annual` | 12 个月收支、月均、分类排行 |
| 回收站 | `pages/trash/trash` | 已删流水恢复 / 彻底删除 |
| 标签 | `pages/tags/tags` | 标签库、改名、删除 |
| 模板 | `pages/templates/templates` | 常用一笔存模板、一键套用 |
| 债务 | `pages/debts/debts` | 借入借出、分期结清 |
| 目标 | `pages/goals/goals` | 储蓄目标与存入进度 |
| 外币 | `pages/fx/fx` | 汇率维护与折算预览 |
| 账号安全 | `pages/security/security` | 改密码、刷新令牌、登出所有设备 |

底栏是自定义组件 `components/DangoTabBar.uvue`（`pages.json` **没有** `tabBar`）：账单 / 分类 / ＋ / 统计 / 我的。中间「＋」进记账页，其余用 `uni.redirectTo` 切换（不用 `reLaunch`，保留返回栈语义）。底栏规格见 [`../docs/dock-spec.md`](../docs/dock-spec.md)。

## 状态与数据

```
页面 .uvue → stores/*.uts → services/api.uts → 后端 /api/*
```

- `services/api.uts`：`uni.request` 封装；自动带 `Authorization`；模块级 `currentLedgerId` 注入 `X-Ledger-Id`；401 时先尝试 `/api/auth/refresh`，**只对 `GET` 或带 `client_request_id` 的写请求重放**，避免重复记账。
- `stores/auth.uts`：登录态、用户信息、token 生命周期。
- `stores/books.uts`：账本列表、当前账本、切换/新建/改名/删除、成员（按用户名添加 / 改角色 / 移除）。
- `stores/ledger.uts` / `stores/stats.uts` / `stores/budget.uts`：账户与分类字典、统计缓存、预算。
- 首屏并发：首页 5 个请求、账单 4 个、报表 4 个、日历 2 个、编辑页 4 个，统一用 `settleAll()`（`utils/async.uts`）而不是 `Promise.all`。
- 账单页下拉刷新 + 触底自动续页（`onReachBottom`），底部「加载更多」按钮保留作兜底。
- 字典缓存：账户 30s、分类 120s 内复用，写操作后主动失效。

## 国际化

- 入口在「我的」页语言行，选项由 `i18n/index.ts` 的 `SUPPORTED_LOCALES` 生成；选择写入 `app.locale` 并即时生效。
- 5 份语言包各 **993 key**、34 个顶层段；源语言 `zh-Hans`，兜底 `en`；检查脚本同时做反向检查（未被引用的 key 报警）。
- H5 端 `zh-Hant` / `ja` / `ko` 用动态 `import()` 按需加载；小程序与 App 端静态导入（包体已计入预算）。
- 模板里不写中文字面量；`computed` 内调 `t()` 才能随语言变化；复数用 `tn(key, n)`；月份/星期/今天昨天走 `utils/date.uts` + `date.*`，不依赖 `Intl`。
- 通知文案不在服务端翻译：后端只发 `kind` + `payload`，前端按 `notify.kinds.<kind>.title/body` 本地化。
- 流水行统一用 `components/TransactionRow.uvue`（`tx` / `showAccount` / `showMore`，事件 `select|hold|more`），三处列表不再各抄一份。
- 系统分类渲染 `t('category.' + i18n_key)`，自定义分类显示用户名字。
- 后端错误 `describeError` 走 `t('error.' + code, params)`，取不到才回落 `detail`。

规划与分档见 [`../docs/i18n-plan.md`](../docs/i18n-plan.md)。

## 设计系统

- 颜色、圆角、阴影、渐变全部走 `App.uvue` 的 CSS 变量（`--brand`、`--ink`、`--surface`、`--expense`、`--hairline`、`--shadow-*` …），页面里不写死色值。
- 字号只有 13 档：20 / 22 / 24 / 26 / 28 / 30 / 32 / 36 / 40 / 44 / 56 / 60 / 76rpx，检查脚本白名单锁死。
- 触控热区 ≥88rpx；空态统一 `<empty-state>`；页面根节点挂 `:class="themeClass"`；导航标题走 `useChrome()`。
- 样式只用简单 class（BEM 命名），禁止后代/子选择器（蒸汽模式限制）。
- 底栏为液态玻璃胶囊：透明底 + 上缘高光 + 底部折光 + 亮边，三端统一不使用 `backdrop-filter`；全宽磨砂底板已移除。

细节见 [`../docs/ui/design-tokens.md`](../docs/ui/design-tokens.md)。

## 开发与检查

1. 用 **HBuilderX** 打开本目录（`dango-frontend/`），运行到 H5 / 微信小程序 / Android。
2. 后端地址在 `config.uts` 的 `API_BASE`；真机预览改 `LAN_HOST` 为电脑局域网 IP。
3. 静态检查与单测（不需要 HBuilderX）：

```powershell
node scripts\check-frontend.mjs     # 24 页注册、993 key × 5 对齐、字号/热区契约、包体预算
node scripts\test-frontend.mjs      # 81 项单测：算式、周起始日、日历空位、复数…
```

4. 发行产物：`scripts\publish.cmd`（需登录 DCloud），发行后 `node scripts\patch-dist.mjs --stamp` 建基线并还原被改写的 `mp-weixin.appid`。

当前发行包体（2026-12-02 实测）：微信小程序 **733.8KB** / 2048KB，H5 **1017.8KB**，Android www **870.8KB** / 6144KB；5 语言包共 216.8KB（单语言 ≤50KB）。

为什么小程序 / App 不拆语言包：这两端没有可靠的运行时 chunk 机制，动态 `import()` 拿不到 JSON，拆分包还要处理主包引用，收益（约 140KB）不抵风险；预算内先静态打包，单语言上限 50KB（ja 48.3KB 已接近）。

## 约定

- 更新用 PUT，不用 PATCH（微信 `wx.request` 不支持）。
- 记账写请求带 `client_request_id`（8–64 位），保证重试幂等。
- 新增文案 5 份语言包同时补齐，否则检查失败。
- 页面不直接 `uni.request`，不缓存账本数据到 Storage。
- 开发规范详见 [`../CONTRIBUTING.md`](../CONTRIBUTING.md)。
