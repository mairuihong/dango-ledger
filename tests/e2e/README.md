# 端到端冒烟脚本

用「Edge 无头浏览器 + CDP」驱动 H5 页面，做两件事：

- `h5-smoke.mjs`：登录后遍历页面，检查每页 **无 console 错误**、关键文案出现、没有 `¥NaN` / `undefined` 残留。
- `h5-layout.mjs`：多视口（默认 390x844 / 360x740 / 820x1180）× 同一批页面，采集横向溢出、文字裁剪、坏图、console 错误，以及底栏几何与页面 padding-bottom；可选拍浅色/深色对照图。
- `h5-offline.mjs`：离线只读缓存验证。在线加载首页与报表记下金额/流水条数 → `Network.setBlockedURLs` 拦掉 `*/api/*` → 切页再回来触发 `onPageShow` → 断言「离线：显示 HH:mm 的缓存」出现、数字与离线前完全一致、localStorage 里有 `dango.cache.scope.*` 快照 → 解除拦截并刷新，断言提示条消失、金额恢复、全程无 console 错误。共 12 项。

> **覆盖范围（2026-12-02）**：两个脚本都已覆盖 `pages.json` 里的全部 **24 页**，P3 新增的 `ledgers / splits / tags / templates / debts / goals / fx`、P1 的 `audit`、P0 的 `notifications` 与 AI 的 `ai` 都在列。分账页走无参总览模式（`待结算合计` + `按人汇总`），单笔编辑模式依赖 `?tx=`，暂不做 e2e。
>
> 页面清单漏一页会被静态检查拦住：`scripts/check-frontend.mjs` 的交互契约 ⑦ 会把 `pages.json` 与两个脚本的清单做差集，缺页直接 FAIL，所以新增页面时改这里就能立刻发现。

只依赖 Node 内置能力（`fetch` + `WebSocket`），不需要额外 npm 包。

## 前置条件

1. 后端跑在 8000：`cd dango-backend && .venv/Scripts/python.exe run.py`
2. 一个能打开的前端，二选一：
   - **发行产物（推荐，和线上一致）**：先 `scripts\publish.cmd -Platforms web` 出包，再 `node scripts/serve-dist.mjs`（默认 `http://127.0.0.1:4180`）；
   - **dev server**：`cli.exe launch web --project dango-frontend`（HBuilderX，5173）。
3. 本机装了 Edge（或用 `EDGE_PATH` 指向其他 Chromium）

对发行产物跑时记得改 `--base`：

```text
node tests/e2e/h5-smoke.mjs  --base http://127.0.0.1:4180 --port 9410
node tests/e2e/h5-layout.mjs --base http://127.0.0.1:4180 --port 9411 --json=... --theme-shots --shots=...
node tests/e2e/h5-offline.mjs --base http://127.0.0.1:4180 --port 9420   # 要一个当月有流水的账号
```

## 用法

```
node tests/e2e/h5-smoke.mjs
node tests/e2e/h5-layout.mjs --json=../_tools/e2e-layout.json --theme-shots --shots=../_tools/qa-shots
node tests/e2e/h5-offline.mjs --base http://127.0.0.1:4180 --port 9420 --user offline9420 --pass secret123
```

常用参数（两个脚本都支持）：

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--base` | `http://127.0.0.1:5173` | H5 地址，换成局域网 IP 即可测手机端 |
| `--port` | 9400 / 9401 | CDP 调试端口，两个脚本同时跑时不要撞端口 |
| `--user` / `--pass` | `demo87431` / `123456` | 登录账号，也可用 `E2E_USER` / `E2E_PASS` 环境变量 |
| `--no-login` | 关 | 只测未登录态（h5-smoke） |
| `--shots` | 空 | 截图目录 |
| `--json` | 空 | 体检结果落盘路径（h5-layout） |
| `--sizes` | `390x844,360x740,820x1180` | 视口列表（h5-layout） |

失败时 `h5-smoke` 用退出码 1 结束，可以直接接进 CI（需要先准备好后端与 dev server）。

## 已踩过的坑（改脚本时别再犯）

- **必须关扩展**：不传 `--disable-extensions` 时 Edge 会加载 AdGuard 之类的扩展，`/json/list` 里会冒出扩展欢迎页，`attach` 连错 target，后续操作全打在别人的页面上。`lib/cdp.mjs` 里已默认关掉，并且只挑非 `chrome-extension://` 的 page。
- **登录成功后页面会自己跳回首页**，而首页不显示账号名，所以判据要分两步：先等「密码框消失」（`input[type=password]` 数量为 0），再 goto 到 mine 确认正文里有账号名。只写「密码框消失 + 当前页有账号名」会在跳转后误判成未登录（`h5-layout.mjs` 曾因此整轮跑在未登录态）。
- **填表单不要用坐标点击 + `Input.insertText`**：视口一变坐标就偏，而且 `insertText` 是追加、重复跑会得到 `demo87431demo87431`。用 `page.fillInputs([user, pass])`，它直接给 input 赋值并派发 `input`/`change` 事件，v-model 能收到。
- **`Emulation.setDeviceMetricsOverride` 用 `mobile: false`**：`mobile: true` 在这个 Edge 版本下会让 `Page.captureScreenshot` 偶发挂住。
- **每个 CDP 调用都带超时**（默认 30s），避免脚本无声卡死。
- **离线脚本要准备有数据的账号**：新注册账号当月的金额是 `¥0.00`、流水 0 条，`首页离线仍有流水` 会假失败。用 `_tools/seed-offline-user.mjs` 那套（注册 → 建账户 → 插几条当月流水）造一个账号，再用 `--user/--pass` 跑。
- **刷新后 hash 会停在当前页**：`location.reload()` 保留原 hash，若停在报表页则首页的 `.hero-num-home` 取不到，断言要先把 hash 设回 `#/pages/index/index`。
- 体检里的 `off`（越界）多数是无 class 的隐藏装饰层（`left:-99625` 之类），`clip` 多数是整页滚动容器或 `overflow:hidden` 的 hero 区块；判断问题要看组件类名，不要只看计数。
