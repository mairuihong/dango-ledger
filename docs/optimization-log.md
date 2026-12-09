# 体验优化落地记录（①→⑪）

> 对应体检查出的问题清单：首屏串行请求、编辑页无返回拦截、字号 23 档、热区偏小、
> 空态一句话、底栏切页清栈、日历全月重拉、页面外观重复代码。
> 之后又做了一轮「能优化的地方」体检（通知闭环、重复代码、覆盖率、工程配套），记为 ⑥；
> HBuilderX 登录后补齐三端发行与 23 页 e2e 实跑，记为 ⑦；
> 之后按「能优化的地方 / 能加的功能」清单做了 P0→P2 稳定化，记为 ⑧；邀请码下线换「按用户名加人」记为 ⑨；首页 / 报表整屏离线快照记为 ⑩；AI 记账与模型配置记为 ⑪。全部改动均已通过 `scripts\check.cmd -Frontend`（后端 275 passed、覆盖率 89.09% + 前端静态/单测）。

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
  7. （2026-12-01 补）`tests/e2e` 的冒烟与布局清单必须覆盖 `pages.json` 的全部页面，新增页面忘了加进 e2e 会直接报错，不再静默漏检

## ⑥ 通知闭环与工程收尾（2026-12-01 第二轮）

体检发现的最严重问题：**通知只有写没有读** —— `notifications` 表与 `push_notification` 存在，唯一调用点是 AA 结清，且没有任何读接口与页面。

| 项 | 改前 | 改后 |
| --- | --- | --- |
| 通知读接口 | 无 | `GET /api/notifications`（`unread_only` + 分页）、`/unread`、`POST /read-all`、`POST /{id}/read`、`DELETE /{id}` |
| 通知触发点 | 1 处（AA 结清） | 5 处：预算超支、债务逾期、目标达成、成员加入、AA 结清 |
| 前端入口 | 无 | `pages/notifications/notifications.uvue` + 「我的」未读角标 |
| 流水行 | 首页 / 账单 / 日历各抄一份（模板 + 样式 + 6 个函数） | `components/TransactionRow.uvue` 一处 |
| 重复样式 | `.field-input` 4 份、`.form-btn` 4 份、`.link` 6 份 | 提升到 `App.uvue` 全局，删 12 份副本 |
| 断网横幅 | 6 / 23 页 | 22 / 23 页 |
| 账单续页 | 只能点「加载更多」 | `onReachBottom` 触底自动续页 |
| 死文案 | 15 个 key 无人引用 | 删除，并加「反向未引用」检查 |
| 覆盖率 | 89% 但无门禁 | `pytest-cov` + `fail_under = 87`，本地与 CI 都跑 |
| 接口契约 | 前端手写映射，改接口无人知 | `docs/openapi.json` 快照 + `test_openapi_snapshot.py` 守卫 |
| 工程配套 | 无 LICENSE / SECURITY，容器 root，8 张表缺账本索引 | MIT + SECURITY.md + 非 root(10001) + 8 条 `(ledger_id, ...)` 索引 |

同时修掉一个真实 flaky：快捷备注列表 `ORDER BY ... updated_at DESC, rowid ASC` 的兜底方向与主排序相反，同一秒内新增两条会「旧的在前面」，跨秒则相反，测试随之漂移；改成 `rowid DESC` 并调整断言。

## ⑦ 三端发行 + 23 页 e2e 实跑（2026-12-01）

HBuilderX 登录后补上最后一块验证盲区：不再只用静态契约「假设」页面能跑。

| 项 | 结果 |
| --- | --- |
| 发行 | web **993.1 KB** / mp-weixin **710.7 KB** / app-android（wgt 资源）**838.3 KB**，均在预算内 |
| 冒烟 h5-smoke.mjs | **23 页全部通过**，无 console 错误、无 ¥NaN / undefined 残留 |
| 体检 h5-layout.mjs | **66 条记录**（23 页 × 390×844 / 360×740 / 820×1180）：console 错误 0、横向溢出 0、坏图 0 |
| 裁剪项 | 50 条全部是装饰层或滚动容器（hero-home 团子挂饰、recent-head 行高、.month-bar / .filter-bar 横向滚动条），无正文被裁 |
| 底栏几何 | 4 个 tab 页 × 3 视口共 12 条，padding-bottom 全部 ≥ 底栏高度，splits 底部遮挡未复现 |
| 双主题截图 | 44 张（23 页 × 深/浅） |

顺带修掉两处「验证工具本身」的问题：

- `scripts/publish.ps1` 统计 App 体积的路径写成了 `unpackage/dist/build/app-android`，真实产物在 `unpackage/resources/app-android/__UNI__3556FD4/www`，导致 App 体积长期没被打出来。
- `tests/e2e/h5-layout.mjs` 的登录判据是「密码框消失 + 当前页出现账号名」，但登录成功会自动跳回首页，而首页不显示账号名 → 整轮体检都在未登录态跑。改成先等密码框消失，再回「我的」确认账号名。
- 新增 `scripts/serve-dist.mjs`，把 H5 产物当静态站点托管（默认 4180），e2e 可以直接对着**发行产物**跑，比 dev server 更接近线上。

**坑**：`publish.ps1` / `check.ps1` 这类被 `powershell.exe`（5.1）执行的脚本按 ANSI 读文件，必须带 UTF-8 BOM；用工具批量改写后 BOM 会掉，症状是中文提示变乱码 + `Unexpected token` 语法错误（`publish.ps1` 已修回）。

## ⑧ 稳定化与体验补强（P0→P2，2026-12-02）

第二轮体检给出「主路径缺陷 / 协作能力 / 数据安全」三类问题，按 P0→P1→P2 全部落地。
全部改动通过 `scripts\check.cmd -Frontend`：**262 passed、覆盖率 89.43%（门槛 87%）**、936 key × 5 语言、23 页、81 项前端单测。

| 档 | 项 | 落地 |
| --- | --- | --- |
| P0 | 编辑不能改账户 / 类型 / 币种 | `PATCH /api/transactions/{id}` 扩字段：换账户先冲回旧账户再记新账户；支出↔收入切换时旧分类 kind 不匹配则清空；外币要求 `original_amount + rate` 并重算金额；转账仍锁账户与币种。前端编辑页只在转账时显示 🔒 |
| P0 | 两台设备互相覆盖 | `expected_updated_at` 乐观锁，冲突返回 409 `transaction.version_conflict` 并回带最新 `updated_at` |
| P0 | 常用备注只能增删 | 新增 `PUT /api/quick-notes/{id}`，重名 409；编辑页长按菜单「置顶 / 重命名 / 删除」原地改名 |
| P0 | 通知点了没反应 | 按 `kind` 深链到预算 / 债务 / 目标 / 账本 / 账户 / 分账；长按切换已读；`stores/notify.uts` 60s 节流拉未读数，底栏「我的」红点 |
| P0 | 没有「再来一笔」 | 账单行长按菜单加「复制一笔」，编辑页 `?from=<id>` 抄类型/金额/分类/账户/备注/标签/币种，日期取今天 |
| P1 | 重启就要重新登录 | `utils/session.uts` 持久化 token / 过期时间 / 当前账本；`App.uvue` 启动 `auth.restore()` 后调 `/api/auth/me` 校验，失配自动登出 |
| P1 | 邀请码发出去就找不回 | 曾加过列表与撤销，随后按需求整体下线邀请码：改成 `POST /api/ledgers/{id}/members` 按用户名直接添加（见 ⑨） |
| P1 | member 能删改一切 | 新增 `viewer` 只读角色；`deps.get_ledger_id` 读角色，写方法直接 403 `ledger.read_only`；新增改角色接口，admin 只能给 member/viewer |
| P1 | 出了问题查不到人 | `audit_logs` 表（迁移 26）+ `app/audit.py`，记邀请、成员、账本、流水删除与批量操作；`GET /api/ledgers/{id}/audit` 分页查询，前端新增「操作记录」页，保留 90 天 |
| P1 | 一条条删太慢 | `batch-delete` / `batch-category`（≤200 条，逐条失败只跳过）；账单页长按进多选，底部浮动条批量改分类 / 删除 |
| P1 | 数据只靠手动备份 | 小时级维护循环：每天备份一次（保留 7 份 + integrity_check）、清理 30 天前的回收站数据（转账配对一起删，仍被引用的账户/分类跳过） |
| P2 | 信用卡到期没提醒 | `credit.due` 通知，到期前 3 天推一次，按「卡 + 到期日」去重，带卡名 / 剩余天数 / 欠款 |
| P2 | 列表排序走临时 B 树 | 新增 `idx_transactions_ledger_order (ledger_id, occurred_at DESC, created_at DESC, id DESC) WHERE deleted_at IS NULL`；`ORDER BY ... rowid DESC` 改 `id DESC`，`test_query_plan.py` 断言计划里没有 `TEMP B-TREE` |
| P2 | 导出的 JSON 导不回来 | 导入支持 `.json`：指纹 + 内容双去重，分类按名字 / `i18n_key`、账户按名字反查，转账行跳过并标注 |
| P2 | 地铁里打开一片空白 | `utils/offline.uts` 按账本缓存月度第一页，断网回填并标注「离线：显示 HH:mm 的缓存」；首页 / 报表的整屏快照见 ⑩ |
| P2 | 统计看不出趋势 | overview 加 `savings_rate` / `previous` / `expense_change` / `income_change` / `forecast_expense`；报表页加洞察卡（较上月、储蓄率、预计本月） |

顺带修掉的真 bug：

- `imports.py` 的 commit 把 `user_id` 写成 `ledger_id`，在共享账本里撞 `FOREIGN KEY constraint failed`；改为写当前用户 id。
- `maintenance_loop` 用 `suppress(CancelledError)` 包 `sleep`，取消被吞后 `while True` 继续跑，`TestClient` 退出时挂死在 `await task`；改为让异常冒出去。
- `list_members` 要求 `member` 角色，导致 viewer 看不到成员名单（自己所在账本却 403）；降到 `viewer`。

## ⑨ 邀请码下线：改为按用户名直接添加成员

需求（m14985）：不要邀请码功能。邀请码的价值是「对方自己不一定是你的好友、也能凭码加入」，代价是生成 / 复制 / 过期 / 撤销四段流程，以及「码泄露谁都能进」的隐患。改为管理员直接输入对方**注册用户名**加人：少三步操作，且加人动作本身留审计。

| 侧 | 改动 |
| --- | --- |
| 后端 | 删 `POST /api/ledgers/{id}/invites`、`GET .../invites`、`DELETE .../invites/{code}`、`POST /api/ledgers/join`；新增 `POST /api/ledgers/{id}/members`（body `{username, role}`，201）。`role` 只接受 admin / member / viewer，且非 owner 不能任命 admin（403 `ledger.forbidden`） |
| 后端 | 错误码：`ledger.user_not_found`（用户名不存在，含已注销账号）、`ledger.member_exists`（自己或已在账本内）、`ledger.member_limit`（20 人）；删除 `ledger.invite_invalid` / `invite_used` / `invite_expired` |
| 后端 | 新增成员推 `notifications`（`kind=ledger.added`，payload 带 `ledger_id` / `ledger` / `member_id` / `name` / `role`），审计 `action=member.add`；软删过的成员再加回来复用同一行并刷新角色与 `joined_at` |
| 前端 | `pages/ledgers` 删「生成邀请码」「加入账本」两张卡片与邀请码列表，换成「添加成员」：一个用户名输入框 + 「加入账本」按钮 + 一行说明（默认成员，点成员可改角色），仅 owner/admin 可见 |
| 前端 | 通知中心 `kind=ledger.added` 深链到账本页；操作记录页识别 `member.add` |
| i18n | 5 语言各删 15 个 `ledgers.invite*` / `join*` / `needCode` 键，新增 `addMember` / `addMemberPlaceholder` / `addMemberAction` / `addMemberHint` / `addMemberDone`；`error.ledger` 换 2 个码；`audit.memberAdd`；`notify.kinds.added` |

保留：`ledger_invites` 表与历史行不删（迁移 25 建的），`GET /api/ledgers/{id}/audit` 里历史的 `invite.create` / `invite.revoke` 仍能正常渲染，只是不再产生新行。

测试：新增 `tests/test_ledger_members.py`（4 例，覆盖加 viewer 后只读 403、404/409 三种拒绝、admin 不能任命 admin、移除再加复用同一行）；`test_ledgers.py` / `test_ledger_roles.py` / `test_splits.py` / `test_notifications.py` 里的邀请码链路全部改成 POST `/members`，`test_ledger_invites.py` 删除。

## ⑩ 首页 / 报表整屏离线快照

只给账单页做离线缓存，断网时点首页还是白屏 —— 那是打开 App 的第一屏。这一轮把离线只读从「一个列表」扩到「一屏数据」，仍是只读、仍不落业务数据。

| 侧 | 改动 |
| --- | --- |
| 缓存层 | `utils/offline.uts` 增加页面快照 API：`saveScope(scope, payload)` / `readScope(scope)` / `clearScope(scope)`，统一写 `{at, data}`；`cacheClock(at)` 出 `HH:mm` |
| 缓存分区 | 新增 `partition()`：优先当前账本 id；没手动切过账本时 `getCurrentLedgerId()` 是空串，退回会话用户名（`u:<username>`），都取不到时 `anon`。否则同一台设备换账号会读到上一个人的缓存 |
| store | `stores/ledger.uts` 加 `hydrateDicts(categories, accounts, balance)`、`stores/stats.uts` 加 `hydrate(overview, incomeItems, incomeTotal)`、`stores/budget.uts` 加 `hydrate(cents)`（只恢复金额，不覆盖月份） |
| 首页 | 加载成功后把 `{transactions, total, overview, budget, categories, accounts, balance}` 存成 scope `home`；失败分支先尝试还原快照，还原成功就显示「离线：显示 HH:mm 的缓存」而不是弹错误 |
| 报表 | 同上，scope 是 `stats.<month>`，按月隔离；维度排行不进缓存（多接口、体积大、价值低），离线时不叠错误 toast |
| i18n | 新增 `common.offlineCache`（5 语言），复用账单页的措辞 |

验证：新增 `tests/e2e/h5-offline.mjs`（CDP），在线取值 → `Network.setBlockedURLs(['*/api/*'])` 断接口 → 切页再回来触发 `onPageShow` → 断言提示条出现、金额/流水条数与离线前一致（实测 ¥206.80 / 3 条）→ 解除拦截并刷新，断言回到在线态且无 console 错误，12/12 通过。前端单测同步扩到 **81 项**（新增「未切账本按用户名分区」「换账号读不到别人的快照」「没有用户名时退回 anon」）。

## ⑪ AI 记账 + 模型配置（2026-12-02）

需求（m15440）：加 AI 记账，同时要能配置 AI 模型。设计红线是「AI 只产草稿」——识别结果回填表单，用户点保存才写库，所以模型出错、超配额、回了个畸形 JSON 都不会污染账本。

| 侧 | 改动 |
| --- | --- |
| 模型客户端 | 新增 `app/ai/provider.py`：OpenAI 兼容 `chat/completions`（`httpx.AsyncClient`，超时走配置），强制 `response_format=json_object`，上游不支持 400 时自动去掉该字段重试；`_extract_json` 兜住带代码块的回答 |
| 配置存储 | 新增 `ai_settings`（每用户 base_url / model / api_key / daily_quota / enabled）与 `ai_usage`（每人每日计数）两张表（迁移 27）；`resolve()` 的优先级是「用户密钥 > 服务端 `DANGO_AI_API_KEY`」，用户没填地址 / 模型时回落到服务端值 |
| 接口 | `app/routers/ai.py` 六个：`GET /status`、`GET|PUT /settings`（增量保存，密钥只回掩码 `••••1234`，`clear_key` 显式清除）、`POST /test` 连通测试、`POST /text`、`POST /receipt`（multipart，JPEG/PNG/WebP ≤ 配置上限）、`POST /suggest-category` |
| 草稿归一化 | `app/ai/draft.py`：提示词用 `<today>/<categories>/<accounts>` 占位符 + `str.replace`（`str.format` 会因 JSON 示例的大括号炸 `KeyError`）；金额去 `¥/元/,` 转整数分，日期非法回落今天，分类按 name 或 `i18n_key`、账户按名字反查 id，`amount<=0` 丢弃，最多 10 条 |
| 配额 | 每用户每日 30 次（`DANGO_AI_DAILY_QUOTA`，0 不限）；超限 429 `ai.quota_exceeded`；识别为空返回 422 `ai.nothing_found` 且不扣次数（不给「白问一次」计费） |
| 前端 | 新增 `pages/ai/ai`（状态卡 + 预设 OpenAI / 通义千问 / 豆包 / DeepSeek + 表单 + 连通测试 + 当日用量 + 隐私说明）；编辑页新增「一句话 / 拍照记账」卡片，识别后回填金额 / 分类 / 备注 / 账户 / 日期并提示「请核对」，落库带 `source='ai'`；「我的」新增入口 |
| 隐私 | 图片只在内存中转给模型，不落盘、不进 `receipts` 表；日志只记上游状态码，不记密钥与 base64 |
| i18n | 新增 `ai.*` 45 key、`error.ai.*` 9 个、`nav.ai`、`mine.ai`/`mine.aiTip`，5 语言共 **993 key**；ja 加完 48.3KB，单语言预算由 48KB 调到 50KB |

顺带值得记的坑：

- `scripts/check-frontend.mjs` 的正则会把 `.uvue` 里的 `api.openai.com` 当成「调用不存在的接口」→ 供应商列表外移到 `utils/ai-presets.uts`。
- UTS 里对 `null` 字段直接 cast 会报错：草稿回填先判 `== null` 再取类型。
- e2e 的 AI 页断言要挑登录后仍在的文案（`loginOnly: ['模型配置']`），否则未登录快照里出现「配置」二字也算过。

验证：`tests/test_ai.py` 13 例（配置往返 / 掩码 / 文字与图片草稿 / 配额 429 / 空结果不扣次数 / 上游异常透传 / `_extract_json` / 本地分类建议）；H5 冒烟 24 页全过，AI 页与编辑页卡片文案实测；三视口 72 条记录，AI 页无横向溢出、无 console 错误。三端发行 web **1017.8KB** / mp-weixin **733.8KB** / app-android **870.8KB**。

## 未做 / 待真机确认

| 项 | 原因 |
| --- | --- |
| 底栏改 `switchTab` | 需要在 `pages.json` 配原生 tabBar；自定义底栏会与原生底栏叠成两条。必须真机确认后再切。 |
| i18n 语言包分包/懒加载 | 小程序对变量路径的动态 `import()` 支持有限，要显式分支 + 分包配置；当前 mp 发行包 733.8KB / 2048KB，5 语言合计 216.8KB，包体不紧张，收益不抵改坏风险。 |
| 微信小程序真机/开发者工具联调 | 发行包能出，但仓库里 `mp-weixin.appid` 是空串，微信开发者工具会提示「不存在此 AppID」。填自己的 AppID 后才能预览与上传。 |
| 月报分享图 / PWA | 需要 canvas 绘分享图与 SW 缓存策略，属独立排期项，未纳入本轮。 |
| 编辑页进一步拆组件 | 剩余是金额键盘 + 分类九宫格，状态与页面耦合（ref 数组 v-model 在 UTS 不可靠），拆出去收益低于回归风险。 |

## 验证

```powershell
cd dango-ledger
.\scripts\check.cmd -Frontend      # 后端 275 passed（覆盖率 89.09%）+ 前端静态 8 条交互契约 + 81 单测
node tests\e2e\h5-smoke.mjs --base http://127.0.0.1:4180 --port 9410     # 冒烟 24 页
node tests\e2e\h5-layout.mjs --base http://127.0.0.1:4180 --port 9411    # 三视口 72 条记录
node tests\e2e\h5-offline.mjs --base http://127.0.0.1:4180 --port 9420   # 离线快照 12 项
.\dango-backend\.venv\Scripts\python.exe -m pytest -q --cov=app   # 275 passed，门槛 87%
```