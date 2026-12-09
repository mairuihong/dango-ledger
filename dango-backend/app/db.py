"""SQLite 访问层。

- 只用标准库 sqlite3，不引入 ORM；
- 每个请求/事务使用独立连接，写操作显式 BEGIN IMMEDIATE；
- 删除一律写 deleted_at 墓碑，不做物理 DELETE；
- 金额全部为整数「分」。
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# 系统分类的归属用户。系统分类对所有用户只读。
SYSTEM_USER_ID = "__system__"

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id            TEXT PRIMARY KEY,
    username      TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    token_version INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    deleted_at    TEXT
);

CREATE TABLE IF NOT EXISTS accounts (
    id              TEXT PRIMARY KEY,
    user_id         TEXT NOT NULL,
    name            TEXT NOT NULL,
    type            TEXT NOT NULL DEFAULT 'cash',
    balance         INTEGER NOT NULL DEFAULT 0,
    initial_balance INTEGER NOT NULL DEFAULT 0,
    sort            INTEGER NOT NULL DEFAULT 0,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL,
    deleted_at      TEXT,
    FOREIGN KEY (user_id) REFERENCES users (id)
);

-- 账本：一个用户可以拥有/参与多个账本（个人账、家庭账、旅行账）。
-- 默认账本的 id 直接复用 user_id，迁移回填时无需再查表。
CREATE TABLE IF NOT EXISTS ledgers (
    id         TEXT PRIMARY KEY,
    owner_id   TEXT NOT NULL,
    name       TEXT NOT NULL,
    icon       TEXT NOT NULL DEFAULT '',
    currency   TEXT NOT NULL DEFAULT 'CNY',
    sort       INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT,
    FOREIGN KEY (owner_id) REFERENCES users (id)
);

-- 成员关系：owner / admin / member。owner 行在创建账本时一起写入。
CREATE TABLE IF NOT EXISTS ledger_members (
    ledger_id  TEXT NOT NULL,
    user_id    TEXT NOT NULL,
    role       TEXT NOT NULL DEFAULT 'member',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT,
    PRIMARY KEY (ledger_id, user_id)
);

-- 邀请码：一次一码，用过即作废；expires_at 为空表示永久有效。
CREATE TABLE IF NOT EXISTS ledger_invites (
    code       TEXT PRIMARY KEY,
    ledger_id  TEXT NOT NULL,
    inviter_id TEXT NOT NULL,
    role       TEXT NOT NULL DEFAULT 'member',
    expires_at TEXT,
    used_at    TEXT,
    used_by    TEXT,
    created_at TEXT NOT NULL
);

-- AA 分账：一笔流水按人头拆开，participant 可以是成员用户名或临时外部人。
-- amount 为这一份的金额（分），settled_at 非空表示已结清。
CREATE TABLE IF NOT EXISTS transaction_splits (
    id             TEXT PRIMARY KEY,
    user_id        TEXT NOT NULL,
    ledger_id      TEXT NOT NULL DEFAULT '',
    transaction_id TEXT NOT NULL,
    participant    TEXT NOT NULL,
    member_id      TEXT,
    amount         INTEGER NOT NULL DEFAULT 0,
    settled_at     TEXT,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL,
    deleted_at     TEXT,
    FOREIGN KEY (transaction_id) REFERENCES transactions (id)
);

-- 通知中心：预算超支 / 账单到期 / 成员加入 / 分账结清等事件落地成一条记录。
CREATE TABLE IF NOT EXISTS notifications (
    id         TEXT PRIMARY KEY,
    user_id    TEXT NOT NULL,
    ledger_id  TEXT NOT NULL DEFAULT '',
    kind       TEXT NOT NULL,
    title      TEXT NOT NULL DEFAULT '',
    body       TEXT NOT NULL DEFAULT '',
    payload    TEXT NOT NULL DEFAULT '',
    read_at    TEXT,
    created_at TEXT NOT NULL,
    deleted_at TEXT,
    FOREIGN KEY (user_id) REFERENCES users (id)
);

-- 系统分类的 user_id 是 '__system__'，不对应 users 表，因此这里不建外键。
CREATE TABLE IF NOT EXISTS categories (
    id         TEXT PRIMARY KEY,
    user_id    TEXT NOT NULL,
    name       TEXT NOT NULL,
    i18n_key   TEXT NOT NULL DEFAULT '',
    kind       TEXT NOT NULL,
    icon       TEXT NOT NULL DEFAULT '',
    color      TEXT NOT NULL DEFAULT '',
    parent_id  TEXT,
    sort       INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT
);

CREATE TABLE IF NOT EXISTS transactions (
    id            TEXT PRIMARY KEY,
    user_id       TEXT NOT NULL,
    account_id    TEXT,
    to_account_id TEXT,
    category_id   TEXT,
    amount        INTEGER NOT NULL,
    type          TEXT NOT NULL,
    occurred_at   TEXT NOT NULL,
    note          TEXT NOT NULL DEFAULT '',
    source        TEXT NOT NULL DEFAULT '',
    fingerprint   TEXT,
    client_request_id TEXT,
    receipt_path  TEXT,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    deleted_at    TEXT,
    FOREIGN KEY (user_id) REFERENCES users (id),
    FOREIGN KEY (account_id) REFERENCES accounts (id),
    FOREIGN KEY (to_account_id) REFERENCES accounts (id),
    FOREIGN KEY (category_id) REFERENCES categories (id)
);

CREATE TABLE IF NOT EXISTS budgets (
    user_id     TEXT NOT NULL,
    month       TEXT NOT NULL,
    category_id TEXT,
    amount      INTEGER NOT NULL DEFAULT 0,
    updated_at  TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users (id)
);

CREATE INDEX IF NOT EXISTS idx_accounts_user
    ON accounts (user_id, deleted_at);
CREATE INDEX IF NOT EXISTS idx_categories_user_kind
    ON categories (user_id, kind, sort);
CREATE INDEX IF NOT EXISTS idx_transactions_user_occurred
    ON transactions (user_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_transactions_user_account
    ON transactions (user_id, account_id, deleted_at);
CREATE INDEX IF NOT EXISTS idx_transactions_pair
    ON transactions (user_id, type, account_id, to_account_id, deleted_at);
CREATE INDEX IF NOT EXISTS idx_budgets_user
    ON budgets (user_id);
CREATE TABLE IF NOT EXISTS transaction_tags (
    user_id        TEXT NOT NULL,
    transaction_id TEXT NOT NULL,
    tag            TEXT NOT NULL,
    created_at     TEXT NOT NULL,
    PRIMARY KEY (transaction_id, tag)
);

-- 周期账单规则：只存规则本身，流水在「补齐」时按 month 幂等生成。
CREATE TABLE IF NOT EXISTS recurring_rules (
    id             TEXT PRIMARY KEY,
    user_id        TEXT NOT NULL,
    name           TEXT NOT NULL DEFAULT '',
    type           TEXT NOT NULL,
    amount         INTEGER NOT NULL,
    account_id     TEXT,
    to_account_id  TEXT,
    category_id    TEXT,
    note           TEXT NOT NULL DEFAULT '',
    frequency      TEXT NOT NULL DEFAULT 'monthly',
    day_of_month   INTEGER NOT NULL DEFAULT 1,
    start_month    TEXT NOT NULL,
    end_month      TEXT,
    last_run_month TEXT,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL,
    deleted_at     TEXT,
    FOREIGN KEY (user_id) REFERENCES users (id)
);

-- 常用备注：记账页把写过的高频备注记下来，一键填入；也可手动增删。
-- pinned=1 的备注固定排在最前（用户手动置顶）。
CREATE TABLE IF NOT EXISTS quick_notes (
    id         TEXT PRIMARY KEY,
    user_id    TEXT NOT NULL,
    text       TEXT NOT NULL,
    use_count  INTEGER NOT NULL DEFAULT 0,
    pinned     INTEGER NOT NULL DEFAULT 0,
    sort       INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT,
    FOREIGN KEY (user_id) REFERENCES users (id)
);

-- 用户标签库：预设标签首次使用时灌进来，之后可新增 / 改名 / 删除。
-- 删标签只从候选里移除，历史账单上的标签仍在 transaction_tags 里。
CREATE TABLE IF NOT EXISTS user_tags (
    id         TEXT PRIMARY KEY,
    user_id    TEXT NOT NULL,
    tag        TEXT NOT NULL,
    i18n_key   TEXT NOT NULL DEFAULT '',
    sort       INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    deleted_at TEXT,
    FOREIGN KEY (user_id) REFERENCES users (id)
);

-- 记账模板：常用的一笔收支存成模板，记账页一点就填好类型 / 金额 / 分类 / 账户。
-- tags 用逗号分隔存字符串，模板本身不参与统计。
CREATE TABLE IF NOT EXISTS templates (
    id             TEXT PRIMARY KEY,
    user_id        TEXT NOT NULL,
    name           TEXT NOT NULL,
    type           TEXT NOT NULL DEFAULT 'expense',
    amount         INTEGER NOT NULL DEFAULT 0,
    account_id     TEXT,
    to_account_id  TEXT,
    category_id    TEXT,
    note           TEXT NOT NULL DEFAULT '',
    tags           TEXT NOT NULL DEFAULT '',
    sort           INTEGER NOT NULL DEFAULT 0,
    use_count      INTEGER NOT NULL DEFAULT 0,
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL,
    deleted_at     TEXT,
    FOREIGN KEY (user_id) REFERENCES users (id)
);

-- 借入借出（应收应付）：lending = 借出，别人欠我；borrowing = 借入，我欠别人。
-- settled_amount 是已经还掉的金额，remaining = principal - settled_amount。
CREATE TABLE IF NOT EXISTS debts (
    id             TEXT PRIMARY KEY,
    user_id        TEXT NOT NULL,
    direction      TEXT NOT NULL DEFAULT 'lending',
    counterparty   TEXT NOT NULL,
    principal      INTEGER NOT NULL,
    settled_amount INTEGER NOT NULL DEFAULT 0,
    account_id     TEXT,
    occurred_at    TEXT NOT NULL,
    due_date       TEXT,
    note           TEXT NOT NULL DEFAULT '',
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL,
    deleted_at     TEXT,
    FOREIGN KEY (user_id) REFERENCES users (id)
);

-- 储蓄目标：target_amount 目标金额，saved_amount 已存金额。
CREATE TABLE IF NOT EXISTS goals (
    id            TEXT PRIMARY KEY,
    user_id       TEXT NOT NULL,
    name          TEXT NOT NULL,
    target_amount INTEGER NOT NULL,
    saved_amount  INTEGER NOT NULL DEFAULT 0,
    account_id    TEXT,
    due_date      TEXT,
    note          TEXT NOT NULL DEFAULT '',
    archived      INTEGER NOT NULL DEFAULT 0,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    deleted_at    TEXT,
    FOREIGN KEY (user_id) REFERENCES users (id)
);

-- 多张小票：一笔流水可以挂多张凭证；transactions.receipt_path 继续保留为「封面」，
-- 旧接口无痛兼容。path 存 data/receipts/<user_id>/ 下的文件名。
CREATE TABLE IF NOT EXISTS receipts (
    id             TEXT PRIMARY KEY,
    user_id        TEXT NOT NULL,
    transaction_id TEXT NOT NULL,
    path           TEXT NOT NULL,
    filename       TEXT NOT NULL DEFAULT '',
    size           INTEGER NOT NULL DEFAULT 0,
    content_type   TEXT NOT NULL DEFAULT '',
    created_at     TEXT NOT NULL,
    updated_at     TEXT NOT NULL,
    deleted_at     TEXT,
    FOREIGN KEY (user_id) REFERENCES users (id)
);

-- 汇率：rate = 1 单位该币种折合多少人民币；CNY 固定为 1。
CREATE TABLE IF NOT EXISTS fx_rates (
    code       TEXT PRIMARY KEY,
    rate       REAL NOT NULL,
    updated_at TEXT NOT NULL
);
"""

# schema 版本表：迁移本身仍是「探测 + 幂等」风格（每条自己判断要不要动手），
# 这张表只负责记录「已经走到哪一步」，排查线上库和写升级脚本时有个确定答案。
_SCHEMA_VERSION_SQL = """
-- 操作审计：账本内的关键写操作留痕（谁在什么时候改了什么），owner/admin 可查。
CREATE TABLE IF NOT EXISTS audit_logs (
    id         TEXT PRIMARY KEY,
    ledger_id  TEXT NOT NULL,
    user_id    TEXT NOT NULL,
    action     TEXT NOT NULL,
    target     TEXT NOT NULL DEFAULT '',
    detail     TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);

-- AI 记账：每用户一份模型配置。api_key 只在服务端使用，接口返回掩码。
CREATE TABLE IF NOT EXISTS ai_settings (
    user_id     TEXT PRIMARY KEY,
    enabled     INTEGER NOT NULL DEFAULT 1,
    base_url    TEXT NOT NULL DEFAULT '',
    model       TEXT NOT NULL DEFAULT '',
    api_key     TEXT NOT NULL DEFAULT '',
    daily_quota INTEGER NOT NULL DEFAULT 0,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users (id)
);

-- AI 调用配额：每人每天累计次数，成功后 +1。
CREATE TABLE IF NOT EXISTS ai_usage (
    user_id TEXT NOT NULL,
    day     TEXT NOT NULL,
    count   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (user_id, day),
    FOREIGN KEY (user_id) REFERENCES users (id)
);

CREATE TABLE IF NOT EXISTS schema_migrations (
    version    INTEGER PRIMARY KEY,
    name       TEXT NOT NULL,
    applied_at TEXT NOT NULL
);
"""

# 迁移编号与说明。新增迁移往后追加，历史编号不要改。
MIGRATIONS: tuple[tuple[int, str], ...] = (
    (1, "categories.i18n_key"),
    (2, "transactions.source"),
    (3, "transactions.fingerprint"),
    (4, "transactions.client_request_id"),
    (5, "transactions.receipt_path"),
    (6, "users.token_version"),
    (7, "budgets.add_category_dimension"),
    (8, "transactions.account_id_nullable"),
    (9, "transaction_tags"),
    (10, "recurring_rules"),
    # 二级分类：categories.parent_id 指向父分类；老库在表定义里没这一列
    (11, "categories.parent_id"),
    # 常用备注：记账页 chips 与自动积累
    (12, "quick_notes"),
    # 常用备注置顶
    (13, "quick_notes.pinned"),
    # 标签库：用户可增删改的标签清单
    (14, "user_tags"),
    # P2：记账模板
    (15, "templates"),
    # P2：借入借出 / 应收应付
    (16, "debts"),
    # P2：储蓄目标
    (17, "goals"),
    # P2：预算结转开关
    (18, "budgets.rollover"),
    # P2：一笔流水多张小票
    (19, "receipts"),
    # P2：信用卡账单日 / 还款日 / 额度
    (20, "accounts.credit_fields"),
    # P2：多币种（账户币种 + 流水原币金额与汇率 + 汇率表）
    (21, "currency_and_fx"),
    # P3：多账本（账本表 + 成员表 + 邀请码 + 业务表 ledger_id）
    (22, "ledgers"),
    # P3：家庭共享成员与邀请码
    (23, "ledger_members"),
    # P3：AA 分账
    (24, "transaction_splits"),
    # P3：通知中心
    (25, "notifications"),
    # P3：操作审计日志
    (26, "audit_logs"),
    # AI 记账：模型配置 + 每日配额
    (27, "ai_assistant"),
)

_MONTH_RE = re.compile(r"^\d{4}-(0[1-9]|1[0-2])$")

# 业务表清单：多账本迁移时统一回填 ledger_id、统一按账本过滤。
LEDGER_SCOPED_TABLES: tuple[str, ...] = (
    "accounts",
    "categories",
    "transactions",
    "budgets",
    "recurring_rules",
    "quick_notes",
    "templates",
    "debts",
    "goals",
    "receipts",
    "transaction_tags",
    "user_tags",
)


def ensure_default_ledger(conn: sqlite3.Connection, user_id: str, timestamp: str) -> str:
    """保证用户有一个默认账本，返回其 id。默认账本 id 就是 user_id。"""

    row = conn.execute(
        "SELECT id FROM ledgers WHERE id = ? AND deleted_at IS NULL",
        (user_id,),
    ).fetchone()
    if row is None:
        conn.execute(
            """
            INSERT INTO ledgers (
                id, owner_id, name, icon, currency, sort, created_at, updated_at, deleted_at
            ) VALUES (?, ?, ?, ?, 'CNY', 0, ?, ?, NULL)
            """,
            (user_id, user_id, "我的账本", "🏠", timestamp, timestamp),
        )
    conn.execute(
        """
        INSERT INTO ledger_members (
            ledger_id, user_id, role, created_at, updated_at, deleted_at
        ) VALUES (?, ?, 'owner', ?, ?, NULL)
        ON CONFLICT (ledger_id, user_id) DO UPDATE SET deleted_at = NULL, role = 'owner'
        """,
        (user_id, user_id, timestamp, timestamp),
    )
    return user_id


def backfill_ledgers(conn: sqlite3.Connection, timestamp: str) -> int:
    """老库升级：给每个用户补默认账本，并把 ledger_id 为空的行归到本人默认账本。"""

    users = conn.execute("SELECT id FROM users WHERE deleted_at IS NULL").fetchall()
    for row in users:
        ensure_default_ledger(conn, str(row["id"]), timestamp)
    filled = 0
    for table in LEDGER_SCOPED_TABLES:
        # 系统分类挂在 '__system__' 下，不归属任何账本，保持空串
        cursor = conn.execute(
            f"UPDATE {table} SET ledger_id = user_id WHERE ledger_id = '' AND user_id <> ?",
            (SYSTEM_USER_ID,),
        )
        filled += cursor.rowcount or 0
    return filled


# 轻量迁移：(表, 列, 列定义)。建表语句已含新列，这里只补已有库。
_COLUMN_MIGRATIONS: tuple[tuple[str, str, str], ...] = (
    # 系统分类的稳定翻译键，前端 t('category.' + i18n_key)；自定义分类为空串。
    ("categories", "i18n_key", "TEXT NOT NULL DEFAULT ''"),
    # 导入来源与去重指纹（fingerprint 为 sha256 前 16 位或外部订单号）
    ("transactions", "source", "TEXT NOT NULL DEFAULT ''"),
    ("transactions", "fingerprint", "TEXT"),
    # B1 幂等提交：同一 client_request_id 重放只落一条流水
    ("transactions", "client_request_id", "TEXT"),
    # B4 小票图片：保存相对文件名，二进制放在 data/receipts 下
    ("transactions", "receipt_path", "TEXT"),
    # 极老的库连墓碑列都没有，补上后 backfill 才能按「未删除用户」回填账本
    ("users", "deleted_at", "TEXT"),
    # B3 令牌代次：改密码 / 登出所有设备后 +1，旧 token 全部失效
    ("users", "token_version", "INTEGER NOT NULL DEFAULT 0"),
    # 二级分类：子分类挂到父分类下，统计按父分类汇总
    ("categories", "parent_id", "TEXT"),
    # 常用备注置顶
    ("quick_notes", "pinned", "INTEGER NOT NULL DEFAULT 0"),
    # 预算结转：开启后上月未花完的额度滚到本月
    ("budgets", "rollover", "INTEGER NOT NULL DEFAULT 0"),
    # 信用卡：额度、账单日、还款日（普通账户保持 0）
    ("accounts", "credit_limit", "INTEGER NOT NULL DEFAULT 0"),
    ("accounts", "bill_day", "INTEGER NOT NULL DEFAULT 0"),
    ("accounts", "due_day", "INTEGER NOT NULL DEFAULT 0"),
    # 多币种：账户币种；流水原币金额 + 汇率（amount 始终是折算后的人民币分）
    ("accounts", "currency", "TEXT NOT NULL DEFAULT 'CNY'"),
    ("transactions", "currency", "TEXT NOT NULL DEFAULT 'CNY'"),
    ("transactions", "original_amount", "INTEGER"),
    ("transactions", "rate", "REAL NOT NULL DEFAULT 1.0"),
    # P3 多账本：业务表统一带 ledger_id；系统分类固定空串（跨账本共用）
    ("accounts", "ledger_id", "TEXT NOT NULL DEFAULT ''"),
    ("categories", "ledger_id", "TEXT NOT NULL DEFAULT ''"),
    ("transactions", "ledger_id", "TEXT NOT NULL DEFAULT ''"),
    ("budgets", "ledger_id", "TEXT NOT NULL DEFAULT ''"),
    ("recurring_rules", "ledger_id", "TEXT NOT NULL DEFAULT ''"),
    ("quick_notes", "ledger_id", "TEXT NOT NULL DEFAULT ''"),
    ("templates", "ledger_id", "TEXT NOT NULL DEFAULT ''"),
    ("debts", "ledger_id", "TEXT NOT NULL DEFAULT ''"),
    ("goals", "ledger_id", "TEXT NOT NULL DEFAULT ''"),
    ("receipts", "ledger_id", "TEXT NOT NULL DEFAULT ''"),
    ("transaction_tags", "ledger_id", "TEXT NOT NULL DEFAULT ''"),
    ("user_tags", "ledger_id", "TEXT NOT NULL DEFAULT ''"),
)

# 记账不绑定账户：SQLite 无法直接去掉 NOT NULL，只能重建表。
# 旧库的 transactions.account_id 是 NOT NULL，这里复制数据到新表后替换。
_REBUILD_TRANSACTIONS_SQL = """
CREATE TABLE transactions_rebuild (
    id            TEXT PRIMARY KEY,
    user_id       TEXT NOT NULL,
    account_id    TEXT,
    to_account_id TEXT,
    category_id   TEXT,
    amount        INTEGER NOT NULL,
    type          TEXT NOT NULL,
    occurred_at   TEXT NOT NULL,
    note          TEXT NOT NULL DEFAULT '',
    source        TEXT NOT NULL DEFAULT '',
    fingerprint   TEXT,
    client_request_id TEXT,
    receipt_path  TEXT,
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    deleted_at    TEXT,
    FOREIGN KEY (user_id) REFERENCES users (id),
    FOREIGN KEY (account_id) REFERENCES accounts (id),
    FOREIGN KEY (to_account_id) REFERENCES accounts (id),
    FOREIGN KEY (category_id) REFERENCES categories (id)
);
INSERT INTO transactions_rebuild (
    id, user_id, account_id, to_account_id, category_id,
    amount, type, occurred_at, note, source, fingerprint,
    client_request_id, receipt_path, created_at, updated_at, deleted_at
)
SELECT
    id, user_id, account_id, to_account_id, category_id,
    amount, type, occurred_at, note, source, fingerprint,
    client_request_id, receipt_path, created_at, updated_at, deleted_at
FROM transactions;
DROP TABLE transactions;
ALTER TABLE transactions_rebuild RENAME TO transactions;
"""


_POST_MIGRATE_SQL = """
-- 预算：month 维度 + 可选分类维度；SQLite 部分唯一索引允许 category_id 为空的行。
-- 多账本后预算按账本唯一：同一用户不同账本可以有各自的总额预算
DROP INDEX IF EXISTS uq_budgets_total;
DROP INDEX IF EXISTS uq_budgets_category;
CREATE UNIQUE INDEX IF NOT EXISTS uq_budgets_total
    ON budgets (ledger_id, month) WHERE category_id IS NULL;
CREATE UNIQUE INDEX IF NOT EXISTS uq_budgets_category
    ON budgets (ledger_id, month, category_id) WHERE category_id IS NOT NULL;
-- 导入去重：同一条外部账单只入一次；删除后允许重新导入，所以条件带 deleted_at IS NULL。
CREATE UNIQUE INDEX IF NOT EXISTS uq_transactions_fingerprint
    ON transactions (user_id, fingerprint)
    WHERE fingerprint IS NOT NULL AND deleted_at IS NULL;
-- 幂等提交：同一请求标识只允许一条有效流水（并发时由唯一索引兜底）
CREATE UNIQUE INDEX IF NOT EXISTS uq_transactions_client_request
    ON transactions (user_id, client_request_id)
    WHERE client_request_id IS NOT NULL AND deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_transactions_user_source
    ON transactions (user_id, source, deleted_at);
CREATE INDEX IF NOT EXISTS idx_transaction_tags_user
    ON transaction_tags (user_id, tag);
CREATE INDEX IF NOT EXISTS idx_recurring_user
    ON recurring_rules (user_id, deleted_at, start_month);
-- 常用备注：同一用户同一条备注只保留一条，删掉后允许重新积累
CREATE UNIQUE INDEX IF NOT EXISTS uq_quick_notes_text
    ON quick_notes (user_id, text) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_quick_notes_user
    ON quick_notes (user_id, deleted_at, sort);
-- 标签库：同一用户同一个标签只留一条有效行
CREATE UNIQUE INDEX IF NOT EXISTS uq_user_tags
    ON user_tags (user_id, tag) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_user_tags_user
    ON user_tags (user_id, deleted_at, sort);
-- 记账模板 / 借入借出 / 储蓄目标：都按用户 + 墓碑 + 排序取列表
CREATE UNIQUE INDEX IF NOT EXISTS uq_templates_name
    ON templates (user_id, name) WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_templates_user
    ON templates (user_id, deleted_at, sort);
CREATE INDEX IF NOT EXISTS idx_debts_user
    ON debts (user_id, deleted_at, direction);
CREATE INDEX IF NOT EXISTS idx_goals_user
    ON goals (user_id, deleted_at, archived);
-- 多张小票：按流水取列表
CREATE INDEX IF NOT EXISTS idx_receipts_transaction
    ON receipts (user_id, transaction_id, deleted_at);
-- AA 分账 / 通知：按流水取分账、按用户取未读
CREATE INDEX IF NOT EXISTS idx_splits_transaction
    ON transaction_splits (transaction_id, deleted_at);
CREATE INDEX IF NOT EXISTS idx_splits_ledger
    ON transaction_splits (ledger_id, participant);
CREATE INDEX IF NOT EXISTS idx_notifications_user
    ON notifications (user_id, read_at, created_at DESC);
-- 多账本：成员表按用户查「我参与的账本」，业务表按账本过滤
CREATE INDEX IF NOT EXISTS idx_ledgers_owner
    ON ledgers (owner_id, deleted_at);
CREATE INDEX IF NOT EXISTS idx_ledger_members_user
    ON ledger_members (user_id, deleted_at);
CREATE INDEX IF NOT EXISTS idx_accounts_ledger
    ON accounts (ledger_id, deleted_at);
CREATE INDEX IF NOT EXISTS idx_categories_ledger
    ON categories (ledger_id, deleted_at);
CREATE INDEX IF NOT EXISTS idx_transactions_ledger
    ON transactions (ledger_id, occurred_at DESC);
-- 列表页排序索引：occurred_at 只到天、同一天靠 created_at/id 兜底，
-- 列顺序与 ORDER BY 完全一致（含 id DESC）才能消掉 TEMP B-TREE。
CREATE INDEX IF NOT EXISTS idx_transactions_ledger_order
    ON transactions (ledger_id, occurred_at DESC, created_at DESC, id DESC)
    WHERE deleted_at IS NULL;
CREATE INDEX IF NOT EXISTS idx_budgets_ledger
    ON budgets (ledger_id, month);
-- 其余账本隔离表的 ledger_id 索引：原来只有 user_id 索引，多账本切换后
-- 按账本过滤会退化成扫全表
CREATE INDEX IF NOT EXISTS idx_recurring_ledger
    ON recurring_rules (ledger_id, deleted_at, start_month);
CREATE INDEX IF NOT EXISTS idx_quick_notes_ledger
    ON quick_notes (ledger_id, deleted_at, sort);
CREATE INDEX IF NOT EXISTS idx_templates_ledger
    ON templates (ledger_id, deleted_at, sort);
CREATE INDEX IF NOT EXISTS idx_debts_ledger
    ON debts (ledger_id, deleted_at, direction);
CREATE INDEX IF NOT EXISTS idx_goals_ledger
    ON goals (ledger_id, deleted_at, archived);
CREATE INDEX IF NOT EXISTS idx_receipts_ledger
    ON receipts (ledger_id, transaction_id, deleted_at);
CREATE INDEX IF NOT EXISTS idx_transaction_tags_ledger
    ON transaction_tags (ledger_id, tag);
CREATE INDEX IF NOT EXISTS idx_user_tags_ledger
    ON user_tags (ledger_id, deleted_at, sort);
-- 审计日志：按账本倒序翻页
CREATE INDEX IF NOT EXISTS idx_audit_logs_ledger
    ON audit_logs (ledger_id, created_at DESC);
"""

_REBUILD_BUDGETS_SQL = """
CREATE TABLE budgets_rebuild (
    user_id     TEXT NOT NULL,
    month       TEXT NOT NULL,
    category_id TEXT,
    amount      INTEGER NOT NULL DEFAULT 0,
    updated_at  TEXT NOT NULL,
    FOREIGN KEY (user_id) REFERENCES users (id)
);
INSERT INTO budgets_rebuild (user_id, month, category_id, amount, updated_at)
SELECT user_id, month, NULL, amount, updated_at FROM budgets;
DROP TABLE budgets;
ALTER TABLE budgets_rebuild RENAME TO budgets;
"""


def now_iso() -> str:
    """服务端时间戳，统一 UTC、秒级 ISO8601。"""

    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def local_now_iso() -> str:
    """记账发生时间默认值：使用服务器本地时间，不写时区，方便按月归类。"""

    return datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def current_month() -> str:
    """当前月份，格式 YYYY-MM。"""

    return datetime.now().strftime("%Y-%m")


def is_valid_month(value: str | None) -> bool:
    return bool(value and _MONTH_RE.match(value))


def shift_month(month: str, delta: int) -> str:
    """在 YYYY-MM 上前后移动 delta 个月。"""

    year, mon = (int(part) for part in month.split("-", 1))
    index = year * 12 + (mon - 1) + delta
    return f"{index // 12:04d}-{index % 12 + 1:02d}"


def month_range(month: str) -> tuple[str, str]:
    """返回左闭右开的 occurred_at 字符串范围。

    发生时间允许存 "YYYY-MM-DD" 或 "YYYY-MM-DDTHH:MM:SS"，
    因此用 "YYYY-MM-01" ~ "下月-01" 的字符串比较即可覆盖整月。
    """

    return f"{month}-01", f"{shift_month(month, 1)}-01"


def escape_like(value: str) -> str:
    """转义 SQLite LIKE 中的通配符，配合 ESCAPE '\\' 使用。"""

    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row is not None else None


class Database:
    """轻量数据库封装，不持有长连接。"""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        if str(path) != ":memory:":
            self.path.parent.mkdir(parents=True, exist_ok=True)

    def connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.path), timeout=30.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA synchronous = NORMAL")
        conn.execute("PRAGMA busy_timeout = 5000")
        return conn

    def initialize(self) -> None:
        """建表 + 轻量迁移 + 开启 WAL。可重复执行。"""

        conn = self.connect()
        try:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(SCHEMA_SQL)
            conn.executescript(_SCHEMA_VERSION_SQL)
            rebuilt = self._migrate(conn)
            if rebuilt:
                # 重建表会连带删除索引，重跑幂等建表语句补回索引。
                conn.executescript(SCHEMA_SQL)
            conn.executescript(_POST_MIGRATE_SQL)
            backfill_ledgers(conn, now_iso())
            self._record_migrations(conn)
            conn.commit()
        finally:
            conn.close()

    def _migrate(self, conn: sqlite3.Connection) -> bool:
        """按需补列、按需重建表；返回是否重建了 transactions。"""

        def _add_missing_columns() -> None:
            """把 _COLUMN_MIGRATIONS 里缺的列补齐（重建表之后还要再跑一次）。"""

            for table, column, definition in _COLUMN_MIGRATIONS:
                existing = {
                    row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
                }
                if column not in existing:
                    conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")

        _add_missing_columns()

        # 记账允许不绑定账户：旧库 account_id 仍是 NOT NULL 时重建表。
        # 预算支持按分类：旧表主键是 (user_id, month)，加维度只能整表重建。
        budget_columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(budgets)").fetchall()
        }
        if "category_id" not in budget_columns:
            conn.executescript(_REBUILD_BUDGETS_SQL)

        columns = {
            row["name"]: row for row in conn.execute("PRAGMA table_info(transactions)").fetchall()
        }
        account_column = columns.get("account_id")
        if account_column is not None and account_column["notnull"]:
            conn.executescript(_REBUILD_TRANSACTIONS_SQL)
            # 重建脚本只落基础列，重建后必须把后续版本加的列（ledger_id/currency…）再补一遍，
            # 否则 _POST_MIGRATE_SQL 里按 ledger_id 建索引会报「no such column」。
            _add_missing_columns()
            return True
        return False

    def _record_migrations(self, conn: sqlite3.Connection) -> None:
        """把已执行的迁移登记进版本表；已记录的不覆盖（保留首次执行时间）。"""

        stamp = now_iso()
        for version, name in MIGRATIONS:
            conn.execute(
                "INSERT OR IGNORE INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (version, name, stamp),
            )

    def schema_version(self) -> int:
        """当前 schema 版本（版本表里最大的编号）；空库或没有版本表时返回 0。"""

        try:
            value = self.scalar("SELECT MAX(version) FROM schema_migrations")
        except sqlite3.OperationalError:
            return 0
        return int(value or 0)

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        """只读连接；调用方负责关闭（由本上下文负责）。"""

        conn = self.connect()
        try:
            yield conn
        finally:
            conn.close()

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Connection]:
        """写事务：BEGIN IMMEDIATE，异常整体回滚，正常提交。"""

        conn = self.connect()
        try:
            conn.execute("BEGIN IMMEDIATE")
            yield conn
            if conn.in_transaction:
                conn.commit()
        except BaseException:
            if conn.in_transaction:
                conn.rollback()
            raise
        finally:
            conn.close()

    def fetchone(self, sql: str, params: Sequence[Any] = ()) -> sqlite3.Row | None:
        with self.connection() as conn:
            return conn.execute(sql, params).fetchone()

    def fetchall(self, sql: str, params: Sequence[Any] = ()) -> list[sqlite3.Row]:
        with self.connection() as conn:
            return conn.execute(sql, params).fetchall()

    def scalar(self, sql: str, params: Sequence[Any] = ()) -> Any:
        row = self.fetchone(sql, params)
        return row[0] if row is not None else None

    def execute(self, sql: str, params: Sequence[Any] = ()) -> int:
        """独立的写语句（自带事务），返回受影响行数。"""

        with self.transaction() as conn:
            return conn.execute(sql, params).rowcount
