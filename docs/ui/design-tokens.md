# 团子账本 · ColorOS 风格设计代币（v1）

> 适用范围：`dango-frontend` 全部 **21 个页面**（27 个 `.uvue`，含 5 个组件）+ `App.uvue` 全局样式。
> 现状（2026-12-01）：字号已从 23 档收敛为 **13 档白名单**，由 `scripts/check-frontend.mjs` 强制；触控热区统一 ≥88rpx。
> 参考取向：ColorOS 14/15 的「流体、大字号、留白、柔光阴影、胶囊控件」语言；品牌绿相保留，色号焕新为更清透的现代绿。
> 验收截图：`docs/ui/preview/coloros/step3-*.png`（390×844 @2x，H5 产物实测）。

---

## 1. 色板（唯一来源，硬编码于各页 style 段）

| 代币 | 色号 | 用途 | 对比度（实测） |
| --- | --- | --- | --- |
| canvas | `#F4F7F5` | 页面底色、pages.json backgroundColor / navigationBarBackgroundColor | — |
| surface | `#FFFFFF` | 卡片、胶囊搜索框、keypad sheet、dock | — |
| surface-2 | `#F0F4F2` | 次级填充：金额 chip、日期/币种 chip、细分小类带、月切换圆钮、重算卡、分配条底轨 | — |
| surface-2-0 | `rgba(240,244,242,0)` | surface-2 的**透明端**，只用于以 surface-2 为底的容器内部横向渐隐 | — |
| brand | `#0BA672` | 填充专用：预算进度条、分配条、热力/强调块 | 3.13 on white（不作正文） |
| brand-deep | `#057A52` | **所有绿色文字**：金额收入、链接、菜单值、页签激活文字 | 5.37 on white · 4.98 on canvas · 4.82 on mint |
| brand-light | `#3FCB98` | 图表渐变亮端、装饰 | — |
| ink | `#0F1A17` | 主文本、大数字 | 17.79 on white / 16.49 on canvas |
| ink-2 | `#58665F` | 次级文本、说明、副标题 | 6.03 on white / 5.44 on surface-2 |
| ink-3 | `#5F6E68` | 三级文本（单位、计数、时间戳） | 5.36 on white / 4.83 on surface-2 |
| hairline | `rgba(12,60,46,0.07)` | 1rpx 分隔线、卡片描边 | — |
| expense | `#C63F2D` | 支出金额文字 | 5.06 on white / 4.69 on canvas |
| expense-fill | `#E0523F` | 柱状图/趋势图渐变填充（非文字） | — |
| hero 渐变 | `120deg, #DFF7EC → #DDF0F6 → #F1EAFB` | 首页 hero、净资产 hero、我的页 profile hero | 正文墨色 15.8+ |
| CTA 渐变 | `135deg, #0A8757 → #07664A` | 主按钮 | 白字中段 ≈4.8–5.0 |
| 快捷键盘 sheet | `#FFFFFF` + 向上双层阴影 | edit 页数字键盘 | — |
| tone-0…5 | `#FCE9EC / #FBF2DD / #E6F7E9 / #E4F0FA / #F1EBFB / #F7F0E1` | 分类图标底座、账单图标底座 | — |
| 语义底色 | 支出 `#FCE9EC` · 收入 `#E6F7E9` · 转账 `#E4F0FA` | 账单行图标圈 | — |

**规则**
- 绿色只用作「填充」或「深绿文字」，`#0BA672` 不再直接当正文颜色（对比度不足）。
- 支出红分两支：文字 `#C63F2D`，图形 `#E0523F` + `#F7A08E` 渐变。
- 暗色模式已实现（见 §10）：全部色值改为 CSS 变量 `var(--x)`，由 `.theme-light` / `.theme-dark` 两套变量覆盖，页面不再硬编码色号（唯一例外是分类色板数据 `#F2A6B7` 等）。

## 2. 字号与字重

**硬规则：全项目只允许 13 个字号**（`scripts/check-frontend.mjs` 白名单，出现其他值即 FAIL）：

```
20  22  24  26  28  30  32  36  40  44  56  60  76   (rpx)
```

历史遗留的 21 / 23 / 25 / 27 / 34 / 38 / 42 / 52rpx 已在优化批次③ 全部改到相邻档位。

| 尺寸 | 字重 | 典型位置 |
| --- | --- | --- |
| 76rpx | 700，letter-spacing -1rpx | 首页本月支出、净资产合计（`.hero-num`） |
| 60rpx | 700，-1rpx | 报表汇总金额 |
| 56rpx | 700 | 列表页汇总支出、空态 emoji、「＋」符号 |
| 44rpx | 700 | 页面标题、卡片主数字（`.page-title` / `.brand-title`） |
| 40rpx | 700 | 月份标题、栏目标题、我的页用户名 |
| 36rpx | 700 | 二级标题、年度报告数字块、导入页标题 |
| 32rpx | 600 | 卡片内中等数字、菜单标题 |
| 30rpx | 600 | 列表行金额（`.amount`）、按钮文字 |
| 28rpx | 400/500 | 正文、账单标题、表单值（使用最广） |
| 26rpx | 400 | 分段控件、文本按钮、次级操作 |
| 24rpx | 400 | 次级说明（`.muted` / `.page-sub`） |
| 22rpx | 400 | 分类名、时间戳、元信息（`.tiny`） |
| 20rpx | 500（激活 600） | 底栏文字、最弱计数（`.micro`） |

- 金额、日期统一 `font-variant-numeric: tabular-nums`（H5 / 微信 / Android 均实测生效）。
- 新增字号必须先扩白名单并复查所有页面，禁止就地写非白名单值。

## 3. 圆角

| 代币 | 值 | 用途 |
| --- | --- | --- |
| radius-card | 40rpx | 卡片 |
| radius-hero | 48rpx | 渐变 hero、profile 卡 |
| radius-sheet | 44rpx（仅上两角） | keypad sheet |
| radius-icon | 30rpx（88rpx 底座） | squircle 图标 |
| radius-icon-sm | 22rpx（64rpx 底座） | 小图标 |
| radius-pill | 999rpx | 胶囊：seg、搜索框、chip、月切换、dock |
| radius-fab | 56rpx（112rpx） | FAB / 日历悬浮按钮 |
| radius-day | 22rpx | 日历日格 |

## 4. 间距与容器

- `.page`：`40rpx 32rpx 260rpx`（底部 260rpx 为胶囊 dock + 安全区预留；页面若自己覆盖 `padding` 必须保留底部 260rpx，`splits` 页曾因写成 `40px` 被底栏压住）。
- `.page-fill`：固定在每个页面首子节点的铺满层（`position: fixed` + `var(--canvas)`），解决滚动溢出区露白。
- `.card`：`padding 34rpx`，`margin-bottom 24rpx`。
- 行内节奏：列表行 `18rpx 0`；表单行 `min-height 96rpx`；菜单行 `min-height 108rpx`。
- 区块标题与内容之间 16–24rpx；hero 内上下 40/38/34rpx。

## 5. 阴影（双层柔光，避免硬投影）

- 卡片：`0 6rpx 20rpx rgba(11,120,86,0.05)` + `0 24rpx 64rpx rgba(11,120,86,0.08)`
- hero：`0 10rpx 30rpx rgba(11,120,86,0.06)` + `0 32rpx 80rpx rgba(11,120,86,0.09)`
- CTA：`0 10rpx 24rpx rgba(11,166,114,0.28)` + `0 20rpx 48rpx rgba(11,120,86,0.14)`
- FAB（白底绿图标版）：`0 6rpx 16rpx rgba(11,120,86,0.09)` + `0 20rpx 46rpx rgba(11,120,86,0.12)`，白底 `--surface` + 8rpx canvas 切槽，图标 `--brand-deep` 54rpx/500
- 底栏 dock：白底 + `0 8rpx 24rpx rgba(11,120,86,0.06)` + `0 24rpx 56rpx rgba(11,120,86,0.10)` + 1rpx hairline 描边。

## 6. 组件规范

- **分段控件 seg**：track `#F0F4F2` pill，`padding 6rpx`；item 圆角 999rpx、`padding 14rpx 0`、字号走 §2 白名单（26rpx）`#58665F`，切换有 0.22s 背景/文字过渡；激活 `#FFFFFF` 白底 + 600 字重 + `#057A52` 文字 + `0 4rpx 14rpx rgba(11,120,86,0.08)`。
- **按钮**：主按钮（各页自行给高 88–92rpx）圆角 999rpx、CTA 渐变 + 兜底 `#057A52`、白字 30rpx 600、`0 10rpx 26rpx rgba(11,166,114,0.28)`；次按钮 `#E6F7E9` 底 + `#057A52` 字 28rpx；文本按钮无底色 26rpx。
- **胶囊 dock**：`left/right 24rpx`、`bottom 20rpx`、高 116rpx、圆角 999rpx、白底；tab-item 高 96rpx、激活 `#E6F7E9` + `#057A52`；中间 FAB 120rpx 上浮 `bottom 42rpx`，白底 + 8rpx canvas 描边形成「切槽」，`＋` 用 `--brand-deep` 绿字 54rpx/500（不再是绿色渐变实心 + 白字）。
- **keypad sheet**：白底、上圆角 44rpx、`padding-bottom calc(34rpx + env(safe-area-inset-bottom))`；键位显式 `height: 84rpx`（≈44px 命中区，不靠 padding 撑高），金额显示走 §2 白名单。
- **日历**：日格 96rpx 高、圆角 22rpx；热力用支出红低透明度叠加：低 `0.09`、中 `0.16`、高 `0.26`；选中格 `#E6F7E9` + `#0BA672` 2rpx 描边。
- **柱状图**：列表页 `Math.round(Math.sqrt(expense)/Math.sqrt(max)*96)`（最小 8rpx），避免单日大额压平其余日期；报表趋势柱 26rpx 宽、圆角 8rpx。

## 7. 动效

- 现有实现仅用 `transition`（H5 实测生效）。禁止引入 keyframe 长动画与骨架屏；Sheet 出现用位置过渡，时长 ≤0.3s。

## 8. 可访问性（WCAG AA）

- 正文/小字全部 ≥4.5:1，已在上表实测记录；`#C63F2D` 在 `#FCE9EC` 语义底色上为 4.34:1，用于加粗金额，属可接受边界，如需严格 AA 可改 `#BF3A29`。
- 触控热区 ≥88rpx；底栏与 FAB 均已满足。
- 单位、计数等三级信息不承载唯一关键信息（例如「16 笔」在报表中另有文本出现）。
- 校验脚本：`node _tools/contrast.mjs`（工作区根目录下的 `_tools` 为本地工具，不随仓库分发）。

## 9. 未做 / 后续

- 暗色模式已在 H5 实测通过（§10）；App 端 `uni.onOsThemeChange` 与 `setNavigationBarColor` 尚未在真机验证。
- 语言行与主题行已合并到「我的」页同一张菜单卡，原「主题行被底栏遮挡」问题随布局调整消失（真机未复验）。
- 底栏与快捷入口仍沿用原 `static/tabbar/*.png` 与 emoji 图标，未替换为白色剪影或矢量图标集。
- 日历热力目前按相对金额档位分三档，未做分位数自适应；跨月数据极不均时档位会集中在同一档。
- 无 UI 组件库依赖，所有组件为页面内自绘。

## 10. 暗色模式（跟随系统 + 手动三档）

**机制**：App 蒸汽模式不支持后代选择器（元素选择器仅 page 可用），因此换肤采用「同元素挂 class + CSS 变量继承」——每个页面根节点 :class="themeClass"，`.theme-light` / `.theme-dark` 在同一元素上覆盖同名变量，子元素全部通过 var(--x) 继承取值。另在每个页面首子节点插入 `.page-fill`（position: fixed 铺满 + background: var(--canvas)）解决溢出区底色。

**控制入口**：`utils/theme.ts` 导出 THEME_MODES = ['auto','light','dark']、getMode() / setMode(mode)、themeClass（computed）、initTheme()、syncChrome()、readOsDark()、watchOsTheme()、stopWatch()。storage key `app.themeMode`，默认 auto。H5 用 matchMedia('(prefers-color-scheme: dark)') + addEventListener('change')，非 H5 用 uni.getSystemInfoSync() 的 osTheme/theme/appTheme + uni.onOsThemeChange。syncChrome() 同步原生导航栏颜色（H5 额外写 document.documentElement/body 底色）。入口：我的页语言卡内的「主题」行 → uni.showActionSheet 三档。

| 代币 | 浅色 | 深色 | 用途 |
| --- | --- | --- | --- |
| canvas | #F4F7F5 | #0E1211 | 页面底色 |
| surface | #FFFFFF | #171E1B | 卡片、dock |
| surface-2 | #F0F4F2 | #202825 | 次级填充、seg track |
| elev-1 | — | #2A3430 | seg 激活项 |
| brand-tint | #E6F7E9 | #15281F | 激活胶囊、选中日格 |
| ink | #0F1A17 | #E9F2EE | 主文本 |
| ink-2 | #58665F | #A9BAB3 | 次级文本 |
| ink-3 | #5F6E68 | #93A79F | 三级文本 |
| brand（填充） | #0BA672 | #35D0A0 | 进度条、分配条 |
| brand-deep（文字） | #057A52 | #52D6A4 | 绿色文字/链接 |
| expense | #C63F2D | #FF8F7C | 支出金额文字 |
| expense-fill | #E0523F | #FF7A66 | 柱状图/趋势填充 |
| hero 渐变 | #DFF7EC→#DDF0F6→#F1EAFB | #11241E→#0F2027→#191630 | hero / profile |
| hairline | rgba(12,60,46,0.07) | rgba(214,240,229,0.12) | 分隔线 |
| 阴影 | rgba(11,120,86,0.05/0.08) | rgba(0,0,0,0.35~0.60) | 双层柔光 |
| tone-0…5 | #FCE9EC/#FBF2DD/#E6F7E9/#E4F0FA/#F1EBFB/#F7F0E1 | #3A1D22/#32280F/#15281F/#152436/#241E38/#2F2612 | 图标底座 |
| 日历热力 | rgba(224,82,63,0.09/0.16/0.26) | rgba(255,122,102,0.16/0.28/0.42) | 日格叠加 |
| CTA 渐变 | #0A8757→#07664A | 同左（保证白字 ≥4.8） | 主按钮 |
| FAB 底色 / 图标 | #FFFFFF / #057A52 | #171E1B / #52D6A4 | 底栏中间凸起按钮 |

**实测（H5 产物，Edge headless + CDP）**：深色下 .page 背景 rgb(14,18,17)、文字 rgb(233,242,238)、卡片 rgb(23,30,27)、document.body 同步深底；界面切「浅色/深色」无需刷新即时生效并写 storage；auto 档下用 CDP 模拟 prefers-color-scheme dark/light 分别得到 theme-dark / theme-light 与对应底色。

验收截图：`docs/ui/preview/dark/`（dark-8 页 + dark-theme-sheet + light-switched-mine + dark-index-runtime-switch + auto-system-dark/light-index）。---

## 1.1 横向渐隐（.hscroll-fade）必须与容器底色同色

横滑行右缘的渐隐是一条 56rpx 宽的 `linear-gradient`，它的作用是把内容"擦"进底色。所以：

- 容器底色 = `--surface`（白）→ 渐隐用 `linear-gradient(90deg, var(--surface-0), var(--surface))`；
- 容器底色 = `--surface-2`（灰带，如 `.sub-block`）→ 必须换成 `linear-gradient(90deg, var(--surface-2-0), var(--surface-2))`。

**踩过的坑**：细分小类带原本底色是 `--brand-tint`（浅绿），但渐隐仍是白→白，于是绿带上被啃出一块高度略小于带子的**白色方块**，看起来像"标签背景色走形"。同理，任何给容器换底色的改动都必须同步换渐隐的两端，否则色带里一定出现白块。

这条已由 `scripts/check-frontend.mjs` 强制：解析 `.sub-block` 的 `background-color: var(--x)` 与其内部 `.hscroll-fade` 渐变里最后一个 `var()`，两者必须相等；`--surface-2-0` 还要求 `.theme-light` / `.theme-dark` 双份定义。

## 1.2 胶囊控件：高度管热区，横向管形态

胶囊（chip / sub-chip / preset-chip / tag-chip）的**纵向尺寸只由 `min-height: 40px` 决定**，横向才用 padding：

```
.sub-chip { display: flex; flex-direction: row; align-items: center; padding: 8rpx 34rpx; min-height: 40px; }
```

**踩过的坑**：为了把热区凑到 40px 曾经把纵向 padding 加大到 22rpx，结果 2 字中文胶囊变成 67×40 的近圆球，看起来像"标签变形"。正确做法是纵向留空交给 `min-height`（flex 居中），横向 padding 给足 30–34rpx，2 字中文实测 67×40，是正常的横长胶囊比例。


