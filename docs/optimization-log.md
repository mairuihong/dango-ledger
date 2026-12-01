# 体验优化落地记录（①→⑤）

> 对应体检查出的问题清单：首屏串行请求、编辑页无返回拦截、字号 23 档、热区偏小、
> 空态一句话、底栏切页清栈、日历全月重拉、页面外观重复代码。
> 全部改动均已通过 `scripts\check.cmd -Frontend`（后端 208 passed + 前端静态/单测）。

## ① 首屏并行 + 字典缓存

| 项 | 改前 | 改后 |
| --- | --- | --- |
| 首页首屏 | 5 个请求串行（loadAccounts → loadCategories → transactions → overview → budget） | 5 个请求同时发出，`settleAll` 统一收口 |
| 列表页 | reload 2 个 + initPage 2 个串行 | 同上 4 个并发 |
| 统计页 | 4 个串行 | 4 个并发 |
| 日历页 | 2 个串行，其中一个是「整月流水最多 20 页」 | overview + 单日明细两个轻请求 |
| 编辑页初始化 | 4 个串行，其中一次是「搜索整月流水找这一笔」 | 4 个并发 + 单条接口 `GET /api/transactions/detail/{id}` |
| 账户/分类字典 | 每次进页面都重拉 | 账户 30s、分类 120s 内复用；写操作显式 `force=true` 刷新 |

新增 `dango-frontend/utils/async.uts` 的 `settleAll(tasks)`：把已发起的 Promise 顺序 await，
全部等完再抛第一个错误。不用 `Promise.all` —— 它一旦 reject，其余 Promise 的失败会变成
unhandled rejection，日志里全是无关堆栈。

## ② 编辑页可靠性

- **返回拦截**：`onBackPress` + 表单指纹比对，有改动时弹「放弃这笔记录？」。指纹覆盖类型/金额/分类/账户/日期/备注/标签/币种/汇率/附件数。
- **只读字段说明**：编辑已有流水时类型与账户锁定，页面顶部加一行 🔒 说明，避免用户反复点三段选择器没反应。
- **保存后省请求**：只有「保存并继续记下一笔」才刷新账户与常用备注；直接返回时由列表页 `onPageShow` 重建。
- **单条流水接口**：`GET /api/transactions/detail/{transaction_id}`，附带 tags，404/跨用户/墓碑统一 `transaction.not_found`。4 个用例覆盖（`dango-backend/tests/test_transaction_detail.py`）。

## ③ 视觉一致性

- **字号收敛**：23 档 → 13 档（20/22/24/26/28/30/32/36/40/44/56/60/76rpx），替换 61 处。检查脚本锁死白名单，新写 25rpx 之类会直接 FAIL。
- **热区**：首页「全部 ›」、列表页筛选开关、月栏左右箭头、日历胶囊全部改到 ≥88rpx 命中区，视觉尺寸不变。
- **hero 修饰类**：首页不再复制并覆盖 `.hero`/`.hero-num` 全局类，改成 `.hero-home`/`.hero-num-home` 只写差异（背景色、padding、右内边距）。
- **空态组件**：新增 `components/EmptyState.uvue`，16 个页面 20 处「一行灰字」换成带图标 + 标题 + 提示的空态块。
- **小程序降级**：`#ifdef MP-WEIXIN` 关掉底栏 `backdrop-filter` 并换实色背景 —— 微信小程序对磨砂支持不稳，不降级会发灰发糊。

## ④ 交互路径

- **账单行显式操作**：列表行尾加 `⋯`，点开是「编辑 / 删除」。桌面 H5 上长按不触发，之前只能靠 swipe/长按，等于没有删除入口。
- **tab 切页**：`uni.reLaunch`（清空整个页面栈）→ `uni.redirectTo`。真正「免重建」要 `switchTab`，但那需要在 `pages.json` 配原生 tabBar，会与自定义底栏叠成两条，留待真机确认。
- **日历按日拉取**：热力仍用 `overview.daily`（后端已按月聚合），选中某天才请求那一天的流水。原来每次切月都要循环拉整月流水（最多 20 次请求）。
- **store 局部 patch**：编辑/删除流水后只就地替换或移除当前列表里的那一条，不再整页重拉。新增流水刻意不做本地插入 —— 新流水可能落在别的月份或筛选条件下，插错位置比多一次重拉更糟。

## ⑤ 结构收敛

- **`utils/chrome.ts` 的 `useChrome(titleKey)`**：20 个页面原来各写一遍 `refreshTheme()` + `uni.setNavigationBarTitle(...)`，现在一行搞定。工具里不注册生命周期 —— 同一页面注册多个 `onPageShow` 在三端行为不一致，调用点必须留在页面自己的 `onPageShow` 里。「我的」页标题随登录态变化，保留自己的 `syncChrome()`。
- **附件条组件化**：`components/ReceiptBlock.uvue`，编辑页少 90 行（模板 15 行 + 样式 9 块）；上传与删除仍在页面里做（要拿 savedId 与 9 张上限）。
- **检查脚本新增 6 条交互契约**：
  1. 每个页面挂 `themeClass`（漏一页切主题就露旧配色）
  2. 字号只用 13 档白名单
  3. 四个 tab 页开 `enablePullDownRefresh`
  4. 编辑页必须有 `onBackPress`
  5. 空态统一用 `<empty-state>`，页面里不许再手写 `class="empty"`
  6. 页面外观走 `useChrome`，禁止再裸调 `setNavigationBarTitle`

## 未做 / 待真机确认

| 项 | 原因 |
| --- | --- |
| 底栏改 `switchTab` | 需要在 `pages.json` 配原生 tabBar；自定义底栏会与原生底栏叠成两条。必须真机确认后再切。 |
| i18n 语言包分包/懒加载 | 小程序对变量路径的动态 `import()` 支持有限，要显式分支 + 分包配置；当前 mp 主包 929.6KB / 2048KB，5 语言合计 183KB，包体不紧张，收益不抵改坏风险。 |
| 编辑页进一步拆组件 | 剩余是金额键盘 + 分类九宫格，状态与页面耦合（ref 数组 v-model 在 UTS 不可靠），拆出去收益低于回归风险。 |
| 三端编译 + H5 运行时回归 | HBuilderX CLI 返回「此功能需要先登录」，本地无法发行。登录后执行：`cli.exe publish web --project <abs>` → `node scripts/patch-dist.mjs --stamp` → `node _tools\h5-i18n-verify.mjs`。 |

## 验证

```powershell
cd dango-ledger
.\scripts\check.cmd -Frontend      # 后端 208 passed + 前端静态 6 组契约 + 71 单测
.\dango-backend\.venv\Scripts\python.exe -m pytest -q   # 208 passed
```