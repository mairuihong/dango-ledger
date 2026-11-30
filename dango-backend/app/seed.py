"""系统分类与预设标签种子数据。

系统分类 user_id 固定为 '__system__'，所有用户只读。
分类 id 用 UUIDv5 生成，保证每次建库/重启后保持一致。
每个系统分类带稳定 i18n_key（如 food / salary），前端按 key 本地化，
数据库里只留一份中文名做兜底与导出。

二级分类（小分类）：`parent_id` 指向同 kind 的父分类，例如「餐饮」下的
「奶茶 / 外卖 / 食材」。统计与预算按父分类汇总，记账时可选到子分类。

预设标签：首次使用时灌进 user_tags 表，之后由用户自己增删改名；
`/api/tags` 仍把它们和用户真实用过的标签一起返回，前端 `tagLabel()` 按 i18n_key 本地化。
"""

from __future__ import annotations

import sqlite3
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

# 二级分类：(父分类 i18n_key, 名称, 类型, i18n_key, emoji, 排序偏移)
# 排序偏移从 1 开始，插在父分类后面；父分类之间间隔 10，不会撞到下一个父分类。
SYSTEM_SUB_CATEGORIES: tuple[tuple[str, str, str, str, str, int], ...] = (
    ("food", "早餐", "expense", "food_breakfast", "🥐", 1),
    ("food", "外卖", "expense", "food_takeout", "🛵", 2),
    ("food", "奶茶", "expense", "food_milk_tea", "🧋", 3),
    ("food", "小吃", "expense", "food_snack", "🍢", 4),
    ("food", "食材", "expense", "food_groceries", "🥬", 5),
    ("food", "聚餐", "expense", "food_dinner", "🍲", 6),
    ("transport", "地铁", "expense", "transport_metro", "🚇", 1),
    ("transport", "公交", "expense", "transport_bus", "🚌", 2),
    ("transport", "打车", "expense", "transport_taxi", "🚕", 3),
    ("transport", "加油", "expense", "transport_fuel", "⛽", 4),
    ("transport", "停车", "expense", "transport_parking", "🅿️", 5),
    ("transport", "单车", "expense", "transport_bike", "🚲", 6),
    ("shopping", "日用品", "expense", "shopping_daily", "🧴", 1),
    ("shopping", "美妆", "expense", "shopping_beauty", "💄", 2),
    ("shopping", "家居", "expense", "shopping_home", "🛋️", 3),
    ("shopping", "会员", "expense", "shopping_member", "🎫", 4),
    ("housing", "房租", "expense", "housing_rent", "🏠", 1),
    ("housing", "水电", "expense", "housing_utility", "💡", 2),
    ("housing", "物业", "expense", "housing_property", "🧾", 3),
    ("housing", "宽带", "expense", "housing_net", "🌐", 4),
    ("entertainment", "电影", "expense", "entertainment_movie", "🎬", 1),
    ("entertainment", "游戏", "expense", "entertainment_game", "🕹️", 2),
    ("entertainment", "聚会", "expense", "entertainment_party", "🎉", 3),
    ("entertainment", "演唱会", "expense", "entertainment_concert", "🎤", 4),
    ("medical", "药品", "expense", "medical_drug", "💊", 1),
    ("medical", "门诊", "expense", "medical_clinic", "🏥", 2),
    ("medical", "体检", "expense", "medical_checkup", "🩺", 3),
    ("medical", "牙科", "expense", "medical_dental", "🦷", 4),
    ("education", "书籍", "expense", "education_book", "📖", 1),
    ("education", "课程", "expense", "education_course", "🎓", 2),
    ("education", "学费", "expense", "education_tuition", "🏫", 3),
    ("education", "培训", "expense", "education_training", "✏️", 4),
    ("travel", "机票", "expense", "travel_flight", "✈️", 1),
    ("travel", "住宿", "expense", "travel_hotel", "🏨", 2),
    ("travel", "门票", "expense", "travel_ticket", "🎫", 3),
    ("travel", "签证", "expense", "travel_visa", "🛂", 4),
    ("salary", "基本工资", "income", "salary_base", "💰", 1),
    ("salary", "加班费", "income", "salary_overtime", "⏰", 2),
    ("salary", "补贴", "income", "salary_allowance", "🧾", 3),
    ("bonus", "年终奖", "income", "bonus_year_end", "🎆", 1),
    ("bonus", "绩效", "income", "bonus_performance", "📈", 2),
)

# 预设标签：(标签原文, i18n_key, 排序)。只是建议，用户仍可自由输入。
SYSTEM_TAGS: tuple[tuple[str, str, int], ...] = (
    ("刚需", "essential", 10),
    ("偶尔", "occasional", 20),
    ("超值", "good_deal", 30),
    ("囤货", "stock_up", 40),
    ("外卖", "takeout", 50),
    ("通勤", "commute", 60),
    ("请客", "host", 70),
    ("报销", "reimburse", 80),
    ("公司", "company", 90),
    ("家庭", "family", 100),
    ("旅行", "travel", 110),
    ("礼物", "gift", 120),
    ("会员", "membership", 130),
    ("冲动消费", "impulse", 140),
    ("大额", "big_ticket", 150),
    ("固定支出", "fixed", 160),
    ("一次性", "one_off", 170),
    ("健康", "health", 180),
    ("学习", "study", 190),
    ("副业", "side_hustle", 200),
)


# 子分类沿用父分类的主题色，避免调色板膨胀
_PARENT_COLOR: dict[str, str] = {
    i18n_key: color for _name, _kind, i18n_key, _icon, color, _sort in SYSTEM_CATEGORIES
}


def system_category_id(kind: str, name: str) -> str:
    return str(uuid.uuid5(_SYSTEM_NAMESPACE, f"dango:{kind}:{name}"))


def system_subcategory_id(kind: str, i18n_key: str) -> str:
    return str(uuid.uuid5(_SYSTEM_NAMESPACE, f"dango:sub:{kind}:{i18n_key}"))


def seed_system_categories(db: Database) -> None:
    """幂等写入系统分类（含二级分类）；已存在的 id 只补 i18n_key，不覆盖用户数据。"""

    timestamp = now_iso()
    parent_sort = {
        i18n_key: sort for _name, _kind, i18n_key, _icon, _color, sort in SYSTEM_CATEGORIES
    }
    parent_id_of: dict[str, str] = {}
    for name, kind, i18n_key, _icon, _color, _sort in SYSTEM_CATEGORIES:
        parent_id_of[i18n_key] = system_category_id(kind, name)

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

        for parent_key, name, kind, i18n_key, icon, sort in SYSTEM_SUB_CATEGORIES:
            category_id = system_subcategory_id(kind, i18n_key)
            parent_id = parent_id_of.get(parent_key)
            if parent_id is None:
                continue
            conn.execute(
                """
                INSERT OR IGNORE INTO categories (
                    id, user_id, name, i18n_key, kind, icon, color, parent_id, sort,
                    created_at, updated_at, deleted_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                """,
                (
                    category_id,
                    SYSTEM_USER_ID,
                    name,
                    i18n_key,
                    kind,
                    icon,
                    _PARENT_COLOR.get(parent_key, "#9E9E9E"),
                    parent_id,
                    parent_sort.get(parent_key, 0) + sort,
                    timestamp,
                    timestamp,
                ),
            )
            # 老库升级：子分类行可能已存在但没有 parent_id
            conn.execute(
                """
                UPDATE categories
                SET parent_id = ?
                WHERE id = ? AND parent_id IS NULL AND user_id = ?
                """,
                (parent_id, category_id, SYSTEM_USER_ID),
            )
            conn.execute(
                """
                UPDATE categories
                SET i18n_key = ?
                WHERE id = ? AND i18n_key = '' AND user_id = ?
                """,
                (i18n_key, category_id, SYSTEM_USER_ID),
            )


def ensure_user_tags(conn: sqlite3.Connection, user_id: str, timestamp: str) -> None:
    """首次使用时把预设标签灌进 user_tags；已有任何标签（含已删）就不再动。

    用「已经有过标签」而不是「当前有有效标签」判断，避免用户把标签全删光后
    下次进标签页又被预设塞回来。
    """

    row = conn.execute(
        "SELECT COUNT(*) AS n FROM user_tags WHERE user_id = ?",
        (user_id,),
    ).fetchone()
    if row is not None and int(row["n"] or 0) > 0:
        return
    for name, i18n_key, sort in SYSTEM_TAGS:
        conn.execute(
            """
            INSERT INTO user_tags (
                id, user_id, ledger_id, tag, i18n_key, sort, created_at, updated_at, deleted_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL)
            """,
            (str(uuid.uuid4()), user_id, user_id, name, i18n_key, sort, timestamp, timestamp),
        )
