# P0 / P1 整改验收记录

记录本轮「补齐工程短板」的改动、验证方式与遗留项。所有数字都是在当时工作区实测得到的，不是估算。

> **历史快照（P0 / P1 阶段，2026-11-2x）**：本文记录的是 8 页时代的整改过程，页面数、key 数、测试数已过时。当前状态见 [optimization-log.md](optimization-log.md)。
>
> | 项 | 本文当时 | 现状（2026-12-01） |
> | --- | --- | --- |
> | 页面 | 8 | 22 |
> | 语言包 | 305 key × 5 | 936 key × 5（204.2KB） |
> | 后端测试 | 110 passed | 262 passed（覆盖率 89%） |
> | 前端单测 | 19 checks | 71 checks |
> | 前端契约 | 14 条 CSS | 14 条 CSS + 8 条交互 + toast 3 条 |
> | CI Node | 20 | 24（`stripTypeScriptTypes` 需 22.13+） |
>
> 底栏几何 9 条判定、P1-5 热区与 aria 结论、P1-6 算式实现仍然有效。

## P0-1 主题持久化

- 现象：切到浅色后杀掉小程序/网页再进，页面仍是深色（`app.themeMode` 写了 storage 但没人重读）。
- 根因：`utils/theme.ts` 只在 `initTheme()` 里读一次 storage，`themeClass` computed 缓存了第一次的结果。
- 改法：新增 `ready` 标志与 `refreshTheme()`（重读 `app.themeMode` → `readOsDark()` → `syncChrome()`），`themeClass` 计算前 `ensureReady()`；8 个页面的 `onPageShow` 统一改调 `refreshTheme()`，`watchOsTheme()` 在 `uni.onOsThemeChange` 之后补 `uni.onThemeChange` 回退（mp-weixin 没有前者）。
- 验收：`scripts/check-frontend.mjs` 校验 10 个 `.uvue` 的 script 语法；真机/开发者工具重进页面后主题跟随 storage（需在下次官方编译后复验）。

## P0-2 产物补丁脚本化（不再手改 dist）

`scripts/patch-dist.mjs` 把以前手工改产物的事固化成三步：

1. `--appid`：HBuilderX 发行会把 `manifest.json` 的 `mp-weixin.appid` 写成 `null`，还原成 `""`。
2. `--api-base URL`：写 `mp-weixin/config.js` 的 `exports.API_BASE`（预览换局域网 IP 时用，避免手改）。
3. `--stamp`：对 `App.uvue / config.uts / manifest.json / pages.json / main.uts / components / pages / services / stores / utils / i18n` 逐文件算 sha256 前 16 位写进 `unpackage/dist/build/.dango-build.json`；不带 `--stamp` 时对比并列出「已改 / 新增 / 删除」，`--check` 有漂移即非零退出。

`services/api.js` 的 `timeout: 15e3` 补丁保持幂等：已存在就 skip。

> 现在 `--check` 输出 `drift 没有指纹记录`——因为产物是改造前的旧编译，源码已经领先。等 HBuilderX 登录后重新发行三端，再执行 `node scripts/patch-dist.mjs --stamp` 建基线。

## P0-3 CI

`.github/workflows/ci.yml`：

- `backend`：ubuntu + python 3.12 → `ruff format --check` / `ruff check` / `pytest -q`（110 passed）。
- `frontend`：node 20，不装 `node_modules`（静态检查零依赖）→ `node --no-warnings scripts/check-frontend.mjs` + `node --no-warnings scripts/test-frontend.mjs`。
- 触发：push / PR 到 main + 手工 `workflow_dispatch`，`concurrency` 取消同分支旧跑。
- 后续修正（2026-11-28）：`node-version` 固定 24（`node:module` 的 `stripTypeScriptTypes` 需 Node 22.13+，Node 20 会在 import 阶段直接抛错），actions 升到 `checkout@v5` / `setup-python@v6` / `setup-node@v5`；两个前端脚本改为 `await import('node:module')` 动态探测，缺能力时 check 侧跳过 uvue 语法检查、test 侧打印所需版本。当前 CI 全绿。

## P1-4 底栏机型边界

`components/DangoTabBar.uvue` 的样式规则改为可自适应的写法：

| 场景 | 规则 |
| --- | --- |
| 有 Home 指示条 | `padding-bottom: max(env(safe-area-inset-bottom) - 11px, 10px)` |
| 无安全区机型 | 同上，保底 10px，不贴边 |
| 横屏刘海/挖孔 | `padding-left/right: max(24rpx, env(safe-area-inset-left/right))`，横屏升到 `max(96rpx, …)` |
| 平板横放 | `.tabbar-landscape .tabbar { max-width: 680rpx; margin: auto }` |
| 系统字体放大 | `.tabbar-inner { min-height: 116rpx }` + `.tab-item { min-height: 96rpx }` + `.tab-label { line-height: 1.25 }` |
| RTL 语言（ar/fa/he/ur） | `.tabbar-inner-rtl { flex-direction: row-reverse }`，由 `isRtl()` 驱动 |

验证方式：`_tools/dock-mock.mjs` 从 `.uvue` 的真实 `<style>` 抠出 CSS，按 `750rpx = 100vw` 换算成 `vw`，生成 4 个场景 HTML；`_tools/dock-verify.mjs` 用 Edge 无头 + CDP `Emulation.setDeviceMetricsOverride` 精确设视口（dpr 2），量几何并截图。

实测（393×754 竖屏 / 754×393 横屏，dpr 2）：

| 指标 | 竖屏 | 横屏 | 字体放大 1.4× | RTL |
| --- | --- | --- | --- | --- |
| 视口 | 393×754 | 754×393 | 393×754 | 393×754 |
| 胶囊高 px | 71 | 135 | 79（随字号长高） | 71 |
| 胶囊距底 px | 23 | 10 | 23 | 23 |
| tab 项命中区 px | 45×57 | 68×109 | 45×57 | 45×57 |
| 标签字号 px | 10.48 | 20.11 | 14.67 | 10.48 |
| 标签被截断 | 否 | 否 | 否 | 否 |
| 胶囊最大宽 | none | 652.8px（680rpx） | none | none |
| 内层 flex 方向 | row | row | row | row-reverse |

9 条判定全过：竖屏左右 24rpx 内边距、竖屏不截断、横屏限宽、横屏左右 44px 安全区、字体放大不截断、字体放大确实生效、放大后胶囊不矮于竖屏、四个 tab 等宽不越界、RTL 镜像。

截图：

![竖屏](ui/preview/dock/dock-portrait.png)
![横屏](ui/preview/dock/dock-landscape.png)
![字体放大](ui/preview/dock/dock-fontscale.png)
![RTL](ui/preview/dock/dock-rtl.png)

## P1-5 触控热区与语义

- 底栏：`.tab-item` 命中区 45×57 / 68×109 px（≥44px），四个 tab 都有 `hover-class="tab-item-hover"` + `hover-stay-time="70"`；「＋」69×69 px，`hover-class="tab-plus-hover"`。
- 键盘：`.key` 显式 `height: 84rpx`（≈44px @393 宽，不再靠 padding 撑热区，避免全局 `box-sizing` 变化把热区压回 40px）；16 个键与 `%` 胶囊都有 `hover-class` 按压反馈。
- **aria 说明（实测无解，不是漏做）**：uni-app x 蒸汽模式的运行时里，通用 `view` 没有 `aria-label` / `ariaRole` 这类无障碍属性（`uni-h5` 的 `dist-x-vapor` 里 `ariaLabel` 只存在于 **map marker** 的 props）。所以这一版没有给模板加 aria：加了也拿不到语义，还可能让 uvue 编译报未知属性。当前的可达性靠「每个 tab 都有可见文字标签 + ≥44px 热区 + 按压态」，视觉用户与低视力用户可用；读屏软件在 App 端仍读不到 tab 名称。等官方支持无障碍属性后再补 `accessibilityLabel`，届时要重新编译三端验证。

## P1-6 记账键盘算式

- 纯函数抽到 `dango-frontend/utils/calc.uts`：`isOperatorKey / applyOperator / evaluateFormula / percentOf / DIVIDE_BY_ZERO`，全部按「分」做整数运算（× 用 `Math.round(a*b/100)`，÷ 用 `Math.round(a*100/b)`）。
- `pages/edit/edit.uvue` 改为多步算式：`pendingValues` / `pendingOps` 双栈，`=` 先算 ×÷ 再算 +−；连按运算符替换最后一个；`=` 在无算式时重复上次运算符；除以 0 弹 `t('edit.divideByZero')` 并保留算式；`%` 有算式时按百分比（`Math.round(base*current/10000)`），否则按 `Math.round(current/100)`。
- 单测 `scripts/test-frontend.mjs`：把 `.uts` 剥类型写成临时 `.mts` 再 import，19 checks 覆盖四则、优先级、除零、百分号、连按。

## 一键验收

```powershell
cd dango-ledger
.\scripts\check.cmd -Frontend
```

当时输出：`ruff` 28 files formatted / `All checks passed` / **110 passed** / 前端静态检查（manifest、8 页面、305 key × 5 语言、10 个 uvue script 语法、模板无中文字面量、14 条 CSS 契约）/ 前端单测 19 checks / `patch-dist --check` 仅 drift 告警 / `All checks passed`。

当前输出（2026-12-01）：`ruff format --check` + `ruff check` 全绿 / **262 passed（覆盖率 89.43%，门槛 87%）** / 前端静态检查（manifest、**23 页面**、**936 key × 5 语言**、29 个 `.uvue` script 语法、模板无中文字面量、**14 条 CSS 契约 + 8 条交互契约**、包体预算）/ 前端单测 **71 checks** / `patch-dist --check` 仅 drift 告警 / `All checks passed`。

底栏几何另跑：`node _tools\dock-mock.mjs; node _tools\dock-verify.mjs`（9 checks）。

## 遗留

1. **三端未重编译**：`C:\Software\Code\HBuilderX\cli.exe publish web|mp-weixin|app-android` 现在返回「此功能需要先登录」，GUI 版本也没登录成功。当前 `unpackage/dist` 还是改造前的产物（`--check` 已把它们标成 drift）。登录 HBuilderX 后按 `发行 → 网站-PC / 小程序-微信 / App-Android(应用资源)` 重发，然后 `node scripts/patch-dist.mjs --stamp` 建基线，再用 `_tools/dock-verify.mjs` 与小程序实机复验。
2. **aria / 读屏**：见 P1-5 说明，等平台支持。
