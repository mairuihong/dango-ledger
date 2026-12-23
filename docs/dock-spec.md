# 底栏规范（Dango Dock Spec）

自定义底栏 `dango-frontend/components/DangoTabBar.uvue` 的尺寸、材质与适配规则。
所有数字都来自真机/模拟器实测（iPhone 16 视口 393 × 754 @dpr2，微信开发者工具；横屏 754 × 393）。
改动底栏后跑 `node scripts/check-frontend.mjs`（关键 CSS 契约）与 `_tools/dock-verify.mjs`（几何回归）。

## 1. 结构

```
.tabbar-host            ← 页面底部占位，padding-top 40rpx 给「＋」让位，overflow: visible
└── .tabbar-wrap        ← 磨砂底板：贴左右边、贴屏幕底、吃安全区
    ├── .tabbar         ← 悬浮胶囊（半透明玻璃）
    │   └── .tab-item × 4
    └── .tab-plus       ← 中间凸起「＋」
```

关键约束：**host 与 wrap 都必须 `overflow: visible`**，「＋」向上冒出 28rpx，任何一层裁剪都会把它削平（历史 bug）。

四 tab 版实机效果（微信开发者工具，分类页）：账单 / 分类 / ＋ / 报表 / 我的 五格等分，「＋」落在 40%–60% 留白上，不压任何文字 —— 见 `ui/preview/dock/dock-4tab-categories.png`。

## 2. 尺寸与间距

| 项 | 值 | 说明 |
|---|---|---|
| 磨砂底板左右 | 贴边（0） | 视觉上盖住整条底边，只留左右上圆角 |
| 磨砂底板上圆角 | 24rpx | 只圆上方两角，下方贴屏幕边 |
| 底板内边距 | `0 24rpx max(env(safe-area-inset-bottom) - 11px, 10px)` | 底部安全区吃进来，非安全区机型兜底 10px |
| 胶囊高度 | min-height 116rpx / 实测 71px | 字体放大时允许多行撑高 |
| tab 项命中区 | min-height 96rpx，实测 45 × 57px | ≥ 44px 触控下限 |
| 「＋」直径 | 128rpx | `--surface-glass` 圆盘 + blur，浮在磨砂层之上 |
| 横屏 | 胶囊 `max-width: 680rpx` 居中 | 平板/横放手机不拉满 |

实测距离（竖屏 393 × 754）：胶囊底边距屏幕底 23px（= 34pt 安全区 − 11px），手机 Home 指示条不再压住胶囊。
无安全区机型（Android 手势条 / H5）`env()` 为 0，间距落到兜底 10px，视觉零变化。

## 3. 材质（玻璃态）

| 图层 | 变量 | 浅色 | 深色 |
|---|---|---|---|
| 磨砂底板 | `--canvas-glass` | `rgba(244, 247, 245, 0.30)` | `rgba(14, 18, 17, 0.34)` |
| 胶囊 | `--surface-glass` | `rgba(255, 255, 255, 0.62)` | `rgba(23, 30, 27, 0.62)` |

- 模糊：`backdrop-filter: blur(28px) saturate(170%)`（底板）+ 胶囊自身的 `blur(18px)` 层；
- 两层叠起来的复合不透明度约 0.73，低于 0.9 才看得出磨砂，太高就变成实心白条；
- 「＋」**故意用实心 `--surface`**（不是 glass）：它要压在磨砂区之上，需要一点对比。

取证方法（可复现）：只在同一状态切 `backdrop-filter: none ↔ blur(18px)` 做像素差，底栏区域平均差 2.206、单点最大 114 → 证明 blur 真生效。

### 小程序降级

微信小程序对 `backdrop-filter` 支持不稳定（部分基础库版本直接忽略，磨砂底板会退化成半透明色块，透出下面的流水列表）。`DangoTabBar.uvue` 用条件编译兜底：

```css
/* #ifdef MP-WEIXIN */
.tabbar-wrap {
  backdrop-filter: none;
  -webkit-backdrop-filter: none;
  background-color: var(--canvas);
}
.tabbar {
  backdrop-filter: none;
  -webkit-backdrop-filter: none;
  background-color: var(--surface);
}
.tab-plus {
  backdrop-filter: none;
  -webkit-backdrop-filter: none;
  background-color: var(--surface);
}
/* #endif */
```

- 小程序端放弃磨砂，换**实色**：底板 `--canvas`、胶囊与「＋」`--surface`，优先保证文字可读；
- H5 / App 仍走玻璃态，观感不受影响；
- 「＋」保留 `1rpx` 的 `--glass-edge` 描边与 `--shadow-5/7` 投影，实色下才不与胶囊粘成一块。

## 4. 适配

- **安全区**：四边都吃 `max(24rpx, env(safe-area-inset-*))`（左右横屏刘海机型才不压 tab）。
- **字体放大**：胶囊靠 `min-height` + 自动换行撑高，不截断标签（1.4× 字号实测 79px 高、标签 14.67px）。
- **RTL**：`isRtl(locale)` 为真时给 `tabbar-inner` 打 `flex-direction: row-reverse`，标签基线不动。
- **横竖屏切换**：`refreshLayout()` 用 `uni.getSystemInfoSync().windowWidth > windowHeight` 判定，`uni.onWindowResize` 兜底重算。
- **按压反馈**：每个 tab 都有 `hover-class="tab-item-hover"`，`hover-stay-time 70`。
- **四格等分**：`.tab-item` 各 `flex: 1` + `.tab-plus-slot { width: 20% }` → 4 个 tab 各占 20%，留白正好落在 40%–60%，`left: 50%` 的「＋」压在留白上。**tab 数必须为偶数**：3 个 tab 时留白只能落在 26.7%–46.7%，加号无论放哪都会盖住中间那格（历史 bug，2026-12-11 修）。
- **小程序降级**：`#ifdef MP-WEIXIN` 关掉 `backdrop-filter`，底板与胶囊换实色（见 §3「小程序降级」）。
- **页面切换**：tab 用 `uni.redirectTo`（保留返回栈语义），不用 `reLaunch`（会销毁全部页面栈）。
- **底部占位**：`.tabbar-host` 的 `padding-top: 40rpx` 是给「＋」让位的，页面容器必须留 `padding-bottom`（`.page` 为 260rpx），否则最后一条流水会被底栏压住。

## 5. 可达性

uni-app x 蒸汽模式下通用 `view` 没有 `aria-label` / `ariaRole`（证据：`@dcloudio/uni-h5/dist-x-vapor/uni-h5.es.js` 里 `ariaLabel` 只出现在 map marker 组件的 props），所以不做 aria 伪装，靠：

1. 可见文字标签（5 种语言均已本地化）；
2. 命中区 ≥ 44 × 44px；
3. 按压态（可见 + 触感式反馈）。

## 6. 验收清单

- [ ] `.tabbar-host` 有 `padding-top: 40rpx` 且 `overflow: visible`
- [ ] `.tabbar-wrap` `overflow: visible`，左右 padding 为 0
- [ ] 底部 padding 用 `max(env(safe-area-inset-bottom) - 11px, 10px)`
- [ ] 胶囊 `background-color: var(--surface-glass)`，底板 `--canvas-glass` ≤ 0.35 不透明度
- [ ] 四个 tab 都有 `hover-class`
- [ ] 小程序 `#ifdef MP-WEIXIN` 段存在且把 `backdrop-filter` 置为 `none`
- [ ] `node scripts/check-frontend.mjs` 全绿（含 **9 条底栏契约**：底部安全区 / 左右安全区 / 左侧 24rpx 兜底 / 胶囊 min-height / tab min-height / 横屏收窄 / RTL 镜像 / 玻璃态 / 加号不裁剪）
- [ ] `node _tools/dock-verify.mjs` 四场景（竖屏 / 横屏 / 字体放大 / RTL）全过，`labelClipped=false`
