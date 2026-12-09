# 团子账本 i18n 实施计划

> 前置结论来自 Phase 0 A 方案验证（详见 `_i18n-full/PHASE0-A-FULL-RESULT.md`）：**A 方案成立**——`<script setup lang="uts">` 的 `.uvue` 页面/子组件/App 入口可以 import 外部 `i18n/index.ts`（vue-i18n 承载词条），H5 / mp-weixin / app-android 三目标均编译通过，locale 单例共享、切换即时生效、持久化可靠。
>
> 落地范围：前端 19 个源文件、**219 行中文文案**；后端 **27 处 `HTTPException`**、**32 条系统分类种子**。

## 当前状态（2026-12-02）

| 项 | 现状 |
| --- | --- |
| 语言 | `zh-Hans`（源）/ `zh-Hant` / `en`（兜底）/ `ja` / `ko`，共 5 种；Tier 2、Tier 3 未开始 |
| key 规模 | 每份 **993 key**、34 个顶层段；合计 4965 条 |
| 体积 | zh-Hans 40.3KB / zh-Hant 40.4KB / en 41.1KB / ja 48.3KB / ko 46.7KB，合计 216.8KB；单语言预算 **50KB**（90% 预警，ja 已接近） |
| 引用 | 源码 **868 处** `t(...)` 字面量；后端 **102 个错误码**均有 `error.<code>`（含 AI 的 9 个 `ai.*`）；前端接口 **21 组** |
| 包体 | mp-weixin 733.8KB / 2048KB，web 1017.8KB，app-android www 870.8KB / 6144KB |
| 质量 | pytest 275 passed（覆盖率 89%）；前端单测 81 checks；`check-frontend.mjs` 含 key 对齐、占位符一致、裸中文扫描、包体预算 |
| 加载策略 | H5 端 `zh-Hant`/`ja`/`ko` 动态 `import()` 按需加载；小程序与 App 端静态导入 |

步骤 0–8 全部收口；后续是 Tier 2/3 扩容（见文末「后续扩容」）。

## 语言分档

| 档位 | 语言 | 说明 |
| --- | --- | --- |
| Tier 1 | `zh-Hans`（源语言）、`zh-Hant`、`en`、`ja`、`ko` | 首发必做，人工校对 |
| Tier 2 | `es`、`fr`、`de`、`pt-BR`、`ru` | 第二批 |
| Tier 3 | `ar`（RTL）、`it`、`tr`、`vi`、`th`、`id` | ar 单独排期（RTL 另算） |

- 源语言 `zh-Hans`，兜底 `en`；
- 品牌：中文「团子账本」，其他语言「Dango Ledger」；
- 金额始终 CNY / `¥`，不随语言换币种。

## 步骤总览

| # | 步骤 | 主要文件 | 验收 | 预估 |
| --- | --- | --- | --- | --- |
| 0 | 前置条件 | `dango-frontend/tsconfig.json`、`package.json` | 三目标编译 exit 0 | 0.5h |
| 1 | 前端 i18n 骨架 | `i18n/index.ts`、`i18n/messages/*.json`、`App.uvue` | 切换语言整页生效 | 3h |
| 2 | 抽离 219 行文案（按页推进） | 8 个 `.uvue` + `DangoTabBar.uvue` + `utils/date.uts` | 伪语言 `en-XA` 下无裸中文 | 1.5–2d |
| 3 | 语言选择入口 | `pages/mine/mine.uvue` | 切换即时生效 + 重启保持 | 2h |
| 4 | 后端错误码（可与 2 并行） | `app/errors.py` + 6 个 router | pytest 断言 `code` | 4h |
| 5 | 系统分类 i18n_key | `app/db.py`、`app/seed.py`、`categories.py` | 旧库可迁移；系统分类随语言变 | 3h |
| 6 | 日期 / 首日 / 复数 | `utils/date.uts`、语言包 | 月/星期/今天昨天本地化 | 3h |
| 7 | Tier 1 扩容（zh-Hant、ko） | `i18n/messages/*.json` | key 对齐 100% | 1–2d |
| 8 | 包体与总验收 | 分包 / 懒加载 | 微信主包 ≤ 2MB | 0.5d |

## 步骤 0 · 前置条件（必须先做）

1. **新增 `dango-frontend/tsconfig.json`**。当前仓库没有该文件，缺它时 UTS 编译直接失败：
   `[uts] Expected ';', got ')'，file: services/api.uts`。内容：

   ```json
   {
     "compilerOptions": {
       "target": "ES2020",
       "module": "ESNext",
       "moduleResolution": "Bundler",
       "allowJs": true,
       "strict": true,
       "resolveJsonModule": true,
       "esModuleInterop": true,
       "baseUrl": ".",
       "paths": { "@/*": ["./*"] },
       "lib": ["ES2020", "DOM"]
     },
     "include": ["**/*.ts", "**/*.uts", "**/*.uvue", "**/*.json"],
     "exclude": ["node_modules", "unpackage"]
   }
   ```

2. **加依赖**：`package.json` 目前只有 `pinia`，需补
   `"vue-i18n": "^11"`（以及 `@intlify/*` 由它自带），`npm install` 后再编译验证。

验收：H5 / mp-weixin / app-android 三目标编译 exit 0，且 `services/api.uts` 的 `@/` 别名可解析。

## 步骤 1 · 前端 i18n 骨架

新增 `dango-frontend/i18n/index.ts`（已验证的形态）：

```ts
import { ref } from 'vue'
import { createI18n } from 'vue-i18n'
import zhHans from './messages/zh-Hans.json'
import en from './messages/en.json'
import ja from './messages/ja.json'

export const SUPPORTED_LOCALES = ['zh-Hans', 'en', 'ja'] as const
export type Locale = (typeof SUPPORTED_LOCALES)[number]
const FALLBACK: Locale = 'en'
const STORAGE_KEY = 'app.locale'

const globalI18n = createI18n({ legacy: false, locale: 'zh-Hans', fallbackLocale: FALLBACK, messages: {...} })
export const localeRef = ref<Locale>('zh-Hans')

export function getLocale(): Locale { /* 读 storage → 校验 → 兜底 */ }
export function setLocale(l: Locale) { globalI18n.locale.value = l; localeRef.value = l; uni.setStorageSync(STORAGE_KEY, l) }
export function t(key: string, params?: Record<string, unknown>): string {
  const active = localeRef.value   // 关键：让 computed 内调用 t() 自动建立依赖
  ...
}
export function tn(key: string, count: number, params?): string   // 复数
export function formatDate(iso: string, opts?): string            // Intl.DateTimeFormat + UTC 回退
export function formatMoney(cents: number): string                // Intl.NumberFormat CNY narrowSymbol
```

初始化放 `App.uvue` 的 `onLaunch`（已验证 `<script setup lang="uts">` 可读 storage 并调 `setLocale`）：

```ts
onLaunch(() => {
  const saved = uni.getStorageSync('app.locale')
  if (typeof saved == 'string' && saved.length > 0) setLocale(saved as Locale)
})
```

语言包结构（`i18n/messages/*.json`，扁平 key + 命名空间）：

```json
{ "app": { "name": "团子账本", "slogan": "一口团子，一笔生活" },
  "nav": { "home": "首页", "bills": "账单", "stats": "报表", "mine": "我的" },
  "category": { "food": "餐饮", "transport": "交通" },
  "error": { "account.not_found": "账户不存在" },
  "date": { "month.1": "1月", "weekday.1": "周一", "today": "今天", "yesterday": "昨天" } }
```

验收：临时在 `mine` 页加一个语言切换按钮，点击后整页（含底栏）随语言变化，重载保持。

## 步骤 2 · 抽离文案（按页推进，逐页编译）

顺序（按影响面从小到大，便于早暴露问题）：

1. `components/DangoTabBar.uvue`（4 行）——底栏四个标签
2. `pages/mine/mine.uvue`（34 行）
3. `pages/index/index.uvue`（25 行）
4. `pages/list/list.uvue`（39 行，最多）
5. `pages/edit/edit.uvue`（28 行）
6. `pages/stats/stats.uvue`（18 行）
7. `pages/categories/categories.uvue`（18 行）
8. `pages/accounts/accounts.uvue`（27 行）
9. `pages/calendar/calendar.uvue`（7 行）
10. `utils/date.uts`（8 行，月/星期/今天昨天 → `formatDate` + 语言包）
11. `services/api.uts` / `stores/ledger.uts` 里的中文提示（错误走 `t('error.'+code)`，见步骤 4）

**两条硬规则（Phase 0 踩过坑）**：

- 模板里必须写成 `{{ labelHome }}` 这类插值，写死中文不会随语言变化；改完要看编译产物里出现插值，不能只 grep 源码。
- `computed` 里调用 `t()` 才能自动响应 locale 变化；普通函数里调用只在调用时取值。

acceptance per page：改成英文后，页面无残留中文（除用户数据与品牌符号）。

## 步骤 3 · 语言选择入口

`pages/mine/mine.uvue` 增加「语言 / Language」行：

- 显示当前语言（`langHint = computed(() => getLocale())`）；
- 点击弹出选择（`uni.showActionSheet`，Tier 1 五种）；
- 选中 → `setLocale(next)` → 页面与底栏即时更新，写入 `app.locale`。

> App 端如需系统跟随，可加「跟随系统」选项；首版不做，避免多端行为不一致。

## 步骤 4 · 后端错误码（可与步骤 2 并行）

现状：`app/` 下 27 处 `HTTPException`，统一 `{detail: "..."}`（中文）。做法：

1. 新增 `app/errors.py`：

   ```python
   class ApiError(HTTPException):
       def __init__(self, code: str, status_code: int, params: dict | None = None):
           super().__init__(status_code=status_code, detail=CODE_DEFAULTS.get(code, code))
           self.code = code
           self.params = params or {}
   ```

2. `app/main.py` 注册异常处理器：响应体保留 `detail`（中文，兼容旧客户端）并追加 `code`、`params`：

   ```json
   { "detail": "账户不存在", "code": "account.not_found", "params": {} }
   ```

3. 27 处改为语义 code（示例，不限于此）：
   `auth.invalid_credentials`、`auth.username_taken`、`auth.token_invalid`、
   `account.not_found`、`account.name_duplicate`、
   `transaction.not_found`、`transaction.amount_invalid`、`transaction.transfer_pair_mismatch`、
   `category.not_found`、`category.in_use`、`budget.not_found`。
4. 422 统一 `validation.invalid` + `params: {"field": "...", "reason": "..."}`（现有 `pytest` 里断言 422 的用例要同步改形状）。
5. 401 保留 `WWW-Authenticate` 头（微信/小程序侧不读，但 HTTP 语义要对）。

前端：`services/api.uts` 抛 `{code, params}`，页面 `t('error.' + code, params)`；取不到 key 时回退后端 `detail`。

验收：`check.cmd` 全绿（当前 91 passed），新增用例断言 `code` 字段。

## 步骤 5 · 系统分类 i18n_key

现状：`categories` 表只有 `name`，系统分类 32 条中文种子（expense 21 + income 11），`user_id='__system__'`，id 由 `uuid5(namespace, f"dango:{kind}:{name}")` 生成。

1. `app/db.py`：表加列 `i18n_key TEXT`；并对已存在的库做增量迁移
   （`PRAGMA table_info(categories)` 检查后再 `ALTER TABLE categories ADD COLUMN i18n_key TEXT`）。
2. `app/seed.py`：种子元组改成 `(name, kind, i18n_key, icon, color, sort)`，key 用稳定英文 id：
   `category.food`、`category.transport`、`category.shopping`、`category.housing`、`category.salary`、`category.other_income` 等。
   **id 生成改用 `f"dango:{kind}:{i18n_key}"`**，保证跨库/跨语言仍稳定；旧 id 需一次性 UPDATE 对齐（或保留旧 id，只补 key 列，二者都不要同时改，避免 id 漂移）。
3. `app/routers/categories.py` 返回体加 `i18n_key` 与 `is_system`（`user_id == '__system__'`）。
4. 前端：系统分类渲染 `t('category.' + i18n_key)`，自定义分类用用户 `name`；筛选仍走 `category_id`（不受语言影响）。

> 不要为每种语言加 `name_es`/`name_ja` 列。10 语言 = 10 列 + 迁移，不可维护。

验收：切到英文后系统分类显示 Food / Transport / Salary；自定义分类保持原名；分类筛选结果不变。

## 步骤 6 · 日期 / 首日 / 复数

- 月名、星期、今天/昨天进语言包（`date.month.*`、`date.weekday.*`、`date.today`、`date.yesterday`）；
- 日期格式化优先 `Intl.DateTimeFormat(locale, ...)`（H5 / App 蒸汽模式各自验证），不可用时回退语言包模板；
- 日历首日按 locale：`zh/en/ja` 周一或周日、`ar` 周六——用 `Intl.Locale#weekInfo` 不可靠时的兜底表；
- 复数用 `tn()`（vue-i18n `|{n}` 语法），已在 Phase 0 验证通过；
- 22:00 之类时间不随语言变（数字格式化统一）。

> 2026-11-27 更新：A 组功能（账单导入 / 周期账单 / 分类预算 / 导出 / 注销 / 回收站 / 标签 / 年度报告）落地后，语言包从 316 key 增到 457 key；脚本 check-frontend.mjs 的「引用一致性」段会校验 t() 字面量 key 是否都有定义、后端 32 个错误码是否都有 error.<code> 文案。

## 步骤 7 · Tier 1 扩容

- 补 `zh-Hant.json`、`ko.json`；
- 加脚本校验：三份语言包 key 完全对齐、占位符 `{n}`/`{name}` 一致、无空值；
- 伪语言 `en-XA`：所有文案变成带重音的假英文，用来检查硬编码与布局膨胀（德语/俄语更长）。

## 步骤 8 · 包体与总验收

- 微信小程序主包 2MB：语言包按需 `import()` 或放分包；Tier 2/3 不要一次全打包；
- 验收清单：
  - [ ] 三目标编译 exit 0（H5 / mp-weixin / app-android）
  - [ ] key 对齐、占位符一致、无裸中文（en-XA 下检查）
  - [ ] 切换即时生效 + 重启保持（`app.locale`）
  - [ ] 系统分类随语言、自定义分类不随
  - [ ] 日期/复数/首日正确
  - [ ] 后端错误按语言显示（错误码映射，非 detail 中文）
  - [ ] 微信主包体积达标

## 实施进度

> 以下各节是**历史记录**：数字（key 数、页面数、测试数、包体）都是各阶段当时的实测值，不要拿来对着现在的代码核。当前值见文首「当前状态（2026-12-01）」。

### 已落地（2026-11-12，未提交）

| 步骤 | 状态 | 落地物 |
| --- | --- | --- |
| 0 前置条件 | ✅ | `dango-frontend/tsconfig.json`；`package.json` 增加 `vue-i18n ^11`（实装 11.x + `@intlify/*` + `vue-demi`） |
| 1 前端 i18n 骨架 | ✅ | `i18n/index.ts`（`t`/`tn`/`getLocale`/`setLocale`/`initLocale`/`localeRef`/`localeName`）；`i18n/messages/{zh-Hans,en,ja}.json`；`App.uvue` `onLaunch` 调 `initLocale()`；`components/DangoTabBar.uvue` 四个静态标签改 `{{ t('nav.*') }}` |
| 3 语言选择入口 | ✅ | `pages/mine/mine.uvue` 新增语言卡片（`uni.showActionSheet` + `SUPPORTED_LOCALES` 原生名列表），品牌区改 `t('app.name')`/`t('app.slogan')`，选中即 `setLocale` 并写 `app.locale` |

当前语言包键（10 组）：`app.name`、`app.slogan`、`nav.home|bills|stats|mine`、`language.zh-Hans|en|ja`、`mine.language`、`mine.languageTip`、`common.cancel`。

### 编译验证（HBuilderX 5.34，`cli.exe`）

| 目标 | 命令 | 结果 |
| --- | --- | --- |
| H5 | `cli.exe publish web --project <abs>` | exit 0，产物 `unpackage/dist/build/web` |
| 微信小程序 | `cli.exe publish mp-weixin --project <abs>` | exit 0，产物 `unpackage/dist/build/mp-weixin`（8 页 + DangoTabBar 全部编译，三语文案均在产物内） |
| Android 资源 | `cli.exe publish app-android --type appResource --project <abs>` | exit 0，产物 `unpackage/resources/app-android/__UNI__3556FD4/www`，`app-service.js` 含三语文案 |

唯一编译告警（已修）：`ShowActionSheetSuccessCallbackResult` 类型名不存在 → 改为 `ShowActionSheetSuccess`。其余 `linear-gradient(135deg)`、`display: block`、`.recalc-card .tiny` 等是既有样式告警，与 i18n 无关。

### H5 运行验证（Edge 无头 + CDP，脚本 `_tools/h5-i18n-verify.mjs`）

| 阶段 | 底栏标签 | 品牌 | 当前语言 | localStorage |
| --- | --- | --- | --- | --- |
| 首次进入 | 首页 / 账单 / 报表 / 我的 | 团子账本 | 简体中文 | 空 |
| 点击语言行 → 选 English | Home / Bills / Reports / Mine | Dango Ledger | English | `en` |
| 刷新页面 | Home / Bills / Reports / Mine | Dango Ledger | English | `en` |

结论：底栏与页面文案随 `setLocale` 即时更新，`app.locale` 持久化且 `onLaunch` 能恢复。步骤 1、3 验收通过。

### 下一步

- ~~步骤 2~~：已完成（8 页面 + 底栏 + `App.uvue` 全接 `t()/tn()`，246 `t()` + 5 `tn()`，227 key × 3 语言）。
- ~~步骤 4/5~~：已完成（见下节）。
- 步骤 6：日期/复数（相对日期、月份名、首日按 locale、`tn()` 复数段校验）。
- 步骤 7：Tier 1 语言扩容（zh-Hant / ko 起，再 Tier 2）。
- 步骤 8：包体验收（微信主包 2MB、Android wgt、H5 首屏）。
- 未提交：本次改动仅在工作区，等用户明确要求再 commit / push。

## 步骤 4-5：后端错误码 + 系统分类本地化（已完成）

### 后端错误：稳定 code + params，detail 保留中文

新增 `dango-backend/app/errors.py`：

```python
class AppError(Exception):
    def __init__(self, code, status_code, message, params=None, headers=None): ...


async def app_error_handler(request, exc):
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.message, "code": exc.code, "params": exc.params},
        headers=exc.headers,
    )
```

- `main.py` 注册 `AppError` handler；`RequestValidationError`（422）统一输出 `{"detail": ..., "code": "validation.invalid", "params": {"field": ...}, "errors": [...]}`。
- 所有 `raise HTTPException(...)` 改为 `raise AppError(code, status, "中文文案")`，共 26 处（auth 4、categories 4、accounts 6、transactions 12）。
- `detail` 仍是中文字符串，旧客户端与直接 curl 调试不受影响；前端只用 `code`。
- 401 继续带 `WWW-Authenticate: Bearer`（`deps.py` 的 `unauthorized(detail, code)` 透传 headers）。

错误码全表（29 个 `error.*` 键，语言包按点号嵌套）：

| 组 | code |
| --- | --- |
| auth | `required` `token_expired` `token_invalid` `user_not_found` `invalid_credentials` `username_taken` `dev_token_disabled` `dev_user_create_failed` |
| category | `not_found` `name_taken` `system_readonly` |
| account | `not_found` `name_required` `initial_balance_required` `sort_required` `has_transactions` |
| transaction | `not_found` `account_not_found` `category_not_found` `category_kind_mismatch` `account_unavailable` `amount_range_invalid` `date_range_invalid` `transfer_target_required` `transfer_same_account` `transfer_target_not_allowed` `transfer_pair_missing_update` `transfer_pair_missing_delete` |
| validation | `invalid` |

### 系统分类：categories.i18n_key

- `db.py`：`categories` 建表新增 `i18n_key TEXT NOT NULL DEFAULT ''`（位于 `name` 之后），并新增 `_COLUMN_MIGRATIONS` + `_migrate(conn)`（`PRAGMA table_info` 检查缺失列后 `ALTER TABLE ADD COLUMN`），老库自动补列。
- `seed.py`：`SYSTEM_CATEGORIES` 元组改为 `(名称, 类型, i18n_key, emoji, 颜色, 排序)`，32 条系统分类各带稳定 key（expense: `food` `transport` `shopping` `housing` `entertainment` `medical` `education` `gift` `other` `pet` `travel` `digital` `clothing` `sport` `coffee` `snack` `telecom` `insurance` `car` `baby` `donation`；income: `salary` `bonus` `investment` `parttime` `other_income` `red_packet` `reimbursement` `refund` `interest` `rent_income` `royalty`），插入后按 id 回填老数据。
- 接口：`/api/categories` 的 `category_public` 增加 `i18n_key`；`/api/stats/categories` 每项增加 `i18n_key`（无分类为 `uncategorized`，自定义分类为 `""`）；交易对象增加 `category_i18n_key`。
- 不新增 `name_en`/`name_ja` 列：key + 前端映射，避免 10 语言 × 32 行的迁移负担。

### 前端接入

| 位置 | 改动 |
| --- | --- |
| `dango-frontend/utils/category.uts` | 新增 `categoryLabel(item: any): string`：`i18n_key` 非空 → `t('category.'+key)`，否则回落 `item.name`，都空 → `t('category.uncategorized')` |
| `dango-frontend/services/api.uts` | 新增 `describeError(status, body)`：`body.code` 有翻译则用，否则 `body.detail`，最后 `t('error.requestFailed', {status})` |
| `pages/stats/stats.uvue:36`、`pages/categories/categories.uvue:20/:106`、`pages/edit/edit.uvue:27`、`pages/list/list.uvue:172`、`stores/ledger.uts:116` | 分类名统一走 `categoryLabel()` |
| `pages/index/index.uvue:186`、`pages/list/list.uvue:384`、`pages/calendar/calendar.uvue:208` | `nameOf(tx)` 优先 `tx.category_i18n_key` → `t('category.'+key)`，再回落 `category_name` |

语言包新增两个顶层段（三语各 15 段）：`category`（33 key，含 `uncategorized`）、`error`（5 组嵌套 29 code + `requestFailed`/`network`/`amountRequired`/`amountInvalid`）。

### 验证

| 项 | 结果 |
| --- | --- |
| 后端测试 | `pytest -q` → 104 passed（新增 `tests/test_errors.py` 13 例、`test_categories.py` i18n_key 断言、`test_budgets_stats.py::test_category_items_carry_i18n_key`） |
| 语言包键 | `_tools/i18n-pack-check.mjs` → 三语 `errorKeys=29 missing=[]`、`catKeys=33 missing=[]`，`PACK CHECK OK` |
| 三目标编译 | web 0.59MB/50 files、mp-weixin 0.35MB/72 files、app-android www 0.32MB/49 files；android 仍有 6 条既有 `display: block` ERROR（改造前同数量） |
| H5 登录态（en） | `🍜 Food`、`💰 Salary`、`🍡 Uncategorized`、`Category ranking`、`22 total … Custom`；自定义分类 `夜市`、账户名 `现金`、备注原文不译（预期） |
| H5 登录态（ja） | `🍜 食事`、`💰 給与`、`🍡 未分類`、`カテゴリランキング`、`カテゴリ 22 件 · 長押しでカスタムを削除` |

踩坑记录：

- `vue-i18n` 的 `t` 不能解构（`const t = i18n.global.t` 丢 `this`，所有键假阴性），脚本必须 `i18n.global.t('...')` 直接调用。
- 前端 token 只在内存、不落 localStorage，`Page.reload()` 必然退回未登录态；语言切换验证要在登录之前完成。
- HBuilderX 连续 `publish` 要留更长间隔（`mp-weixin` 后隔 8s 触发 android“编译失败”，单独重跑即成功）；发布后把 `manifest.json` 的 `mp-weixin.appid` 从 `null` 还原为 `""`。

## 风险与对策

| 风险 | 对策 |
| --- | --- |
| UTS 编译对 `i18n/index.ts` 的类型告警（`Cannot find module '@/i18n/index'`） | 不阻塞运行时；后续可加 `@dcloudio` 类型包消除告警 |
| 语言包体积（10 语言 × 300 key） | 分包 / 懒加载 + 只保留 Tier 1 在主包 |
| 系统分类迁移导致 id 漂移 | 只补 `i18n_key` 列并让 id 保持原算法，或先做一次全量重建 + 数据回填，二选一 |
| 后端 `detail` 中文与 `code` 双写漂移 | `detail` 只作为旧客户端兼容字段，默认文案集中放 `CODE_DEFAULTS`，不再散落 |
| 微信小程序不支持动态 `import` 打包语言包 | 用 `uni_modules` 分包或构建期注入，Tier 2/3 用分包 |

## Tier 1 扩容：繁中 + 韩语（5 语言，2026-11-16）

### 语言清单

| locale | 语言 | 角色 | 状态 |
| --- | --- | --- | --- |
| `zh-Hans` | 简体中文 | 源语言 | ✅ |
| `zh-Hant` | 繁体中文（台湾用语） | Tier 1 | ✅ 本轮新增 |
| `en` | English | 兜底语言 | ✅ |
| `ja` | 日本語 | Tier 1 | ✅ |
| `ko` | 한국어 | Tier 1 | ✅ 本轮新增 |

后续扩容建议（按投入产出排）：第二批 `es` `pt-BR` `fr` `de` `ru`（达 10 语言，业内中小 App 常态）；`ar` 因 RTL + 数字形态 + 首日差异单独立项；`it` `tr` `vi` `th` `id` 长尾后置。

### 语言包结构

- `i18n/index.ts`：`Locale` 类型扩到 5 值；新增 `zhHant`/`ko` import；`SUPPORTED_LOCALES: Locale[] = ['zh-Hans', 'zh-Hant', 'en', 'ja', 'ko']`（“我的”页语言列表由它动态生成，无需改页面）。
- `i18n/messages/{zh-Hans,zh-Hant,en,ja,ko}.json`：各 **291 key**（原 289 + `language.zh-Hant` + `language.ko`），五份键完全对齐（0 缺失 / 0 多余），15 个顶层段。
- `language.*` 一律用各语言原生写法（简体中文 / 繁體中文 / English / 日本語 / 한국어），切换列表在任一语言下都可读。

### 术语口径（zh-Hant 走台湾用语，不是逐字转换）

| 简体 | 繁体 | 备注 |
| --- | --- | --- |
| 账单 / 账户 | 帳單 / 帳戶 | 不用「賬」 |
| 分类 / 自定义 | 分類 / 自訂 | |
| 保存 / 设置 | 儲存 / 設定 | |
| 搜索 / 筛选 | 搜尋 / 篩選 | |
| 数据 / 网络 | 資料 / 網路 | |
| 登录 / 密码 | 登入 / 密碼 | |
| 工资 / 数码 | 薪資 / 數位 | |
| 加载中 / 已删除 | 載入中 / 已刪除 | |
| 重试 / 充值 | 重試 | 本产品无充值 |

韩语侧：`红包 → 현금 선물`、`报销 → 경비 청구`、`人情 → 경조사`、`餐饮 → 식사`、`理财 → 투자`，用韩国记账 App 的实际说法而非汉字直译。

### 验证

| 项 | 结果 |
| --- | --- |
| 键对齐 | 5 份各 291 key，`extra=[] missing=[]` |
| H5 法规（zh-Hant，en→繁中切换） | `團子帳本 午安 · 2026-11 支出 … 結餘 ¥255.00 … 🍜 餐飲 … 💰 薪資 … 分類排行 … 22 個 · 長按刪除自訂 … 11月16日 · 週一` |
| H5 法规（ko，繁中→韩语切换） | `Dango Ledger 좋은 오후예요 … 잔액 ¥255.00 … 🍜 식사 … 💰 급여 … 카테고리 3개 · 3건 지출 … 이 날에는 내역이 없습니다` |
| 三目标编译 | web 0.61MB/50 files、mp-weixin 0.37MB/72 files、app-android www 0.34MB/49 files；三份产物内均含 `미분류`/`未分類`/`繁體中文`/`한국어` |
| `scripts\check.cmd -Frontend` | ruff 27 files formatted / All checks passed / 104 passed / Frontend static checks passed |

踩坑：

- 韩语 `stats.categoryMeta` 初版写成 `{entries}{kind}`，渲染成 `3건지출`（缺空格）；已改为 `{entries} {kind}`，复检为 `3건 지출`。**占位符之间的空格是语言相关的，不能在源语言里“看起来对”就复制到别的语言。**
- HBuilderX 发布仍会把 `manifest.json` 的 `mp-weixin.appid` 写成 `null`，每轮发布后必须还原为 `""`。
- 验证脚本换成 `_tools/h5-lang-verify.mjs`（参数新增第 9 位 profile 目录，语言名走映射表，语言行正则含 `語言|언어`）；新建 Edge profile 目录会拿不到 CDP target（`NO_TARGET`），必须复用已有 profile。


---

## 步骤 6–8 现状（2026-11-27，P2）

| 项 | 状态 | 说明 |
|---|---|---|
| 步骤 6 日期与复数 | 完成 | 新增 `date.m1..m12`（5 语言），`utils/date.uts` 提供 `firstDayOfWeek(locale)`（zh-Hans 周一 / en·ja·ko 周日 / ar·fa 周六）、`orderedWeekdays()`、`gridOffset(month)`、`weekdayLabel(dateText)`、`monthShort(month)`；日历表头、空位、选中日星期、报表近 6 月标签全部改走这些函数。月份短名一律读语言包，不依赖 `Intl`（App 端常缺）。复数沿用 `tn(key, n)`，英文为 `zero \| one \| many` 三段。 |
| 步骤 7 Tier 扩容 | 部分完成 | Tier1 的 zh-Hans / zh-Hant / en / ja / ko 已上线（截至 2026-12-02 为 **993 key × 5**，含 P3 的 ledgers / splits / templates / debts / goals / fx / tags 与 AI 记账的 `ai.*` 段落）；Tier2（es/fr/de/pt-BR/ru）与 Tier3（ar 等）未开始。 |
| 步骤 8 包体验收 | 完成（脚本化） | `scripts/check-frontend.mjs` 的「包体预算」段：mp-weixin ≤ 2048KB（微信主包硬限）、web/app ≤ 6144KB、单语言 JSON ≤ **50KB**（90% 预警）。实测 web 1017.8KB / mp-weixin 733.8KB / app-android 870.8KB，语言包 216.8KB（5 语言，最大 ja 48.3KB），全部达标。 |

单测（`scripts/test-frontend.mjs`，81 checks）覆盖：键盘四则/百分比/除零、周起始日映射、表头轮转顺序、2026-07/2026-11 的空位差异（周一开头 vs 周日开头）、星期取值、月份短名与非法月份兜底、`shiftDate` 跨月/跨年/闰日、英文复数三段。

## 后续扩容（2026-12-01 起）

| 批次 | 语言 | 预估 | 备注 |
| --- | --- | --- | --- |
| Tier 2 | `es` `fr` `de` `pt-BR` `ru` | 5–8 工作日 | 德语/俄语长度膨胀 30–40%，需复查按钮与底栏标签 |
| Tier 3 | `it` `tr` `vi` `th` `id` | 5–8 工作日 | 泰语无空格、越南语变音，行高要放宽 |
| RTL 单独批 | `ar` | 3–5 天 | 全局 `direction`、镜像图标、金额用西文数字、周起始日周六 |

每批的固定动作：

1. 补 `i18n/messages/<locale>.json`，从 `zh-Hans.json` 复制并整段替换（key 一个不动）；
2. `SUPPORTED_LOCALES` 加值，「我的」页语言行自动出现，无需改页面；
3. `node scripts/check-frontend.mjs` 校验 key 对齐、占位符空格、单语言 ≤50KB；
4. H5 切换实测 + 三端编译（HBuilderX 登录后）；
5. 新页面若新增 key，先在 `zh-Hans` 定稿，再同步其余语言。

维护规则：

- 新增中文文案必须同时补 5 份语言包，否则检查失败；
- 占位符之间的空格是语言相关的，逐语核对（韩语 `{entries}{kind}` 曾渲染成 `3건지출`）；
- `error` 段必须真正嵌套（`error.account.not_found` 而不是键名里带点），否则子错误码永远命不中；
- 单语言超过 50KB 时先查域内重复措辞（AI 文案已瘦身过一轮），再考虑按域拆文件懒加载。
