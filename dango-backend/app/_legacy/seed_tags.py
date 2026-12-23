"""预设标签：v2 简化后标签体系下线，这段种子代码随 _legacy/tags.py 一起保留、不加载。"""

from __future__ import annotations

import sqlite3
import uuid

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

