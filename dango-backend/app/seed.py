"""系统分类种子数据。

系统分类 user_id 固定为 '__system__'，所有用户只读。
分类 id 用 UUIDv5 生成，保证每次建库/重启后保持一致。
每个系统分类带稳定 i18n_key（如 food / salary），前端按 key 本地化，
数据库里只留一份中文名做兜底与导出。
"""

from __future__ import annotations

import uuid

from .db import SYSTEM_USER_ID, Database, now_iso

# 固定命名空间，只用于生成稳定的系统分类 id
_SYSTEM_NAMESPACE = uuid.UUID("3c1f5c2e-9a8b-4f6d-8e7a-1b2c3d4e5f60")

# (名称, 类型, i18n_key, emoji, 颜色, 排序)
SYSTEM_CATEGORIES: tuple[tuple[str, str, str, str, str, int], ...] = (
    ("餐饮", "expense", "food", "🍜", "#FF8A65", 10),
    ("交通", "expense", "transport", "🚌", "#42A5F5", 20),
    ("购物", "expense", "shopping", "🛍️", "#AB47BC", 30),
    ("居住", "expense", "housing", "🏠", "#8D6E63", 40),
    ("娱乐", "expense", "entertainment", "🎮", "#FFCA28", 50),
    ("医疗", "expense", "medical", "💊", "#EF5350", 60),
    ("教育", "expense", "education", "📚", "#26A69A", 70),
    ("人情", "expense", "gift", "🎁", "#EC407A", 80),
    ("其他", "expense", "other", "📦", "#9E9E9E", 90),
    ("宠物", "expense", "pet", "🐱", "#FF8A65", 100),
    ("旅行", "expense", "travel", "✈️", "#26C6DA", 110),
    ("数码", "expense", "digital", "📱", "#5C6BC0", 120),
    ("服饰", "expense", "clothing", "👕", "#EC407A", 130),
    ("运动", "expense", "sport", "⚽", "#66BB6A", 140),
    ("咖啡", "expense", "coffee", "☕", "#8D6E63", 150),
    ("零食", "expense", "snack", "🍪", "#FFA726", 160),
    ("通讯", "expense", "telecom", "📶", "#42A5F5", 170),
    ("保险", "expense", "insurance", "🛡️", "#78909C", 180),
    ("汽车", "expense", "car", "🚗", "#EF5350", 190),
    ("母婴", "expense", "baby", "🍼", "#F06292", 200),
    ("捐赠", "expense", "donation", "🤝", "#26A69A", 210),
    ("工资", "income", "salary", "💰", "#66BB6A", 10),
    ("奖金", "income", "bonus", "🏆", "#FFA726", 20),
    ("理财", "income", "investment", "📈", "#29B6F6", 30),
    ("兼职", "income", "parttime", "💼", "#5C6BC0", 40),
    ("其他收入", "income", "other_income", "✨", "#9E9E9E", 50),
    ("红包", "income", "red_packet", "🧧", "#EF5350", 60),
    ("报销", "income", "reimbursement", "🧾", "#42A5F5", 70),
    ("退款", "income", "refund", "↩️", "#26A69A", 80),
    ("利息", "income", "interest", "🏦", "#66BB6A", 90),
    ("租金", "income", "rent_income", "🏠", "#8D6E63", 100),
    ("稿费", "income", "royalty", "✍️", "#AB47BC", 110),
)


def system_category_id(kind: str, name: str) -> str:
    return str(uuid.uuid5(_SYSTEM_NAMESPACE, f"dango:{kind}:{name}"))


def seed_system_categories(db: Database) -> None:
    """幂等写入系统分类；已存在的 id 只补 i18n_key，不覆盖用户数据。"""

    timestamp = now_iso()
    with db.transaction() as conn:
        for name, kind, i18n_key, icon, color, sort in SYSTEM_CATEGORIES:
            category_id = system_category_id(kind, name)
            conn.execute(
                """
                INSERT OR IGNORE INTO categories (
                    id, user_id, name, i18n_key, kind, icon, color, parent_id, sort,
                    created_at, updated_at, deleted_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?, NULL)
                """,
                (
                    category_id,
                    SYSTEM_USER_ID,
                    name,
                    i18n_key,
                    kind,
                    icon,
                    color,
                    sort,
                    timestamp,
                    timestamp,
                ),
            )
            # 老库升级：历史行没有 i18n_key，按 id 回填
            conn.execute(
                """
                UPDATE categories
                SET i18n_key = ?
                WHERE id = ? AND i18n_key = '' AND user_id = ?
                """,
                (i18n_key, category_id, SYSTEM_USER_ID),
            )
