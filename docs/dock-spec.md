# 底栏规范（Dango Dock Spec）

自定义底栏 `dango-frontend/components/DangoTabBar.uvue` 的尺寸、材质与适配规则。
所有数字都来自真机/模拟器实测（iPhone 16 视口 393 × 754 @dpr2，微信开发者工具；横屏 754 × 393）。
改动底栏后跑 `node scripts/check-frontend.mjs`（关键 CSS 契约）与 `_tools/dock-verify.mjs`（几何回归）。

## 1. 结构

```
.tabbar-host            ← 贴底锚点，padding-top 40rpx 给「＋」让位，overflow: visible
└── .tabbar-wrap        ← 透明定位层：只吃左右/底部安全区，不铺背景、不做模糊
    └── .tabbar         ← 悬浮液态玻璃胶囊
        ├── .dock-glint ← 顶边内侧的镜面高光条
        └── .tabbar-inner ← 4 个 tab + 中间 20% 留白
└── .tab-plus           ← 圆形液态玻璃「＋」，压住胶囊上沿
```

关键约束：**host 与 wrap 都必须 `overflow: visible`**，「＋」向上冒出胶囊上沿，任何一层裁剪都会把它削平（历史 bug）。「＋」独立于 wrap 之外，压在胶囊上沿并向上突出。

四 tab 版：首页 / 账单 / ＋ / 报表 / 我的 五格等分，「＋」落在 40%–60% 留白上，不压任何文字。

## 2. 尺寸与间距

| 项 | 值 | 说明 |
|---|---|---|
| 胶囊位置 | 左右贴安全区，底部贴安全区 | `padding: 0 max(24rpx, env(safe-area-inset-right)) max(env(safe-area-inset-bottom) - 11px, 10px) max(24rpx, env(safe-area-inset-left))` |
| 胶囊圆角 | 999rpx | 全圆角悬浮胶囊，不是贴边底板 |
| 胶囊描边 | 2rpx `--glass-edge` | 亮边；比旧版 1rpx 更像玻璃厚度 |
| 胶囊高度 | min-height 116rpx / 实测 71px | 字体放大时允许多行撑高 |
| tab 项命中区 | min-height 96rpx，实测 45 × 57px | ≥ 44px 触控下限 |
| 「＋」直径 | 128rpx | 圆形玻璃底盘，浮在胶囊上沿 |
| 横屏 | 胶囊 `max-width: 680rpx` 居中 | 平板/横放手机不拉满 |

实测距离（竖屏 393 × 754）：胶囊底边距屏幕底 23px（= 34pt 安全区 − 11px），手机 Home 指示条不压住胶囊。
无安全区机型（Android 手势条 / H5）`env()` 为 0，间距落到兜底 10px。

## 3. 材质（液态玻璃）

玻璃胶囊和「＋」使用同一套材质：**透明底 + 渐变高光 + 亮边 + 内阴影折光 + 贴地投影**，三端均不使用 `backdrop-filter`。旧版全宽磨砂底板 `--canvas-glass` 已移除。

| 变量 | 用途 | 浅色 | 深色 |
|---|---|---|---|
| `--surface-glass` | 透明基底 | `rgba(226, 244, 238, 0.82)` | `rgba(20, 31, 27, 0.82)` |
| `--glass-sheen` | 顶部高光 / 高光条 | `rgba(255, 255, 255, 0.76)` | `rgba(255, 255, 255, 0.20)` |
| `--glass-body` | 中部玻璃体 | `rgba(255, 255, 255, 0.14)` | `rgba(255, 255, 255, 0.04)` |
| `--glass-glow` | 底部折光 | `rgba(255, 255, 255, 0.40)` | `rgba(255, 255, 255, 0.14)` |
| `--glass-edge` | 亮边 / 上缘镜面 | `rgba(255, 255, 255, 0.90)` | `rgba(255, 255, 255, 0.34)` |
| `--glass-shadow` | 悬浮投影 | `rgba(7, 38, 28, 0.22)` | `rgba(0, 0, 0, 0.40)` |
| `--brand-glass` | 激活 / 按压玻璃底 | `rgba(11, 166, 114, 0.14)` | `rgba(53, 208, 160, 0.18)` |

- 胶囊：`background-image: linear-gradient(180deg, var(--glass-sheen), var(--glass-body), var(--glass-glow))`；
- 内阴影：`inset 0 2rpx 3rpx var(--glass-edge)` 做上缘 specular，`inset 0 -6rpx 14rpx var(--glass-glow)` 做底部折光；
- 投影：`0 12rpx 28rpx var(--glass-shadow)`，不靠模糊背景把胶囊从页面上托起；
- `.dock-glint`：胶囊顶边内侧一条 `8rpx` 高光，`linear-gradient(90deg, var(--glass-body), var(--glass-sheen), var(--glass-body))`，给玻璃「被光扫过」的液态感；
- 激活 tab：`--brand-glass` 玻璃底 + 内阴影高光，不再用实心 `--brand-tint`；按压态同样用 `--brand-glass`；
- 「＋」：与胶囊同材质，`2rpx` 亮边 + 内高光 + 投影，`＋` 文字用 `--brand-deep`；
- 三端一致：没有 `backdrop-filter`，也就不需要 `#ifdef MP-WEIXIN` 实色降级。

## 4. 适配

- **安全区**：四边都吃 `max(24rpx, env(safe-area-inset-*))`（左右横屏刘海机型才不压 tab）。
- **字体放大**：胶囊靠 `min-height` + 自动换行撑高，不截断标签（1.4× 字号实测 79px 高、标签 14.67px）。
- **RTL**：`isRtl(locale)` 为真时给 `tabbar-inner` 打 `flex-direction: row-reverse`，标签基线不动。
- **横竖屏切换**：`refreshLayout()` 用 `uni.getSystemInfoSync().windowWidth > windowHeight` 判定，`uni.onWindowResize` 兜底重算。
- **按压反馈**：每个 tab 都有 `hover-class="tab-item-hover"`，`hover-stay-time 70`。
- **四格等分**：`.tab-item` 各 `flex: 1` + `.tab-plus-slot { width: 20% }` → 4 个 tab 各占 20%，留白正好落在 40%–60%，`left: 50%` 的「＋」压在留白上。**tab 数必须为偶数**：3 个 tab 时留白只能落在 26.7%–46.7%，加号无论放哪都会盖住中间那格（历史 bug，2026-12-11 修）。
- **页面切换**：tab 用 `uni.redirectTo`（保留返回栈语义），不用 `reLaunch`（会销毁全部页面栈）。
- **底部占位**：`.tabbar-host` 的 `padding-top: 40rpx` 是给「＋」让位的，页面容器必须留 `padding-bottom`（`.page` 为 260rpx），否则最后一条流水会被底栏压住。

## 5. 可达性

uni-app x 蒸汽模式下通用 `view` 没有 `aria-label` / `ariaRole`（证据：`@dcloudio/uni-h5/dist-x-vapor/uni-h5.es.js` 里 `ariaLabel` 只出现在 map marker 组件的 props），所以不做 aria 伪装，靠：

1. 可见文字标签（5 种语言均已本地化）；
2. 命中区 ≥ 44 × 44px；
3. 按压态（可见 + 触感式反馈）。

## 6. 验收清单

- [ ] `.tabbar-host` 有 `padding-top: 40rpx` 且 `overflow: visible`
- [ ] `.tabbar-wrap` 透明、`overflow: visible`，只保留安全区 padding
- [ ] 底部 padding 用 `max(env(safe-area-inset-bottom) - 11px, 10px)`
- [ ] `.tabbar` 与 `.tab-plus` 使用 `--surface-glass` + 三段渐变 + `--glass-edge` 2rpx 描边 + `--glass-shadow` 投影
- [ ] 全文件不出现 `backdrop-filter` 与 `--canvas-glass`
- [ ] 四个 tab 都有 `hover-class`
- [ ] `App.uvue` 的 `page` / `.theme-light` / `.theme-dark` 三处均定义全部玻璃令牌
- [ ] `node scripts/check-frontend.mjs` 全绿（含底栏安全区 / min-height / 横屏 / RTL / 液态玻璃 / 加号不裁剪契约）
- [ ] `node _tools/dock-verify.mjs` 四场景（竖屏 / 横屏 / 字体放大 / RTL）全过，`labelClipped=false`
