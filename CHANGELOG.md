# 更新日志

记录用户可感知的变化与工程约定变化。版本号 `1.0.0` 起算；日期为本地日期。
“当前值”以仓库实际代码为准（页面 24 / 前端接口组 21 / 后端路由模块 22 / 表 23 张 / 5 语言 993 key / pytest 275 / 覆盖率 89.09%）。

## [Unreleased] 2026-12-02

### 稳定化与体验补强（P0→P2，详见 [docs/optimization-log.md](docs/optimization-log.md) ⑧）

- **编辑流水解禁**：`PATCH /api/transactions/{id}` 支持改账户、改类型（支出↔收入）、改币种并重算折算金额；转账仍锁账户与币种（`transaction.transfer_edit_unsupported`）。前端编辑页不再一律 🔒，只在转账时提示。
- **乐观锁**：`expected_updated_at` 传入后与库内 `updated_at` 比对，不一致返回 409 `transaction.version_conflict` 并回带最新值，避免两台设备互相覆盖。
- **常用备注可改名**：新增 `PUT /api/quick-notes/{id}`，重名 409 `quick_note.duplicate`；编辑页长按菜单「置顶 / 重命名 / 删除」，原地变输入框提交。
- **复制上一笔**：账单行长按菜单加「复制一笔」，编辑页 `?from=<id>` 抄类型/金额/分类/账户/备注/标签/币种，日期仍取今天。
- **通知深链 + 角标**：点击通知按 `kind` 跳到目标页（预算 / 债务 / 目标 / 账本 / 账户 / 分账），长按切换已读；新增 `stores/notify.uts` 60s 节流拉未读数，底栏「我的」显示红点。
- **记住登录**：新增 `utils/session.uts` 持久化 token / 过期时间 / 当前账本，`App.uvue` 启动即 `auth.restore()` 并用 `/api/auth/me` 校验；退出登录与全端登出会清本地会话。
- **按用户名添加成员（替代邀请码）**：新增 `POST /api/ledgers/{id}/members`，管理员填对方用户名即可把人拉进账本，无需邀请码、无需对方确认；重复添加 409 `ledger.member_exists`，查无此人 404 `ledger.user_not_found`，被加入方收到 `ledger.added` 通知。原 `GET/DELETE .../invites`、`POST /api/ledgers/join` 一并下线，`ledger_invites` 表保留为历史数据不再写入；审计动作改为 `member.add`。
- **只读成员**：角色新增 `viewer`（`ROLE_RANK` 0），`deps.get_ledger_id` 对写方法直接 403 `ledger.read_only`；新增 `PUT /api/ledgers/{id}/members/{member_id}` 调整角色，admin 只能给 member/viewer、不能动 owner。
- **操作审计**：新增 `audit_logs` 表（迁移 26）与 `app/audit.py`，记录邀请创建/撤销、成员加入/移除/退出/改角色、账本改名/改图标/删除、流水删除与批量操作；`GET /api/ledgers/{id}/audit`（admin 起，90 天保留），前端新增「操作记录」页。
- **批量操作**：新增 `POST /api/transactions/batch-delete` 与 `/batch-category`（单次 ≤200 条，逐条失败只跳过并回报条数）；账单页长按进多选，底部浮动条改分类 / 删除。
- **每日备份 + 回收站清理**：`app/maintenance.py` 小时级维护循环，按 UTC 日期每天备份一次（默认保留 7 份、`PRAGMA integrity_check` 不过则放弃）、清理超过 30 天的回收站数据（转账配对一起删，仍被在线流水引用的账户/分类跳过）。
- **信用卡还款提醒**：`credit.due` 通知，到期前 3 天推一次（按卡 + 到期日去重），文案带卡名 / 剩余天数 / 欠款金额。
- **列表排序索引**：新增 `idx_transactions_ledger_order (ledger_id, occurred_at DESC, created_at DESC, id DESC) WHERE deleted_at IS NULL`，列表排序不再 `USE TEMP B-TREE`；两处 `ORDER BY ... rowid DESC` 改为 `id DESC`（`test_query_plan.py` 守住计划）。
- **JSON 快照回灌**：导入支持 `.json` 导出文件（`app/json_import.py`），按指纹 + 「类型/金额/日期/备注」内容双重去重，分类按名字或 `i18n_key` 反查、账户按名字反查；转账行跳过并标注原因。
- **邀请码整体下线**：按需求移除邀请码生成 / 列表 / 撤销 / 按码加入四条接口与全部前端入口，「加入账本」卡片由「添加成员（用户名）」取代。
- **离线只读缓存**：`utils/offline.uts` 按账本缓存「月度第一页 + 无筛选」列表，断网时回填并显示「离线：显示 HH:mm 的缓存」。
- **首页 / 报表整屏离线快照**：同一份缓存增加页面快照 API（`saveScope` / `readScope` / `clearScope`），首页存 `home`、报表按月存 `stats.<month>`，断网时整屏回填而不是白屏；缓存分区在没切过账本时退回会话用户名（`u:<username>`），同设备换账号不会读到上一个人的缓存。新增 `tests/e2e/h5-offline.mjs`（12 项）与 3 项缓存分区单测。
- **统计环比**：`GET /api/stats/overview` 新增 `savings_rate` / `previous` / `expense_change` / `income_change` / `forecast_expense` / `elapsed_days` / `days_in_month`；报表页新增洞察卡（较上月、储蓄率、预计本月支出）。

### AI 记账与模型配置

- **一句话 / 拍照生成草稿**：新增 `POST /api/ai/text`（一句话）与 `POST /api/ai/receipt`（小票图片，multipart），走 OpenAI 兼容 `chat/completions`，返回最多 10 条结构化草稿（类型 / 金额 / 日期 / 备注 / 分类 / 账户 / 置信度），分类按名字或 `i18n_key`、账户按名字反查 id，金额转整数分。**草稿只回填编辑页表单，不写 `transactions`**，用户点保存才入账，落库时 `source='ai'`。
- **模型配置**：新增 `ai_settings`（每用户 base_url / model / api_key / daily_quota / enabled）与 `ai_usage`（每人每日计数）两张表（迁移 27）；`GET|PUT /api/ai/settings`（增量保存，密钥只回掩码 `••••1234`，`clear_key` 显式清除）、`GET /api/ai/status`、`POST /api/ai/test` 连通测试。服务端可用 `DANGO_AI*` 统一提供模型，用户自填则优先。
- **配额**：每用户每日默认 30 次（`DANGO_AI_DAILY_QUOTA`，`0` 不限），超限 429 `ai.quota_exceeded`（带 `limit` / `used`）；识别不到内容 422 `ai.nothing_found` 且不扣次数。
- **本地分类建议**：`POST /api/ai/suggest-category` 只扫最近 400 条带备注流水做备注→分类统计，不调模型、不耗配额，编辑页手输备注时可用。
- **隐私**：图片只在内存里转给模型，不写磁盘、不进 `receipts` 表；日志不记密钥与 base64；错误码 `ai.*` 9 个（disabled / not_configured / quota_exceeded / upstream_failed / timeout / bad_response / image_unsupported / image_too_large / nothing_found）。
- **前端**：新增「AI 记账」页（`pages/ai/ai`：预设 OpenAI / 通义千问 / 豆包 / DeepSeek、开关、地址、模型、密钥、每日次数、连通测试、当日用量、隐私说明），编辑页新增「一句话 / 拍照记账」卡片（识别结果回填并提示「请核对」，「再记一笔」会清掉 AI 标记）；「我的」新增入口。i18n 新增 `ai.*` 45 key 与 `error.ai.*` 9 个（5 语言共 993 key），单语言语言包预算由 48KB 调到 50KB（ja 48.3KB）。

## [Unreleased] 2026-12-01

### 多账本与协作（P3）

- **多账本**：新增 `ledgers` / `ledger_members` / `ledger_invites` 三张表，12 张业务表统一加 `ledger_id`；默认账本 id 复用 `user_id`，老数据零迁移。请求头 `X-Ledger-Id` 决定当前账本，缺省回落默认账本。
- **成员与邀请**：账本列表 / 新建 / 改名（PUT 与 PATCH 双入口，微信 `wx.request` 不支持 PATCH）/ 删除、成员列表、邀请码（8 位 hex、7 天有效）、按码加入、移除成员。限额：20 个账本、20 名成员；默认账本不可删、所有者不可退出、最后一名成员不可移除。
- **AA 分账**：新增 `transaction_splits` 表与 `/api/splits` 一组接口（列表 / 汇总 / 单笔读写 / 结清 / 删除）。只有支出可拆，参与方合计必须等于流水金额，已结清锁定，参与方按 casefold 去重且必须是账本成员；删流水级联软删，回收站还原一并恢复；结清时写入 `notifications`（`kind=split.settled`）。

### 记账与资产扩展（P3）

- **模板**：常用一笔存成模板，一键套用（名称唯一、条数限额）。
- **债务**：借入 / 借出、分期结清、超还校验、本金下限。
- **目标**：储蓄目标与存入记录，进度按存入累计。
- **外币**：`fx_rates` 表维护汇率，基准币种锁定，记账时按汇率折算，非法币种码拒绝。
- **通知落库**：`notifications` 表与推送入口（`app/notify.py`），账单相关事件写库，供前端读取（读接口见下方「通知中心」）。
- **快捷备注**：置顶、条数上限、软删。
- 前端新增 7 个页面：`ledgers` `splits` `tags` `templates` `debts` `goals` `fx`；`stores/books.uts` 管理账本切换，`services/api.uts` 统一注入 `X-Ledger-Id`。

### 通知中心（P0 收口）

- **后端**：新增 `routers/notifications.py`：列表（`unread_only`、分页、返 `total/unread/has_more`）、未读数、全部已读、单条切换已读、软删；错误码 `notification.not_found`。每人最多保留最近 300 条，超出按时间软删。
- **触发点补全**：预算超支（`budget.over`，带 limit/spent）、债务逾期（`debt.overdue`，打开债务列表时惰性生成、按 `债务+到期日` 去重）、目标达成（`goal.achieved`）、成员加入账本（`ledger.member_joined`）、AA 结清（`split.settled`）。
- **前端**：新增 `pages/notifications/notifications.uvue`（未读角标、只看未读、全部已读、点击切换已读、删除、加载更多）；「我的」页新增消息入口与未读角标；标题与正文按 `kind` + `payload` 本地化，金额走 `formatCents`。
- i18n 新增 `notify.*` 段与 `error.notification.not_found`（5 语言同步），e2e 与契约 ⑦ 同步到 23 页。

### 体验优化批次（①→⑤，详见 [docs/optimization-log.md](docs/optimization-log.md)）

- **① 首屏并行**：首页 5 个请求、账单 4 个、报表 4 个、日历 2 个、编辑页 4 个全部改为并发，新增 `utils/async.uts` 的 `settleAll()`（全部等完再抛第一个错误，避免 unhandled rejection）；账户字典 30s、分类字典 120s 内复用。
- **② 编辑页可靠性**：`onBackPress` + 表单指纹拦截误退；编辑已有流水时类型与账户锁定并给出 🔒 说明；新增 `GET /api/transactions/detail/{id}`，编辑页不再「搜索整月流水找这一笔」。
- **③ 视觉一致性**：字号 23 档收敛为 13 档（20/22/24/26/28/30/32/36/40/44/56/60/76rpx）并由检查脚本白名单锁死；首页「全部 ›」、筛选开关、月箭头、日历胶囊热区统一 ≥88rpx；新增 `components/EmptyState.uvue` 替换 20 处「一行灰字」空态；小程序 `#ifdef MP-WEIXIN` 关掉底栏 `backdrop-filter` 换实色背景。
- **④ 交互路径**：账单行尾加 `⋯`（编辑 / 删除），桌面 H5 不再只能靠长按；tab 切换由 `uni.reLaunch`（清空页面栈）改为 `uni.redirectTo`；日历改为「overview 聚合 + 选中日单次请求」，不再循环拉整月流水；编辑 / 删除后 store 就地 patch。
- **⑤ 结构收敛**：新增 `utils/chrome.ts` 的 `useChrome(titleKey)`（主题刷新 + 本地化标题）、`components/ReceiptBlock.uvue`（编辑页少 90 行）；`check-frontend.mjs` 新增 6 条交互契约（themeClass、字号白名单、tab 页下拉刷新、编辑页 `onBackPress`、空态统一组件、页面外观走 `useChrome`）。
- **e2e 覆盖补齐（2026-12-01）**：`tests/e2e` 的冒烟与布局清单从 14 页扩到 **21 页**（后又补 `notifications` 到 23 页）（补 `ledgers` / `splits` / `tags` / `templates` / `debts` / `goals` / `fx`）；`check-frontend.mjs` 加第 7 条交互契约，把 `pages.json` 与两份 e2e 清单做差集，新增页面漏登记直接 FAIL。
- 四个 tab 页开启 `enablePullDownRefresh`；空态全部组件化。

### 修复

- `/api/auth/refresh` 改为宽限期续期：`decode_access_token_allow_expired` + `token_expires_at`，`DANGO_REFRESH_GRACE_MINUTES`（默认 1440）内仍可换新令牌，过期不再是「直接重登」。
- 前端 401 重放加幂等守卫：只有 `GET` 或带 `client_request_id` 的写请求才自动重放，避免重复记账。
- `i18n/index.ts` 的 `ensureLocale()` 补 `.catch()`，动态语言包加载失败不再产生未处理拒绝。
- 快捷备注列表排序兜底改为 `rowid DESC`（与 `updated_at DESC` 同向），修掉同一秒内新增两条时顺序漂移导致的偶发测试失败。
- 流水行抽成 `components/TransactionRow.uvue`，首页 / 账单 / 日历三处重复实现（含样式）合并；`.field-input`、`.form-btn`、`.link` 提升为全局样式，删掉 12 份副本。
- 语言包清理 15 个未被引用的 key，检查脚本增加「反向未引用」检查，语言包从 897 收敛到 936 key。
- 断网横幅（`NetBanner`）补齐到全部 23 页（原来只有 6 页）；账单页新增 `onReachBottom` 触底自动续页。
- 8 张账本隔离表补 `(ledger_id, ...)` 复合索引（模板 / 债务 / 目标 / 备忘 / 周期 / 小票 / 标签）。
- `error` 段 20 个「字面含点」键与同名命名空间冲突（子错误码永远命不中）改为嵌套结构。

### 工程

- CI 修复：`node-version` 固定 24（`stripTypeScriptTypes` 需 Node 22.13+），actions 升到 `checkout@v5` / `setup-python@v6` / `setup-node@v5`；两个前端脚本改为 `await import('node:module')` 动态探测，缺能力时 check 侧跳过、test 侧明示所需版本。当前 main 的 CI 全绿。
- 检查脚本新增「包体预算」（mp-weixin ≤ 2048KB、web/app ≤ 6144KB、单语言 JSON ≤ 48KB，90% 预警）与交互契约段。
- 后端 pytest 从 110 增至 **262 passed**；新增 `test_ledgers.py`、`test_splits.py`、`test_transaction_detail.py`、`test_token_refresh_grace.py`、`test_notifications.py`、`test_openapi_snapshot.py` 等。
- **覆盖率门禁**：接入 `pytest-cov`，`pyproject.toml` 设 `fail_under = 87`（当前 89.43%），本地 `check.cmd` 与 CI 都按 `--cov=app` 跑。
- **契约快照**：新增 `scripts/dump_openapi.py` 导出 `docs/openapi.json`（72 路径 / 96 操作），`tests/test_openapi_snapshot.py` 守卫生效——接口改了没重导快照就失败。
- 补齐工程配套：`LICENSE`（MIT）、`SECURITY.md`（报告流程 + 既有防护 + 部署注意）、`.dockerignore`、容器改为非 root（uid 10001）运行。
- 语言包从 500 key 扩到 **936 key × 5 语言**（新增 `ledgers` / `splits` / `templates` / `debts` / `goals` / `fx` / `tags` / `notify` 等段落），H5 端 zh-Hant / ja / ko 改为动态 `import()` 按需加载。
- **三端发行实测**（2026-12-01，HBuilderX 登录后）：web **993.1 KB** / mp-weixin **710.7 KB** / app-android（wgt 资源）**838.3 KB**，均在预算内；发行会改写 `manifest.json` 的 `mp-weixin.appid`，`scripts/publish.cmd` 已自动还原。
- **23 页 e2e 实跑**：`tests/e2e/h5-smoke.mjs` 覆盖 23 页全通过；`h5-layout.mjs` 23 页 × 三视口共 66 条记录，console 错误 0、横向溢出 0、坏图 0，底栏遮挡 0。新增 `scripts/serve-dist.mjs` 把 H5 产物当静态站点托管，e2e 可直接对着发行产物跑。
- 修 `scripts/publish.ps1` 统计 App 体积的路径（真实产物在 `unpackage/resources/app-android`）与 `tests/e2e/h5-layout.mjs` 的登录判据（登录后会跳首页，需回「我的」确认账号名，否则整轮体检跑在未登录态）。

## [1.1.0] 2026-11-27

### 国际化（i18n）

- 上线 5 种语言：简体中文（源语言）、繁體中文、English、日本語、한국어；语言选择在「我的」页，结果写入 `app.locale` 并即时生效。当时 500 key（现 880）。
- 后端错误统一为「稳定 code + params + 中文兜底 detail」，前端走 `t('error.' + code, params)`；401 保留 `WWW-Authenticate: Bearer`，422 统一为 `validation.invalid` + `field`。当时 26 处替换 / 38 个码（现 93 个码）。
- 系统分类改为稳定 `i18n_key`（food / transport / salary …），接口返回 `i18n_key` 与 `is_system`；自定义分类仍显示用户自己的名字。不为每种语言加 `name_xx` 列。
- 日期本地化：周起始日按语言（zh-Hans 周一、en/ja/ko 周日、ar/fa 周六），日历表头顺序与当月空位一起轮转；月份短名走语言包（`date.m1..m12`），不依赖 `Intl`（App 端常缺）；复数走 `tn(key, n)`。

### 账单增强（A1–A7）

- **账单导入**：支付宝 / 微信 / 通用 CSV 粘贴即可，服务端识别表头与列语义，逐行判定「可导入 / 文件内重复 / 已存在 / 退款关闭」，金额按 Decimal 四舍五入到分；提交用 sha256 指纹去重，单次最多 2000 行。
- **周期账单**：`recurring_rules` 存规则（每月几号、起止月），「补齐到今天」按月幂等补记（单次最多 24 个月），流水带 `source=recurring`。
- **分类预算**：预算表增加 `category_id`（空表示整月总额）；统计接口返回 ratio / remaining / overspent。
- **导出**：`GET /api/export?format=csv|json`，CSV 带 BOM、支出记负数。
- **注销**：`DELETE /api/me`（需 `confirm=delete`）按表写墓碑或物理删除，账号即刻失效。
- **回收站**：删除的流水进回收站（最多 100 条），恢复按类型回补余额，转账配对一起恢复。
- **标签**：一条流水最多 8 个标签、每个 16 字，`transaction_tags` 独立成表，列表支持 `tag=` 过滤。
- **年度报告**：`GET /api/stats/annual?year=` 返回 12 个月收支、月均、分类排行、最高支出月份。

### 记账

- 金额键盘压缩为 4 × 4 布局，新增 `÷ × − + = %`；算式按「分」整数运算，乘除四舍五入，除零给提示并保留算式。
- 账户改为可选：不绑账户的支出计入统计但不影响余额；转账才强制两个账户。
- 「再记」与「保存」分离；分类、备注、日期保持上一次选择。

### 底栏（见 [docs/dock-spec.md](docs/dock-spec.md)）

- 磨砂玻璃底板：贴左右边与屏幕底、只圆上方两角；胶囊改半透明 `--surface-glass`。
- 间距按机型自适应：`max(env(safe-area-inset-bottom) - 11px, 10px)`；左右吃安全区，横屏收窄到 680rpx。
- 中间「＋」修复被裁剪：host 与 wrap 均 `overflow: visible`。
- 字体放大、横竖屏切换、RTL 三种边界均有回归脚本与几何数据。

### 体验与安全（B1–B4）

- **提交幂等**：记账可带 `client_request_id`（8–64 位），后端按 `(user_id, client_request_id)` 识别重放，只落一条、余额只扣一次，响应带 `idempotent: true`。
- **断网提示**：`utils/net.ts` + `components/NetBanner.uvue`，无网络时页面顶部红色横幅，恢复自动消失。
- **账号安全页**：改密码（旧密码校验 + 立即轮换令牌）、刷新令牌、登出所有设备；`users.token_version` 与 JWT `ver` 联动，旧令牌立刻 401（`auth.token_revoked`）。
- **小票**：拍照 / 相选一张（JPEG/PNG/WebP，≤ 4MB），保存成功后再上传，存 `data/receipts/<user_id>/`，仅本人可读。
- **日期快捷**：记账页「今天 / 昨天」胶囊，`utils/date.uts` 新增 `shiftDate`（跨月 / 跨年 / 闰日）。

### 工程

- 新增 CI（`.github/workflows/ci.yml`）：后端 Ruff + pytest；前端零依赖静态检查 + 单测。
- `scripts/check-frontend.mjs`：manifest / pages / 语言包 key 与占位符对齐 / `.uvue` 语法 / 模板中文硬编码 / 关键 CSS 契约 / 引用一致性 / 包体预算。
- `scripts/test-frontend.mjs`：单测（键盘算式、周起始日、日历空位、星期取值、月份短名、日期偏移、复数消息），当时 42 项（现 81 项）。
- `scripts/patch-dist.mjs`：还原被发行改写的 `mp-weixin.appid`、注入 `API_BASE` 与请求超时、按源码指纹记录基线并检测漂移。

### 后端加固

- 每个请求分配 `X-Request-Id`（12 位），访问日志一行一条（方法 / 路径 / 状态 / 耗时 / rid）。
- 登录、注册、调试 token 按 IP 滑动窗口限流（默认 20 次/分钟），超限 429 + `Retry-After`。
- `DANGO_ENV=prod` 时调试 token 默认关闭；默认 JWT 密钥在生产环境启动失败。
- CORS 收紧为明确的方法与头，并暴露 `X-Request-Id`。
- SQLite 热备份 `python scripts/backup_db.py`：backup API 在线复制 + `integrity_check` + 按份数轮转。

## [1.0.0] 初始

- 后端：FastAPI + SQLite，认证（注册/登录/JWT）、账户、分类、流水、预算、统计；金额一律「分」，UUID 主键，`deleted_at` 墓碑，转账 `transfer` + `transfer_in` 配对。
- 前端：uni-app x 蒸汽模式（`"uni-app-x": { "vapor": true }`），页面 + 自定义底栏，Pinia 状态，全部数据走 HTTP，前端不落盘。
