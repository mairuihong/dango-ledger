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

## 5. 阴影（单层紧凑，三端一致）

> 2026-12 修订：微信小程序渲染层不认「大模糊 + 大偏移」的第二层阴影，双层写法在小程序上只剩第一层，
> 卡片下方留下一道 23px 左右、边界生硬的灰带（账单页会把「已经到底了」压进带里）。
> 现在统一改成**单层紧凑阴影**，H5 / 小程序 / App 外观一致；需要「浮起」的层次交给 hairline 描边 + 白色底。

- 卡片：`0 3rpx 12rpx var(--shadow-2)`（≈0.06 alpha，带宽 ≤13px）
- hero：`0 4rpx 16rpx var(--shadow-3)`
- sheet（键盘 / 抽屉，向上投影）：`0 -1rpx 0 var(--hairline-weak), 0 6rpx 18rpx var(--shadow-2)`
- CTA：`0 10rpx 26rpx var(--glow-1)`（品牌绿光晕，保留单层）
- FAB（白底绿图标版）：`inset 0 1rpx 0 var(--glass-edge), 0 6rpx 16rpx var(--shadow-5)`，白底 `--surface` + 8rpx canvas 切槽，图标 `--brand-deep` 54rpx/500
- 底栏 dock（液态玻璃）：透明底 `--surface-glass` + 三段渐变 + `inset 0 2rpx 3rpx var(--glass-edge)` 上缘高光 + `inset 0 -6rpx 14rpx var(--glass-glow)` 底部折光 + `0 12rpx 28rpx var(--glass-shadow)` 悬浮投影 + 2rpx `--glass-edge` 亮边；不使用 `backdrop-filter`。
- 记账键盘：`0 -4rpx 16rpx var(--shadow-3)`
- 分隔线（拖拽把手等需要「重一点」的线）：`--line-strong`（浅色 rgba(12,60,46,0.16) / 深色 rgba(214,240,229,0.20)）。
- 规矩：不要再用「offset + blur ≥ 60rpx」的第二层阴影；卡片下方留白 ≥40rpx 才允许放提示文字（见 `.bottom-tip`）。

## 6. 组件规范

- **分段控件 seg**：track `#F0F4F2` pill，`padding 6rpx`；item 圆角 999rpx、`padding 14rpx 0`、字号走 §2 白名单（26rpx）`#58665F`，切换有 0.22s 背景/文字过渡；激活 `#FFFFFF` 白底 + 600 字重 + `#057A52` 文字 + `0 4rpx 14rpx rgba(11,120,86,0.08)`。
- **按钮**：主按钮（各页自行给高 88–92rpx）圆角 999rpx、CTA 渐变 + 兜底 `#057A52`、白字 30rpx 600、`0 10rpx 26rpx rgba(11,166,114,0.28)`；次按钮 `#E6F7E9` 底 + `#057A52` 字 28rpx；文本按钮无底色 26rpx。
- **胶囊 dock**：悬浮液态玻璃胶囊，高 116rpx、圆角 999rpx、左右/底部吃安全区；tab-item 高 96rpx、激活 `--brand-glass` 透明玻璃底 + 内高光 + `--brand-deep` 文字；`.dock-glint` 顶边内侧 8rpx 镜面高光；中间「＋」为 128rpx 圆形玻璃底盘（同材质），`bottom` 为安全区 + 36rpx，`＋` 用 `--brand-deep` 56rpx/500。完整材质见 `docs/dock-spec.md` §3。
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
| 阴影 | rgba(11,120,86,0.05~0.09) | rgba(0,0,0,0.35~0.60) | 单层紧凑（见 §5） |
| line-strong | rgba(12,60,46,0.16) | rgba(214,240,229,0.20) | 需要更实的分隔线/把手 |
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



## 1.3 标签 chip：胶囊形态，上下紧凑

记账页「备注 / 日期 / 账户」行（`.meta-row`）里的 chip 与小类 chip、模板 chip、标签 chip 统一是**胶囊**（999rpx 全圆角），纵向靠 height 定高，横向靠 padding：

```
.chip { height: 52rpx; max-width: 180rpx; padding-left: 14rpx; padding-right: 14rpx; border-radius: 999rpx; }
```

- 弯角令牌 **999rpx**（胶囊）。写成 14rpx 之类的固定圆角就是设计倒退，契约会拦。
- 纵向尺寸只由 `height` 决定，文字靠 `line-height` 居中；不要用上下 padding 撑高度（2 字 chip 会被挤成球）。
- 备注输入框 `flex: 1; min-width: 0`，右侧日期/账户 chip 一律 `flex-shrink: 0`；chip 文字单行省略（`text-overflow: ellipsis`），转账三枚 chip 在 320px 宽也不溢出。整行固定在键盘面板内、金额上方，不再放键盘外的元信息卡。
## 1.4 日期选择：自绘日历，禁止原生 picker

记账页的日期是**自绘日历面板**（底部 `sheet`，内含 `.cal-sheet`）：

- 7 列栅格必须锁 `width: 14.2857%`；用 `flex: 1` 在 31 天的月份会被挤成 8 列、错一行。
- 首日按 locale 走 `orderedWeekdays()`（中文周一开头，en/ko 周日），不写死。
- 翻月箭头用 `.cal-nav-chevron` 自绘 V 形（14rpx 方块 + 上/右边框，左 `translateX(4rpx) rotate(-135deg)`、右 `translateX(-4rpx) rotate(45deg)`），不用 `‹/›` 字体字符：系统字体的左右边距会让箭头在圆形按钮里偏心，三端偏移量还不一样。
- 今天用 `--brand-deep` 加粗、选中日 `--brand` 实底 `--on-brand` 文字。
- 底部快捷项固定「前天 / 昨天 / 今天」三枚，分别传 `pickCalDay(-3/-2/-1)`，内部走 `shiftDate(localDate(), day + 1)`，跨月/跨年正确；「今天」用 `--brand` 实底强调，三枚等分、`min-height: 44px`。
- `.cal-sheet` 底部必须 `padding-bottom: calc(40rpx + env(safe-area-inset-bottom))`（先写 `40rpx` 兜底），否则 iPhone home indicator 会压住快捷项；实测小程序安全区 54px、H5 无安全区 20.8px。
- 选完立即回填 chip（`MM-DD`）并关面板；不许闪、不许二次确认。

**为什么要自绘**：原生日期选择器在 H5 / 小程序 / App 三端外观完全由平台决定，暗色模式与圆角令牌都管不住，且选完会闪一下。契约 `scripts/check-frontend.mjs` 会拦原生日期选择器与缺 `.cal-grid` / `.cal-sheet` 的改动。

## 1.6 折叠式顶条与筛选九宫格

**顶条固定 + 动态让位**：列表类页面（首页 / 账单 / 报表）的顶条是 `position: fixed; top: <headTop>px` 的 `#page-topbar`，下方插一条 `.head-gap`（高度 = 顶条实测高度 + 8px）把内容顶下去。

- `headTop` 只在 H5 需要补原生导航栏高度：`// #ifndef MP-WEIXIN` 块里取 `uni.getSystemInfoSync().windowTop`（小程序 webview 视口本就在导航栏下，取 0）。
- uni 的 H5 `boundingClientRect()` 返回**相对 page body** 的坐标，`#page-root.top` 恒为 0，推不出导航栏高度——别用它算偏移。
- `measureHead()` 整段必须 try/catch：首帧前 `createSelectorQuery().exec()` 会抛 `Cannot read properties of null (reading parentElement)`，异常外泄会吃掉 `onPageShow` 后面的数据加载（页面显示 ¥0.00、列表空、让位恒 0）。
- **任何会改变顶条高度的动作都要调 `refreshHead()`**（80ms / 240ms 两次），否则 `.head-gap` 让位不足、下方内容被压住。实测：筛选计数从「筛选」变「筛选 · 1」多换一行，条高 190→221，不刷新就露出重叠。

**折叠按钮**：搜索行是 `.search-line`（flex row），左端 `.tools-hit`（76×84rpx，热区与行同高）+ 右侧 `.search-row{flex:1; height:84rpx}`。按钮在搜索框**外面**左侧，圆点 68rpx（`.tools-arrow`），展开显示 `▴`（`.tools-arrow-open` 用 `--brand-tint` 底 + `--brand-deep` 字），收起显示 `▾`。

- **收起时连搜索框一起收掉**：`.search-row` 加 `v-if="toolsOpen"`，同时给 `.search-line` 补 `.search-line-min`（`margin-bottom: 2rpx`）、给按钮补 `.tools-hit-min`（`height: 60rpx`）。收起态只剩一枚 ▾ 圆钮 + 右侧一行 `.tools-hint`（`搜索 · 筛选`，24rpx / `--ink-3`，点它同样展开），行高从 84rpx 降到 60rpx。
- 隐藏态不能靠后代选择器写（App 蒸汽模式不支持），必须用动态 class 挂在元素自己身上：`:class="{ 'search-line-min': !toolsOpen }"` / `:class="{ 'tools-hit-min': !toolsOpen }"`。
- 不要再把按钮绝对定位到月栏右端：那样收起态必须另造一行摘要才留住入口，等于凭空多一行高。收起后同时把筛选面板关掉（`toggleTools()` 里 `showFilter.value = false`）。
- 实测顶条高度：展开 190px / 收起 138px（上一版「搜索框常驻」是 155px，最早期带摘要行版本 133px）。收紧月栏上下 padding 还能再降 ~10px。

**筛选九宫格**（替代原生分类 picker）：

- 四列 `.cat-cell{width:25%}`；图标底座 76rpx / 圆角 26rpx / 3rpx 透明描边，选中换 `border-color: var(--brand-deep)`；底色按 `tone-0…5` 轮转（与记账页同一套）。
- 限高 `.cat-box`：`catBoxH = min(内容高, 348rpx)`，超出走 `scroll-view.cat-scroll[scroll-y]` + 底部 `.cat-fade` 渐隐（`--surface-0 → --surface`，与卡片同色）。不限高时 33 个一级分类铺 7 行，会把账户行和「重置 / 应用筛选」挤出屏外。
- `.cat-grid` 必须有 `padding-bottom: 44rpx`，让最后一行完全越过 40rpx 的渐隐层，否则末行常驻半透明。
- 到头判定：H5 的 `scroll-view` 不触发 `scrolltolower`，所以在 `@scroll` 里自己算 `scrollTop + 可视高 >= scrollHeight - 2`；可视高用 `windowWidth / 750` 折算（`uni.upx2px` 不保证各端可用），别用 `e.detail.clientHeight`（不存在）。
- 一级分类只写 `filterParentId`，二级 chips 出现后才可细化；点已选中的一级再点一次 = 清空。分类真正生效在「应用筛选」。

**筛选按钮行**：两枚 `.filter-btn{flex:1; height:76rpx; padding:0; margin:0; min-width:0; border-width:0; line-height:76rpx; border-radius:999rpx}`，第二枚补 `margin-left:16rpx`。少写 `padding:0/margin:0` 时 uni 的 button 默认内边距会把文字推偏，看起来不居中；首个按钮若也吃 `margin-left`，整行会右偏。

**字号白名单**：`scripts/check-frontend.mjs` 的 `FONT_SIZES` 只允许 20/22/24/26/28/30/32/36/40/44/56/60/76，写 34rpx 之类会 FAIL。

## 1.7 月份切换条：四页同一套尺寸

首页 / 账单 / 报表 / 预算四个页面的「‹ 2026年12月 ›」曾各不相同（箭头 60rpx 圆钮 / 72rpx 圆角 24rpx、标题 40rpx / 32rpx、条高 60 / 72 / 96rpx）。现统一到 `App.uvue` 全局样式，页面内不再各写一份：

| 类 | 值 |
| --- | --- |
| `.month-bar` | flex row 居中，`min-height: 88rpx` |
| `.hit-area` | 88×88rpx 热区（视觉元素保持原尺寸） |
| `.month-arrow` | 60×60rpx 圆钮，`border-radius: 30rpx`，`--surface-2` 底，flex 居中图标 |
| `.chev` | 14×14rpx 只留上/右两条 3rpx 边；`.chev-left` 转 `-135deg`、`.chev-right` 转 `45deg` |
| `.month-title` | 40rpx / 700 / `--ink`，`min-width: 240rpx` 居中 |
| `.month-center` | 纵向两行（账单页「2026年12月 + 月账单」） |
| `.month-gap` | `margin-bottom: 18rpx`（预算页不在固定顶条里，需要自己让位） |

- 箭头一律包在 `.hit-area` 里点击：60rpx 圆钮做热区不够 88rpx 可访问性下限。
- **箭头不要用字符 `‹` `›`**：这两个字形的墨迹在字框里偏左下，`text-align: center` + `line-height` 都只是居中字框、不是居中墨迹，三端还会因字体不同继续漂移。改用两条边 + `transform: rotate()` 画（`.chev`），H5 实测圆心与箭头中心差 −0.01px，小程序同图一致。
- **条高锁 88rpx**：账单页标题下方那行副标题（22rpx）刚好塞进 88rpx，四页实测一致（H5 390px 视口下都是 46px）。改其中一页的字号 / 内边距前先想清楚会不会把条撑高。
- 实测：H5 `{bar:46, hit:46, arrow:31, title:125×30}` 四页完全相同；小程序四页视觉一致（箭头 60rpx 圆钮、标题 40rpx）。
- 教训：页面局部若再声明同名 `.month-bar`（哪怕只加一个 `padding`），会与全局叠加成 96rpx，四页就又对不齐了 —— 新页面直接用全局类，需要额外间距就加 `.month-gap` 这类独立类名。

## 1.8 组件内的颜色类必须各写一份

`App.uvue` 的 `<style>` 对**页面**是全局的，对**组件**不穿透（小程序端尤其彻底）。所以 `TransactionRow.uvue` 这类组件里凡是靠全局类的颜色，都要在组件自身 `<style>` 内补一份同值定义，否则小程序端静默退回默认墨色：

- 已补：`.icon-circle` / `.icon-emoji` / `.tiny` / `.amount` / `.expense`(→ `--expense` 红) / `.income`(→ `--brand-deep` 绿) / `.transfer`(→ `--ink-2`)。
- `.amount` 的色调由 `amountTone` 计算：支出 `expense`、收入 `income`、其余（转账）`transfer` —— 这三个类名必须存在于组件作用域，否则金额永远是黑色。
- 症状对照：H5 金额本来是红/绿（全局类命中），小程序却是墨色——看到「同一份数据两端颜色不同」先查组件样式隔离。
- 反向检查：`grep -o "var(--[a-z0-9-]*)" *.uvue` 与定义的 `--x:` 求差集（本次审计出过 5 个未定义变量，`border-color: var(--x)` 未定义时会静默回退 currentColor）。

## 1.9 账单行左滑：内容位移，按钮预置在行尾

账单页 / 首页最近三日 / 报表日历 / 账单明细页，所有账单行都能左滑露出「编辑 · 删除」。实现集中在 `components/TransactionRow.uvue`，页面只接事件：

- 结构：`<view class="tx-swipe">` 里先摆操作条 `<view class="tx-actions">`（`.tx-act` 各 118rpx，中间 8rpx、右内边距 8rpx，合计 252rpx，右对齐绝对定位），再摆行本体 `.tx-row`，靠 `transform: translateX()` 位移。按钮不是后出现的，是被行本体盖住的。
- 位移基准：`ACTION_W = 252`（rpx），`rpx2px()` 用 `uni.getSystemInfoSync().windowWidth / 750` 换算，不要写死 px。
- 手势判定：`touchstart` 记起点，`touchmove` 第一帧决定轴（`|dx| >= |dy|` 才算水平，垂直直接 return 把滚动让给页面），水平位移夹在 `[openOffset, 0]`，`touchend` 以三成行程判定开/合（`offsetX < openOffset * 0.3`）——比半程更容易拉出，符合「右拉更明显」的诉求。
- 点击与滑动的冲突：`moved` 标记吃掉松手后补发的那次 click，**并在 260ms 后自动清掉**——否则滑完的第一下点击永远落空。行已打开时 click 只做收起，不跳转。
- 右侧 `›` 是第二个入口：外面套 `.tx-chevron-hit`（56×64rpx 热区），`catchtap` 调 `onChevron()` 直接把行推到 `openOffset`，再点一次收回；箭头在展开时变成 `‹`。`catchtap` 必须用 catch 而不是 bind，否则会冒泡到 `.tx-row` 弹出明细卡。
- `.tx-row` 必须自带 `background-color: var(--surface)` 与 `position: relative`：不透明底才能盖住按钮（与 `.card` 同色）。
- 按钮文字色不能写后代选择器（`.tx-act-del .tx-act-text` 在蒸汽模式无效），要在元素自身挂两个类：`class="tx-act-text tx-act-text-del"`。
- 点击 / 长按统一进明细卡：`TransactionRow` emit `select` 与 `hold`，四个宿主页都接同一个 `openDetail(tx)`，不再弹 `showActionSheet`；左滑按钮直接 emit `edit` / `delete`。
- 只读列表（回收站）没有左滑，仍用独立 `.trash-row`，不要套 `TransactionRow`。

## 1.11 账单明细卡：浮层必须压过底栏

- 组件：`components/TxDetailSheet.uvue`，四个宿主各挂一份，props `:visible="detailOpen"` + `:tx="detailTx"`，事件 `close/edit/delete/copy`。
- 层级：`.sheet-mask` 的 `z-index` 必须是 **120**。底栏 `.tabbar` 是 99、加号是 101，如果浮层写 80，底栏会盖在遮罩上，明细卡底部的「复制一笔」正好被切掉——这是实际踩过的坑。
- 结构：遮罩 `position: fixed; inset: 0`，`display: flex; justify-content: flex-end`；卡片从底部顶起，上圆角 36rpx，顶部 28rpx / 左右 32rpx / 底部 44rpx 内边距。
- 右上角固定两枚胶囊：删除（`--expense-fill` 白字）、编辑（`--brand` 白字），高 64rpx；点遮罩关闭，点卡片本体 `@click.stop` 不关闭。
- 卡片内所有颜色类（`.expense/.income/.transfer/.tone-*`）同样要在组件内自带副本，理由见 §1.8。
- 验证口径：H5 打开卡片后要能量到 `.copy-btn` 在视口内，且底栏不可点；截图里「复制一笔」必须完整可见。

## 1.10 账单明细页（pages/bills/bills）：只读流水，不带筛选

- 入口：报表页合计卡的支出/收入两栏（`openKind`）与图例行（`openCategory`）；参数 `month`、`kind`、`category_id | parent_category_id`、`title`。URL 里的中文标题要 `encodeURIComponent`，页面侧只在含 `%` 时再 `decodeURIComponent`（H5 已解码过一层，无条件解码会把 `%` 吃掉）。
- 另一个入口：报表页日历年视图下方「每月账单合计」的月份行（`openMonth`），只带 `month=YYYY-MM`，按整月展示明细。年视图上方 12 个月份格子只展示当月收支，不响应点击；下方每月合计按 12→1 月倒序。日历日 / 周视图下方的流水只用于原地切换日期，不再出现「明细」入口。
- 页面不算账：直接 `api.transactions.list(month, '', page, 100, filters)`，合计取本页返回的 `total`，分类合计取接口返回的金额聚合，不做客户端累加。
- 顶卡三段：分类名 + 月份，支出/收入合计（`.sum-value` + `:class expense/income`），笔数与「左滑账单可修改或删除」提示。
- 无筛选、无月份箭头：进来就是某个分类/某个方向的一段账，改范围回报表页换。

## 1.12 我的页：资料卡与账号操作顺序

- 已登录时头像、用户名、登录态说明必须包在 `<view class="card profile-card">` 里，不要再裸放在页面上；卡片内边距 `26rpx 30rpx`，头像 96rpx，左侧品牌浅底保持。
- 「账号」卡片的行顺序固定为：**账号安全 → 注销账户 → 退出登录**。注销账户用红色图标底（`.icon-circle.danger`）与红色标题（`.menu-title.danger-text`），副标题走 `mine.deleteAccountTip`；退出登录固定在最后一行。
- 注销账户不再单独做底部 danger 卡，避免和退出登录再次出现上下颠倒；点击后仍走 `confirmDeleteAccount` 的二次确认。

## 1.13 按钮：统一挂 .btn 基础类，居中由它兜底

三端 button 的默认盒子模型不一致，只写宽度 + 底色会在小程序端漂几像素：

- H5（uni-app x 蒸汽模式）的 `<button>` 会渲染出内层 `.uni-button-text`，默认 `text-align: center` + `padding: 0 14px`，文字天然居中。
- 小程序（微信）的 `<button>` 是**裸文本节点**，`display: flex` + `justify-content: flex-start` + `padding: 0 14px`。同一份页面样式在两端就是两套对齐模型（右侧 14px 内边距会把内容整体往左推）。

因此 `App.uvue` 提供一个全局基础类，所有 `<button>` 必须挂上（颜色、尺寸、圆角仍由 `.btn-primary` / `.btn-soft` / 页面类覆盖）：

```css
.btn {
  display: flex;
  flex-direction: row;
  align-items: center;
  justify-content: center;
  text-align: center;
  padding-left: 0;
  padding-right: 0;
  margin-left: 0;
  margin-right: 0;
  box-sizing: border-box;
}
```

- 写法固定为 `class="btn btn-primary xxx"`，`.btn` 在最前，便于页面类后置覆盖；`btn` 必须是一个独立类名（`class="btn-primary"` 不算，检查脚本按 `(^|\s)btn(\s|$)` 判定）。
- 脚本契约在 `scripts/check-frontend.mjs` 的「6.1 按钮」段：`.btn` 必须同时含 `display: flex` / `justify-content: center` / `align-items: center` / `padding-left: 0` / `padding-right: 0`，且全仓每个 `<button` 都要带 `btn` 类（当前 22 个）。
- `.form-btn`（`flex: 1; height: 88rpx; margin-left: 14rpx`）等全局类只管尺寸，不许在里面写对齐；页面自有类同理。
- 验收口径：H5 用 CDP 量「文字中心 − 按钮中心」应为 0；小程序量计算样式应返回 `justify-content: center` + `padding-left/right: 0px`，截图里按钮左右留白对称（`_tools/mp-btn2.mjs`）。

### 分组分隔线（.or-line）

卡片里两段并列动作之间用「细线 — 或 — 细线」，不要只留一个裸字（`<text>或</text>` 没有样式时会被压到卡片左边缘，看着像残留文本，用户实测提过）：

```html
<view class="or-line">
  <view class="or-rule"></view>
  <text class="or-text">{{ t('common.or') }}</text>
  <view class="or-rule"></view>
</view>
```

- `.or-line { display: flex; flex-direction: row; align-items: center; margin-top: 26rpx; padding-left/right: 6rpx }`；`.or-rule { flex: 1; height: 1rpx; background-color: var(--hairline) }`；`.or-text { margin: 0 18rpx; font-size: 22rpx; line-height: 30rpx; color: var(--ink-3) }`。
- 两侧线段靠 `flex: 1` 自动等长，居中由父级 `align-items: center` 保证；不要给 `.or-text` 加固定宽度，多语言（or / または / 또는 / ou）长短不一。
- 实测：H5 两段线各 142px、文字中心与卡片中心同为 195；小程序两段线各 145px、文字中心与卡片中心同为 196.5。
## 1.14 记账页：固定顶栏、分类标题账户与键盘内元信息

- 类型切换 `.type-bar#page-topbar` 固定在内容区顶端：H5 的 `barStyle` 用 `uni.getSystemInfoSync().windowTop` 顶到原生导航栏下，小程序/App `top: 0`；`.head-gap` 的高度由 `measureHead()` 量条高 + 12px 写回。页面显示、切类型时都要重测；`.edit-page` 取消全局 `.page` 的 40rpx 顶部内边距。
- 顶栏要紧凑：`.type-bar` 纵向 4rpx 内边距、`.seg-type` 4rpx、`.seg-type-item` 24rpx 字号 + 36px 固定高。页尾「触控热区下限」组里的 `.seg-item { min-height: 40px }` 会盖掉前面的单类规则，因此 `.seg-type-item` 的固定高要写在热区组之后（同一单类、后写覆盖），不要用 `.seg-type .seg-type-item` 后代选择器——App uvue 不支持。否则顶栏会回到 49px 左右。
- 支出/收入账户放在分类卡标题右侧 `.cat-head-right`：`.cat-account-chip` 最大宽 180rpx，未绑定用 `chip-soft`；无账户时在同一位置给软 chip 引导。账户不再占键盘上方的 `.meta-row`。`.chip-hit` 的 44px 热区下限同理：`.cat-account-hit` 的 32px 固定高必须写在 `.chip-hit` 之后，否则标题行仍是 44px。
- `.keypad` 内自上而下固定为：小类（`.sub-block.keypad-sub`）→ `.meta-row`（备注 flex:1 + 日期）→ `.keypad-head` → `.key-grid` → `.key-actions`。转账不渲染分类卡，转出/转入账户放进正文 `.transfer-card`；`.meta-row` 对三种类型都只剩备注 + 日期。
- `.meta-row` 的 chip 高 52rpx、最大宽 180rpx，文字单行省略；备注 `min-width: 0`。支出/收入/转账都只有日期一枚 chip。
- `.cat-box` / `.cat-vscroll` 不再固定 398rpx：保留 398rpx 首屏兜底，`measureCategoryHeight()` 用「keypad 顶 − cat-box 顶 − 20rpx」量出可用高度，同时写 inline `catBoxStyle`；键盘收起后自动变高，展开后变矮。
- 每次键盘收放、切类型、切大类、页面显示都要重测（80/120/260/360ms 两拍）；高度变化后再 `measureRows()`，否则底部渐隐判断用旧可视高度。
- `selectParent` / `selectParentOnly` 不许再写 `keypadOpen.value = false`；切换大类时键盘保持展开，小类行跟着换。
- 实测：H5 390×844 顶栏顶 44px、高 45.3px（原流式/初版 54.5px，省 9.2px），头卡账户区高 32px；320×700 顶栏 43.8px、账户区 131.2px 宽（账户 chip 76.8 + 管理分类 51，余量 3.4px，不重叠）；键盘展开 cat 262px / 收起 436px，keypad 顶 433.6 / 608.3，间隙约 10.6 / 11.3px；支出/收入/转账的键盘 meta 都只有日期一枚 chip。小程序 393 宽：顶栏 45px、让位 57px、头卡账户区 32px（账户 chip 93.5×27）、cat 188px、keypad 顶 309px；滚动 42px 后顶栏仍在 top 0。验收口径：顶栏不被 H5 原生导航盖住、滚动时不动、支出/收入账户在分类标题右侧、转账账户在正文卡、键盘 meta 只有日期、间隙 10–12px、切大类后键盘仍展开。
- 转账卡实测：小程序 393 宽卡片 361×156 位于 y=65，键盘顶 393；H5 390×844 卡片 356.8×160.3 位于 y=110.3，键盘顶 517.8；两种模式下键盘 meta 均只有 1 枚日期 chip。
