# 团子账本 · 简化方案（v2「只比基础记账多一点点」）

> 目标读者：你自己（唯一的产品与开发）。
> 结论先行：现在 24 页 / 108 端点 / 22 表 / 994 文案 key 是一个「财务 App」，不是「记账 App」。
> 简化后应为 **7 页 / 28 端点 / 6 张活跃表 / 210 key**，前端代码从 12294 行降到约 4200 行。

---

## 1. 现状体检（实测数字）

| 维度 | 现在 | 说明 |
|---|---|---|
| 页面 | 24 个 `.uvue` | 前端合计 12294 行 |
| API 端点 | 108 个 | 21 个 router 模块 |
| 数据表 | 22 张 | 含 ai_settings / ai_usage / ledger_invites 等 |
| 文案 key | 994 个 | ×5 语言 ≈ 4970 条译文 |
| 后端测试 | 277 用例 / 31 文件 | 其中约 40% 覆盖即将删除的模块 |
| 记账页单体 | 2716 行 / 106 处 t() | 一个页面承载 9 个子功能 |

体积最大的页面：edit 2716、list 1117、mine 787、stats 686、ledgers 590。

---

## 2. 「比基础记账多一点点」的能力边界

基础记账 = 记一笔 + 看流水。
多一点点 = 只多这 **5 条**，一条不多：

1. **账户**（现金/微信/银行卡，能看到余额）
2. **分类**（含二级分类，能自己加）
3. **月度统计**（本月花了多少、花在哪、近 6 个月趋势）
4. **月预算**（一条总额 + 进度条，超了变红）
5. **数据导出 + 多语言/主题**（一次性设置，不参与日常操作）

判定标准（准入测试）：**如果这个功能需要新增一张表、或新增一个页面、或新增一次点击，它就不属于「多一点点」。**

---

## 3. 三张清单

### 3.1 保留（KEEP，7 页 / 28 端点 / 6 表）

| 页面 | 保留范围 | 明确不做 |
|---|---|---|
| `list` 流水（首页） | 按日分组、月份切换、关键字搜索、点行进详情/编辑、长按删除 | 不做多条件筛选面板、不做批量操作 |
| `edit` 记账 | 金额键盘、收/支、分类（含二级）、账户、日期（日历 sheet）、备注 | 不做外币、小票、AI、模板、标签、分账、周期 |
| `stats` 统计 | 本月收支、分类占比、近 6 月柱状、点分类看明细 | 不做年度报告、不做自定义区间、不做导出图表 |
| `budget` 预算 | 月总预算一条、进度、超支提示 | 不做分类预算、不做多周期 |
| `accounts` 账户 | 列表、余额、增删改、转账（保留，因为它是账户的自然延伸） | 不做账户图标市场、不做信用卡账单日 |
| `categories` 分类 | 一级+二级增删改、emoji、排序 | 不做规则引擎、不做自动归类 |
| `mine` 我的 | 登录/注册、改密码、主题、语言、导出、退出、注销 | 不做通知中心、不做安全中心、不做关于页独立页 |

展开后 `edit` 只有一个 sheet（日期），底栏只有一个 ＋。

### 3.2 合并降级（MERGE）

| 现状 | 处理 | 理由 |
|---|---|---|
| `index` 首页概览（440 行） | 并入 `stats` 顶部卡片，删除该页 | 两个页面都在讲「本月怎么样」 |
| `calendar` 日历页（368 行） | 删除页面，保留 `edit` 内的日期 sheet | 日历的唯一用途是挑日期，已在 sheet 里 |
| `trash` 回收站 | 删除页面，保留 `deleted_at` 字段；流水页筛选栏加一项「已删除」 | 软删能力保留，页面成本归零 |
| `annual` 年度 → `stats` 的「近 6 月」 | 删除 | 年度数据用 6 月趋势替代 |
| `fx` 汇率页（136 行） | 删除页面与外币记账 | 只记人民币，汇率是财务软件需求 |
| `notifications` 通知中心 | 删除，改为记账成功的一次性 toast | 单人 App 没有需要"通知"的事件 |
| `tags` 标签（263 行 + 关联表） | 删除，备注里写 `#标签` 纯文本即可 | 标签是分类的替代品，两者并存只会让人纠结用哪个 |
| `security` 安全中心 | 并入 `mine`：一个「修改密码」弹窗 + 一个「注销账号」 | 现在是个只有 3 个开关的独立页 |
| `import` CSV 导入 | 从 App 移除，保留 `scripts/import_csv.py` 命令行脚本 | 一次性需求不该占一个页面和 385 行 |
| `export` 导出 | 保留端点，入口收到 `mine` | 数据可带走是底线能力，成本 1 个端点 |

### 3.3 删除（CUT，直接下线路由与页面）

| 模块 | 现状成本 | 用户实际失去什么 | 备注 |
|---|---|---|---|
| AI 记账/审计（`ai.py` 7 端点、`pages/ai` 352 行、ai-presets、ai_settings/ai_usage 表） | 最重的一块 | 一个「说一句话生成流水」的玩具 | 记账 3 秒能做完，AI 反而更慢 |
| 分账 `splits`（6 端点 / 357 行 / transaction_splits 表） | 403+357 行 | 和朋友 AA | 用备注写「AA 各 50」就够 |
| 债务 `debts`（5 端点 / 452 行） | 335+452 行 | 借还记录 | 记成「转账 + 备注」 |
| 目标 `goals`（5 端点 / 374 行） | 280+374 行 | 攒钱目标 | 用预算的剩余额度看 |
| 周期记账 `recurring`（5 端点 / 390 行 + recurring_service.py） | 定时任务体系 | 房租自动记 | 每月 1 号手动记一笔，10 秒 |
| 模板 `templates`（5 端点 / 290 行） | 317+290 行 | 常用账一键套用 | 「复制上一笔」保留在流水长按菜单里更轻 |
| 常用备注 `quick_notes`（5 端点 / 319 行） | 备注系统 | 备注快捷短语 | 输入法自带记忆 |
| 小票 `receipts`（7 端点 / 366 行 / receipts 表 + ReceiptBlock 组件） | 上传/存储/9 图网格 | 拍发票存证 | 需要的话截图存相册 |
| 多账本 `ledgers`（12 端点 / 590 行 / 3 张表 + invites） | 最复杂的权限体系 | 家庭共享账本 | 一个人一个账本就够；真要共享，导出 CSV 给对方 |
| 审计 `audit` / 隐私 `privacy` | 2 个页面 + audit.py | 操作日志、隐私说明 | 隐私说明写进 App 商店页 |
| 通知 `notifications`（5 端点 / 437 行 + notify.py） | 通知中心 | 提醒 | 无 |

---

## 4. 目标信息架构

```
底栏 4 项（账单 / 分类 / 统计 / 我的）+ 中间 ＋
┌─────────┬─────────┬─────────┐
│  流水    │  统计    │  我的   │        ＋ → 记账页
└─────────┴─────────┴─────────┘

流水 list ──→ 详情/编辑 edit（同一个页面，txId 决定模式）
统计 stats ──→ 分类明细（弹层，不新建页）
我的 mine ──→ 账户 accounts
          ├→ 分类 categories
          ├→ 预算 budget
          └→ 设置（内联：主题/语言/导出/改密/注销）
```

页面总数 **7**（list / stats / edit / mine / accounts / categories / budget），路由 8 条（含编辑模式参数）。

---

## 5. 数据模型收敛

**活跃表 6 张**
`users`、`accounts`、`categories`、`transactions`、`budgets`、`schema_migrations`

**冻结只读 2 张**（保留数据，不再写入，下线路由）：`ledgers`、`audit_logs`

**归档后 DROP 14 张**（先 `backup.py` 导出 .db 再删）：
`transaction_splits`、`transaction_tags`、`user_tags`、`notifications`、`recurring_rules`、`quick_notes`、`templates`、`debts`、`goals`、`receipts`、`fx_rates`、`ai_settings`、`ai_usage`、`ledger_members`/`ledger_invites`

**字段冻结清单**（保留列，不再扩展）：
`transactions`：id、ledger_id、account_id、category_id、type、amount_cents、currency（固定 CNY）、note、date、created_at、updated_at、deleted_at、version
删除列：`fx_amount`、`fx_rate`、`split_id`、`receipt_count`、`source`（AI/import 来源标记）、`template_id`、`recurring_id`

**迁移策略（关键：不物理删除，先软下线）**
1. P0：后端路由返回 `410 feature_removed`（不是 404，老客户端能识别），前端入口隐藏 —— 数据零风险。
2. P2：备份 .db → 执行 `migrations/00x_drop_unused.sql` → 跑一遍全量回归。

---

## 6. 分阶段执行

### P0 · 收口（约 1 天）
1. `pages.json` 删 17 条路由；底栏改 3 项 + ＋。
2. `mine.uvue` 菜单从 26 项收到 7 项（账户/分类/预算/主题/语言/导出/退出，加改密与注销两个按钮）。
3. 后端 `main.py` 不再挂载：ai、splits、debts、goals、recurring、templates、quick_notes、receipts、ledgers、notifications、tags、imports、trash、fx、privacy。
4. 保留模块内，把「引用已删模块」的分支删掉（如 `transactions.py` 里的 split/receipt/template 字段处理）。
5. 验收：`check.cmd -Frontend` 绿；三端 publish EXIT=0；小程序/H5 手动走「记一笔 → 流水 → 统计 → 预算」闭环。

### P1 · 页面瘦身（约 2 天）
1. `edit.uvue` 2716 → ~900 行：删外币块、小票块、AI 卡、常用备注 bar、模板、标签行、分账、周期、复制入口；键盘/分类/日期 sheet 保持现有交互不动。
2. `list.uvue` 1117 → ~700：删多条件筛选面板、批量选择、日历入口。
3. `stats.uvue` 686 → ~450：吃下 `index` 的本月卡片，删年度切换。
4. `mine.uvue` 787 → ~300。
5. 删除 17 个 page 目录 + 5 个 store/util（books、notify、ai-presets、offline、session 中未用部分）。

### P2 · 文案、模型与回归（约 1-2 天）
1. i18n：994 → ~210 key（5 语言 1050 条，省 3900 条）；删掉 24 个 group 中的 22 个。
2. 备份 .db → 执行 drop 迁移 → 重建索引。
3. 测试：删 17 个文件、约 160 个用例；保留 auth/transactions/accounts/categories/stats/budgets 六组，目标 ~110 用例全绿。
4. 更新 `docs/openapi.json`、`README`、`docs/qa-*.md`，把「已下线能力」写成一页 `docs/removed-features.md`。

**总计 4–5 人日**（含三端发布与双端回归）。

---

## 7. 收益账

| 指标 | 现在 | 简化后 | 变化 |
|---|---|---|---|
| 页面 | 24 | 7 | −71% |
| 前端代码 | 12294 行 | ~4200 行 | −66% |
| API 端点 | 108 | ~28 | −74% |
| 数据表 | 22 | 6 活跃 | −73% |
| 文案 key | 994 | ~210 | −79% |
| 小程序主包 | 929.6 KB | 预计 ~480 KB | −48% |
| 后端测试 | 277 | ~110 | 更快的反馈环 |
| 冷启动认知成本 | 26 个入口 | 7 个入口 | 一个屏能看全 |

---

## 8. 防再膨胀守则（写进 CONTRIBUTING）

新功能准入三条，缺一不可：
1. **不新增表**：能塞进现有 6 张表的字段才算合规。
2. **不新增页面**：优先做成现有页面的折叠区或 sheet。
3. **不新增依赖**：前端只允许 vue/pinia/vue-i18n，后端只允许 fastapi/pydantic/pyjwt。

另外：任何功能上线前先回答「删掉它会怎样」。答不上来，说明它还不该存在。

---

## 9. 可回滚设计

- 全部动作在分支 `feature/simplify-v2` 上做，`main` 保持现状。
- 数据库改动只走 `migrations/`，每步可逆（drop 前必有 `_backup/` 快照）。
- 后端删除模块采用「`app/routers/_legacy/` 移入而非 git rm」，首个版本随时可挂回。
- 观察一个版本（2 周）之后再物理删除 `_legacy/`。
