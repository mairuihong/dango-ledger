# 全页面功能体检报告

- 日期：2026-11-27 ~ 2026-11-28
- 范围：H5（Edge headless + CDP 9372）、微信小程序（开发者工具 CDP 9333 模拟器）、Android（仅编译）
- 账号：demo87431 / 123456（演示数据 6 笔账单；该账号已于 2026-12-14 并入 test / 123456）
- 结论（14 页时代）：**14 个页面功能全部可用、样式正常、控制台 0 错误**；过程中发现并修掉 9 个真实缺陷。

> **历史快照**：第一～五节的页面数量与工具数字停留在 2026-11-27 的 14 页版本。当前仓库已有 **24 页**，24 页已在 2026-12-02 全部完成同口径 H5 冒烟 + 三视口体检（见「六、24 页体检结果」）。最新工程数字见 [optimization-log.md](optimization-log.md)。

## 当前状态（2026-12-02）

| 项 | 本报告（2026-11-28） | 现状 |
| --- | --- | --- |
| 页面 | 14 | **24**（新增 ledgers / splits / tags / templates / debts / goals / fx / notifications / audit / ai） |
| 后端测试 | 104 passed | **275 passed**（覆盖率 89.09%，门槛 87%） |
| 语言包 | 5 语言 105.7KB | 5 语言 **993 key**、216.8KB（单语言预算 50KB） |
| 文案引用 / 错误码 | 449 处 / 38 码 | **868 处** / **102 码** |
| 前端静态契约 | 42 项 | 14 条 CSS + **7 条交互** + toast 3 条 |
| 前端单测 | 42 checks | **81 checks** |
| 包体 | mp 929.6 / web 642.4 / app 369.8 KB | mp 733.8 / web 1017.8 / app 870.8 KB（2026-12-02 发行） |
| 控制台错误 | 0 | 24 页复测仍 0 |

## 一、页面功能验收

| 页面 | 验收项 | 结果 |
| --- | --- | --- |
| 首页 index | 汇总卡、最近账单、四个快捷入口（日历/资产/报表/分类）、预算剩余 | PASS |
| 账单 list | 月份切换、类型筛选（全部 6 / 支出 5 / 收入 1 / 转账 0）、关键词搜索（按「搜索」触发）、行点击回填记账页、长按删除弹窗 | PASS |
| 报表 stats | 支出/收入报表切换、分类排行、近 6 个月柱状、月预算设置与持久化、分类预算/年度报告入口 | PASS |
| 记账 edit | 支出/收入/转账三档切换高亮、四则运算键盘、分类选择、账户 chip、不绑账户、保存/再记 | PASS |
| 资产 accounts | 新增资产、编辑、删除（含「有流水时服务端会拒绝」）、按流水重算余额 | PASS |
| 分类 categories | 支出/收入分页、系统分类 32 条全部带 i18n_key、自定义新增/删除、系统分类禁删 | PASS |
| 日历 calendar | 月份切换、热力格、点日期看当日明细 | PASS |
| 预算 budget | 总预算保存、分类预算保存、留空=不限额 | PASS |
| 导入 import | 粘贴 CSV → 解析预览 → 确认导入（toast「已导入 1 笔」） | PASS（曾 100% 失败，已修） |
| 周期账单 recurring | 新建规则、删除确认、补齐到今天 | PASS |
| 年度报告 annual | 年份切换、全年汇总、12 月走势、分类排行 | PASS |
| 回收站 trash | 空态、找回（toast「已找回」） | PASS |
| 账号安全 security | 修改密码、刷新令牌、全部登出 | PASS |
| 我的 mine | 登录/注册、主题切换（跟随系统/浅色/深色）、语言切换（5 语言 action sheet）、导出 CSV/JSON、关于、注销账户 | PASS |

样式体检：14 页 × 三视口（390x844 / 360x740 / 820x1180）× 浅/深两套主题，42 条记录、console 错误 0；无功能级越界；底栏胶囊 + 磨砂在两套主题下实测生效（同状态切 `backdrop-filter: none` 采样平均差 2.206、单点最大 114）。

## 二、修掉的真实缺陷

1. **全站 `¥NaN.NaN`（最严重）** —— `dango-backend/app/routers/stats.py:129` 预算快照键写成 `"set"`，UTSJSONObject 的 `set` 是只读方法，解析抛 `Cannot assign to read only property 'set'`，整个 overview 残缺。改为 `"configured"`，同步两个断言测试。
2. **H5 toast 永不消失** —— 运行时 duration 到期不收起弹层，跨页常驻遮挡。新增 `dango-frontend/utils/toast.ts` 统一入口（H5 分支自己复位/收尾），94 处 `uni.showToast` 全量迁移到 14 个页面。
3. **H5 导出数据点了没反应** —— `uni.downloadFile` 只给临时路径、`uni.openDocument` 在浏览器无实现且 fail 也不触发。新增 `dango-frontend/utils/export-browser.ts`（fetch + Blob + `a[download]`），mine 页按 `#ifdef H5` 分流，并加 `mine.exportStarted` 5 语言文案。实测 `Browser.downloadWillBegin` 收到 `dango-ledger-2026-11.csv`、701 字节。
4. **导入提交 100% 失败（422）** —— 后端预览行状态是 `ok`，前端只认 `importable`，导致 rows 永远为空。前端两处（`import.uvue:140/177`）改为兼容 `ok` / `importable`。
5. **首屏登录卡在「请稍候…」** —— `services/api.uts` 的 `uni.request` 没有 timeout，指向不可达地址时永久挂起、busy 永真。补 `timeout: 15000`。
6. **账单页未登录没有任何引导** —— 只显示「这个月还没有账单」。空态增加「去登录 ›」（`list.goLogin`，5 语言），跳「我的」。
7. **`setNavigationBarColor:fail page not found` 控制台异常** —— `utils/theme.ts` 的 reject 无法被 try/catch 捕获，补 `fail` 回调。
8. **App 端底栏磨砂失效** —— `backdrop-filter` 组合值（含 saturate）在 App 只接受 `none|blur()`，改为纯 `blur(28px)/blur(24px)/blur(20px)`；顺手删掉 App 不支持的 `display: block` 6 处。
9. **Android 编译阻塞** —— `manifest.json` 注释里的 UTF-8 被截断成乱码导致编译失败，用干净 UTF-8 重写。

## 三、契约与自动化

`scripts\check.cmd -Frontend`（全绿）：后端 **275 passed（覆盖率 89.09%）**、前端契约（868 处 `t()` 字面量、102 个错误码各有 `error.<code>`、21 组接口、**24 页齐全**、14 条 CSS 契约 + 8 条交互契约、字号 13 档白名单、包体 mp 733.8KB / web 1017.8KB / app-android 870.8KB、5 语言 216.8KB）、前端单测 81 checks、`All checks passed.`

（上表数字为本报告当时的快照；`check.cmd` 的实际输出以当前仓库为准。）

体检脚本（`_tools/`）：`qa-layout.mjs`（三视口样式体检）、`qa-list` / `qa-stats` / `qa-cal` / `qa-more` 系列（页面功能）、`qa-import*.mjs`（导入链路 + 抓包）、`qa-mine*`（主题/语言）、`qa-del.mjs`（注销账户）、`qa-export*.mjs`（导出下载）。

## 四、遗留

- 微信小程序端需在模拟器/真机复测 toast、长按、导出（H5 的 toast/导出修复是 H5 分支）。
- 切语言时 `syncChrome` 不会重刷导航栏颜色（H5 探针假象，非产品问题；真机由系统处理）。
- HBuilderX 当前 CLI 返回「此功能需要先登录」，`unpackage/dist/build/*` 的 mp-weixin 产物是预览手改版（备份在 `_tools/mp-build-backup`）；登录后需重新发行三端，并 `node scripts/patch-dist.mjs --stamp` 建立指纹基线。

## 五、复现方式

```powershell
# 后端
cd dango-ledger\dango-backend; .venv\Scripts\python.exe run.py       # 0.0.0.0:8000

# H5（推荐用 CLI 起 dev server，热更新）
C:\Software\Code\HBuilderX\cli.exe launch web --project dango-frontend --browser Edge

# 一键体检（后端 + 前端契约）
cd dango-ledger; .\scripts\check.cmd -Frontend
```

![未登录账单页](ui/preview/qa/list-login-hint.png)

## 六、24 页体检结果（2026-12-02，已补齐）

P3 / P0 / P2 的新页面此前只过了静态契约与接口冒烟，HBuilderX 登录后已补跑三端发行 + H5 实机巡检，**24 页全部完成同口径体检**（含 2026-12-02 新增的 AI 记账页）。

| 页面 | 静态契约 | 接口冒烟 | H5 冒烟 | H5 三视口体检 |
| --- | --- | --- | --- | --- |
| `pages/ledgers/ledgers.uvue` | ✅ | ✅ pytest `test_ledgers.py` | ✅ | ✅ |
| `pages/splits/splits.uvue` | ✅ | ✅ pytest `test_splits.py` | ✅ | ✅ |
| `pages/tags/tags.uvue` | ✅ | ✅ pytest `test_tags_quick_notes.py` | ✅ | ✅ |
| `pages/templates/templates.uvue` | ✅ | ✅ pytest `test_p1_features.py` | ✅ | ✅ |
| `pages/debts/debts.uvue` | ✅ | ✅ pytest `test_p1_features.py` | ✅ | ✅ |
| `pages/goals/goals.uvue` | ✅ | ✅ pytest `test_p2_features.py` | ✅ | ✅ |
| `pages/fx/fx.uvue` | ✅ | ✅ pytest `test_p2_features.py` | ✅ | ✅ |
| `pages/notifications/notifications.uvue` | ✅ | ✅ pytest `test_notifications.py` | ✅ | ✅ |

跑法（对发行产物而不是 dev server，更接近线上）：

```text
# 1) 后端
cd dango-backend; .venv\Scripts\python.exe run.py
# 2) 托管 H5 产物
node scripts/serve-dist.mjs                 # http://127.0.0.1:4180
# 3) 巡检
node tests/e2e/h5-smoke.mjs --base http://127.0.0.1:4180 --port 9410
node tests/e2e/h5-layout.mjs --base http://127.0.0.1:4180 --port 9411 --json=<路径> --theme-shots --shots=<目录>
node tests/e2e/h5-offline.mjs --base http://127.0.0.1:4180 --port 9420 --user <账号> --pass <密码>   # 离线快照 12 项
```

结果：

- 冒烟 **24 页全部通过**（无 console 错误、无 `¥NaN` / `undefined` 残留）。
- 离线缓存 **12 项全部通过**（2026-12-02）：断接口后首页 / 报表仍显示离线前的金额与流水条数（实测 ¥206.80 / 3 条），提示条「离线：显示 HH:mm 的缓存」出现，快照落在 `dango.cache.scope.<分区>.*`；恢复网络刷新后提示条消失、数字回到在线值、无 console 错误。
- 三视口体检 **72 条记录**（24 页 × 390×844 / 360×740 / 820×1180）：console 错误 **0**，页面级横向溢出 **0**，坏图 **0**。
- 56 条 `clip` 全部落在装饰层或滚动容器上（42 条无 class 的滚动容器、`hero-home` 团子挂饰、`recent-head` 行高、`asset-hero`、`.month-bar` / `.filter-bar` 横向滚动条），没有正文被裁。AI 页 3 条 `clip` 同属滚动容器（`scrollW` 与容器同宽）。
- 底栏几何 12 条记录（4 个 tab 页 × 3 视口）：`padding-bottom` 全部 ≥ 底栏高度，`splits` 的底部遮挡问题未复现。
- 双主题截图 48 张（24 页 × 深/浅），存放路径由 `--shots` 指定。

体检时发现并修掉的两处工程问题（都不影响用户可见结果）：

1. `scripts/publish.ps1` 统计 app-android 体积时用了 `unpackage/dist/build/app-android`，真实产物在 `unpackage/resources/app-android/__UNI__3556FD4/www`，所以 App 体积一直没被打出来。
2. `tests/e2e/h5-layout.mjs` 的登录判据是「页面出现账号名」，但登录成功后会自动跳回首页，而首页不显示账号名，于是巡检一直在未登录态跑。改成先等密码框消失、再回「我的」确认账号名。

> 注意：`publish.ps1` 是 Windows PowerShell 5.1 按 ANSI 读的脚本，文件必须带 UTF-8 BOM，否则中文提示会变成乱码并直接语法报错（`Unexpected token '褰撳墠鐧诲綍' `）。用编辑器批量改写后记得把 BOM 加回去。
