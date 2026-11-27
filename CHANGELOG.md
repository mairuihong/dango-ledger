# 更新日志

记录用户可感知的变化与工程约定变化。版本号 `1.0.0` 起算；日期为本地日期。

## [Unreleased] 2026-11-27

### 国际化（i18n）

- 新增 5 种语言：简体中文（源语言）、繁體中文、English、日本語、한국어，共 500 个 key；语言选择在「我的」页，选择结果写入 `app.locale` 并即时生效。
- 后端错误统一为「稳定 code + params + 中文兜底 detail」，前端走 `t('error.' + code, params)`：26 处业务错误完成替换，401 保留 `WWW-Authenticate: Bearer`，422 统一为 `validation.invalid` + `field`。
- 系统分类改为稳定 `i18n_key`（food / transport / salary …），接口返回 `i18n_key` 与 `is_system`；自定义分类仍显示用户自己的名字。不再为每种语言加 `name_xx` 列。
- 日期本地化：周起始日按语言（zh-Hans 周一、en/ja/ko 周日、ar/fa 周六），日历表头顺序与当月空位一起轮转；月份短名全部走语言包（`date.m1..m12`），不依赖 `Intl`（App 端常缺）。
- 复数走 `tn(key, n)`：英文用 `zero | one | many` 三段，中日韩不需要复数管道。

### 账单增强（A1–A7）

- **账单导入**：支付宝 / 微信 / 通用 CSV 粘贴即可，服务端识别表头与列语义，逐行判定「可导入 / 文件内重复 / 已存在 / 退款关闭」，金额按 Decimal 四舍五入到分；提交用 sha256 指纹去重（重复导入不会重复记账），单次最多 2000 行。
- **周期账单**：recurring_rules 存规则（每月几号、起止月），点「补齐到今天」按月幂等补记（单次最多回补 24 个月），流水带 source=recurring。
- **分类预算**：预算表增加 category_id（空表示整月总额），可对每个支出分类单独设额度；统计接口返回 ratio / remaining / overspent，预算页按分类进度条显示超支。
- **导出**：GET /api/export?format=csv|json，CSV 带 BOM 且支出记负数，可直接用 Excel 打开（「我的」页可选 CSV / JSON 导出）。
- **注销**：DELETE /api/me（需 confirm=delete）按表写墓碑或物理删除，账号即刻失效，令牌随之作废。
- **回收站**：删除的流水进回收站（最多 100 条），恢复时按类型回补余额，转账按配对双记录一起恢复。
- **标签**：一条流水最多 8 个标签、每个 16 字，transaction_tags 独立成表，列表支持 tag= 过滤并可与关键词叠加；GET /api/tags 返回标签云计数。
- **年度报告**：GET /api/stats/annual?year= 返回 12 个月收支、月均支出、分类排行、最高支出月份与最大单类支出。

### 记账

- 金额键盘压缩为 4 × 4 布局，新增 `÷ × − + = %`；算式按「分」整数运算，乘除四舍五入，除零给提示并保留算式。
- 账户改为可选：不绑定账户的支出计入统计但不影响账户余额；转账才强制要求两个账户。没有账户时点账户位弹「去添加账户」，不再整页阻塞。
- 「再记」与「保存」分离；分类、备注、日期保持上一次选择。

### 底栏（见 [docs/dock-spec.md](docs/dock-spec.md)）

- 磨砂玻璃底板：贴左右边与屏幕底、只圆上方两角，`backdrop-filter: blur(28px) saturate(170%)`；胶囊改半透明 `--surface-glass`。
- 间距按机型自适应：`max(env(safe-area-inset-bottom) - 11px, 10px)`，iPhone Home 指示条不再压住胶囊；左右吃安全区，横屏收窄到 680rpx。
- 中间「＋」修复被裁剪：host 与 wrap 均 `overflow: visible`，凸起完整可见。
- 字体放大、横竖屏切换、RTL 三种边界均有回归脚本与几何数据。

### 体验与安全（B1–B4）

- **提交幂等**：记账请求可带 `client_request_id`（8–64 位字母数字/下划线/连字符），前端自动生成；网络抖动重放时后端按 (user_id, client_request_id) 部分唯一索引识别，同一次提交只落一条，余额只扣一次，响应带 `idempotent: true`。
- **断网提示**：新增 `utils/net.ts` 与 `components/NetBanner.uvue`（启动时 `uni.onNetworkStatusChange` 订阅），无网络时页面顶部出现红色横幅，恢复后自动消失，不落盘。
- **账号安全页**（「我的 → 进阶 → 账号安全」）：改密码（旧密码校验 + 改完立即轮换令牌）、刷新令牌、登出所有设备。users 表新增 `token_version`，JWT 载荷带 `ver`，改密码或全部登出后旧令牌立刻 401（`auth.token_revoked`）。
- **小票**：记账页可拍照/相选一张小票（JPEG/PNG/WebP，≤ 4MB），账单保存成功后再上传，失败只提示不影响这笔账；编辑页可换图或删除。文件存 `data/receipts/<user_id>/`，只允许本人读取。
- **日期快捷**：记账页日期下面加「今天 / 昨天」两个胶囊，`utils/date.uts` 新增 `shiftDate`（跨月、跨年、闰日都按本地时区算）。

### 修复

- 主题选择不持久：`utils/theme.ts` 增加 `ensureReady()` / `refreshTheme()`，8 个页面 `onPageShow` 重新读取，切主题刷新后不再回退。
- `uni.request` 无超时：网络不通时按钮永久停在「请稍候…」，现统一 15s 超时。
- 日历「转账」行账户为空时的显示与文案。
- 登录态被服务端作废（改密码 / 登出所有设备）后，前端下一次请求即失败并提示重新登录，不再出现「页面有数据但写不进」的半死状态。

### 工程

- 新增 CI（`.github/workflows/ci.yml`）：后端 Ruff + pytest；前端零依赖静态检查 + 单测。
- `scripts/check-frontend.mjs`：manifest / pages / 语言包 key 与占位符对齐 / 17 个 `.uvue` 语法 / 模板中文硬编码 / 关键 CSS 契约 / 引用一致性（t() key 有定义、后端 38 个错误码都有 error.<code> 文案、页面调用的 api.* 方法都存在、页面都已注册）/ 包体预算（微信 2MB 硬限）。
- `scripts/test-frontend.mjs`：42 项单测（键盘算式、周起始日、日历空位、星期取值、月份短名、日期偏移、复数消息）。
- `scripts/patch-dist.mjs`：还原被发行改写的 `mp-weixin.appid`、注入 `API_BASE` 与请求超时、按源码指纹记录构建基线并检测漂移。

### 后端加固

- 每个请求分配 `X-Request-Id`（12 位），访问日志一行一条（方法 / 路径 / 状态 / 耗时 / rid），未处理异常也带上 rid。
- 登录、注册、调试 token 按 IP 滑动窗口限流（默认 20 次/分钟，`DANGO_AUTH_RATE_LIMIT` 可调），超限返回 429 + `Retry-After`。
- `DANGO_ENV=prod` 时调试 token 默认关闭（`DANGO_DEV_TOKEN=1` 可强制打开，启动会告警）；默认 JWT 密钥在生产环境启动时告警。
- CORS 收紧为明确的方法与头（不再用 `*`），并暴露 `X-Request-Id`。
- 新增 SQLite 热备份：`python scripts/backup_db.py`，用 backup API 在线复制 + `PRAGMA integrity_check` 自检 + 按份数轮转。

## [1.0.0] 初始

- 后端：FastAPI + SQLite，认证（注册/登录/JWT）、账户、分类、流水、预算、统计；金额一律「分」，UUID 主键，`deleted_at` 墓碑，转账 `transfer` + `transfer_in` 配对。
- 前端：uni-app x 蒸汽模式（`"uni-app-x": { "vapor": true }`），13 个 `.uvue` 页面 + 自定义底栏，Pinia 状态，全部数据走 HTTP，前端不落盘。
