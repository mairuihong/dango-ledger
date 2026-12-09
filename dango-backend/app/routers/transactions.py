"""流水接口：增删改查、分页/搜索/月份筛选、转账配对和余额联动。"""

from __future__ import annotations

import sqlite3
import uuid
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query, status

from ..audit import record
from ..db import (
    SYSTEM_USER_ID,
    Database,
    escape_like,
    local_now_iso,
    month_range,
    now_iso,
)
from ..deps import get_current_user, get_db, get_ledger_id
from ..errors import AppError
from ..schemas import (
    DATE_PATTERN,
    MAX_AMOUNT,
    MONTH_PATTERN,
    TransactionBatchCategory,
    TransactionBatchIds,
    TransactionCreate,
    TransactionPatch,
)
from .quick_notes import remember_note

router = APIRouter(prefix="/transactions", tags=["流水"])

# 分类可见性：系统分类 + 当前用户自己的分类
_TX_FROM = """
FROM transactions t
LEFT JOIN accounts a ON a.id = t.account_id
LEFT JOIN accounts ta ON ta.id = t.to_account_id
LEFT JOIN categories c
       ON c.id = t.category_id
      AND (c.ledger_id = t.ledger_id OR c.user_id = '__system__')
"""

_TX_COLUMNS = """
t.id, t.type, t.amount, t.account_id, t.to_account_id, t.category_id,
t.occurred_at, t.note, t.source, t.receipt_path,
t.currency, t.original_amount, t.rate, t.created_at, t.updated_at,
a.name AS account_name,
ta.name AS to_account_name,
c.name AS category_name,
c.i18n_key AS category_i18n_key,
c.icon AS category_icon,
c.color AS category_color
"""


def transaction_public(row: Any, tags: list[str] | None = None) -> dict[str, Any]:
    return {
        "id": row["id"],
        "type": row["type"],
        "amount": row["amount"],
        "account_id": row["account_id"],
        "account_name": row["account_name"],
        "to_account_id": row["to_account_id"],
        "to_account_name": row["to_account_name"],
        "category_id": row["category_id"],
        "category_name": row["category_name"],
        "category_i18n_key": row["category_i18n_key"] or "",
        "category_icon": row["category_icon"],
        "category_color": row["category_color"],
        "occurred_at": row["occurred_at"],
        "note": row["note"],
        "source": row["source"],
        "has_receipt": bool(row["receipt_path"]),
        # 多币种：amount 是折算后的人民币分，original_amount 是原币分。
        "currency": row["currency"] or "CNY",
        "original_amount": row["original_amount"],
        "rate": float(row["rate"] or 1.0),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "tags": tags or [],
    }


def _get_active_transaction(
    conn: sqlite3.Connection, user_id: str, transaction_id: str
) -> sqlite3.Row:
    row = conn.execute(
        """
        SELECT *
        FROM transactions
        WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL
        """,
        (transaction_id, user_id),
    ).fetchone()
    if row is None:
        raise AppError("transaction.not_found", status.HTTP_404_NOT_FOUND, "流水不存在")
    return row


def _validate_account(conn: sqlite3.Connection, user_id: str, account_id: str) -> sqlite3.Row:
    row = conn.execute(
        """
        SELECT id, name, balance
        FROM accounts
        WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL
        """,
        (account_id, user_id),
    ).fetchone()
    if row is None:
        raise AppError("transaction.account_not_found", status.HTTP_404_NOT_FOUND, "账户不存在")
    return row


def _validate_category(
    conn: sqlite3.Connection, user_id: str, category_id: str, tx_type: str
) -> sqlite3.Row:
    row = conn.execute(
        """
        SELECT id, kind
        FROM categories
        WHERE id = ?
          AND deleted_at IS NULL
          AND (ledger_id = ? OR user_id = ?)
        """,
        (category_id, user_id, SYSTEM_USER_ID),
    ).fetchone()
    if row is None:
        raise AppError("transaction.category_not_found", status.HTTP_404_NOT_FOUND, "分类不存在")
    if row["kind"] != tx_type:
        raise AppError(
            "transaction.category_kind_mismatch",
            status.HTTP_400_BAD_REQUEST,
            "分类类型与流水类型不一致",
        )
    return row


def _change_balance(conn: sqlite3.Connection, account_id: str, delta: int, timestamp: str) -> None:
    """在事务内更新账户余额；账户必须存在且未删除。"""

    cursor = conn.execute(
        """
        UPDATE accounts
        SET balance = balance + ?, updated_at = ?
        WHERE id = ? AND deleted_at IS NULL
        """,
        (delta, timestamp, account_id),
    )
    if cursor.rowcount == 0:
        raise AppError(
            "transaction.account_unavailable",
            status.HTTP_409_CONFLICT,
            "账户不存在或已删除，无法更新余额",
        )


def _find_transfer_pair(
    conn: sqlite3.Connection, user_id: str, tx: sqlite3.Row
) -> sqlite3.Row | None:
    """按“account_id/to_account_id 互换 + type=transfer_in + 未删除”找配对。"""

    if tx["type"] == "transfer":
        pair_type = "transfer_in"
        account_id = tx["to_account_id"]
        to_account_id = tx["account_id"]
    elif tx["type"] == "transfer_in":
        pair_type = "transfer"
        account_id = tx["to_account_id"]
        to_account_id = tx["account_id"]
    else:
        return None

    if not account_id or not to_account_id:
        return None

    return conn.execute(
        """
        SELECT *
        FROM transactions
        WHERE ledger_id = ?
          AND type = ?
          AND account_id = ?
          AND to_account_id = ?
          AND deleted_at IS NULL
          AND id <> ?
        ORDER BY
            CASE WHEN amount = ? THEN 0 ELSE 1 END,
            CASE WHEN occurred_at = ? THEN 0 ELSE 1 END,
            created_at ASC,
            rowid ASC
        LIMIT 1
        """,
        (
            user_id,
            pair_type,
            account_id,
            to_account_id,
            tx["id"],
            tx["amount"],
            tx["occurred_at"],
        ),
    ).fetchone()


def _tags_for(db: Database, user_id: str, ids: list[str]) -> dict[str, list[str]]:
    """批量取标签，避免列表页 N+1 查询。"""

    if not ids:
        return {}
    placeholders = ",".join("?" * len(ids))
    rows = db.fetchall(
        f"""
        SELECT transaction_id, tag
        FROM transaction_tags
        WHERE ledger_id = ? AND transaction_id IN ({placeholders})
        ORDER BY tag ASC
        """,
        [user_id, *ids],
    )
    mapping: dict[str, list[str]] = {}
    for row in rows:
        mapping.setdefault(str(row["transaction_id"]), []).append(str(row["tag"]))
    return mapping


def _replace_tags(
    conn: sqlite3.Connection, user_id: str, transaction_id: str, tags: list[str]
) -> None:
    conn.execute(
        "DELETE FROM transaction_tags WHERE ledger_id = ? AND transaction_id = ?",
        (user_id, transaction_id),
    )
    if not tags:
        return
    timestamp = now_iso()
    conn.executemany(
        "INSERT OR IGNORE INTO transaction_tags (user_id, ledger_id, transaction_id, tag, created_at) "
        "VALUES (?, ?, ?, ?, ?)",
        [(user_id, user_id, transaction_id, tag, timestamp) for tag in tags],
    )


def _replay_transaction(db: Database, user_id: str, request_id: str) -> dict[str, Any] | None:
    """B1 幂等回放：按 client_request_id 找回已经落库的流水。"""

    row = db.fetchone(
        """
        SELECT id
        FROM transactions
        WHERE ledger_id = ? AND client_request_id = ? AND deleted_at IS NULL
        ORDER BY created_at ASC
        LIMIT 1
        """,
        (user_id, request_id),
    )
    if row is None:
        return None
    found = _fetch_joined(db, user_id, str(row["id"]))
    if found is None:
        return None
    found["idempotent"] = True
    return found


def restore_transaction_rows(
    conn: sqlite3.Connection, user_id: str, transaction_id: str, timestamp: str
) -> str:
    """把已软删的流水恢复成有效行，并回补账户余额；返回真正被恢复的那条 id。

    转账是成对的两行（transfer + transfer_in），恢复其中任一都会把两条一起恢复，
    返回值是主行（type=transfer）的 id，方便前端跳转到可编辑的那条。
    调用方负责提供事务连接（回收站接口与 transactions 路由共用这段逻辑）。
    """

    row = conn.execute(
        """
        SELECT * FROM transactions
        WHERE id = ? AND ledger_id = ? AND deleted_at IS NOT NULL
        """,
        (transaction_id, user_id),
    ).fetchone()
    if row is None:
        raise AppError("transaction.not_found", status.HTTP_404_NOT_FOUND, "流水不存在或未删除")

    if row["type"] in ("transfer", "transfer_in"):
        primary = (
            row
            if row["type"] == "transfer"
            else conn.execute(
                """
            SELECT * FROM transactions
            WHERE ledger_id = ? AND type = 'transfer' AND account_id = ? AND to_account_id = ?
              AND deleted_at IS NOT NULL AND id <> ?
            ORDER BY deleted_at DESC LIMIT 1
            """,
                (user_id, row["to_account_id"], row["account_id"], row["id"]),
            ).fetchone()
        )
        if primary is None:
            raise AppError(
                "transaction.transfer_pair_missing_restore",
                status.HTTP_409_CONFLICT,
                "转账配对记录缺失，无法恢复",
            )
        conn.execute(
            """
            UPDATE transactions SET deleted_at = NULL, updated_at = ?
            WHERE ledger_id = ? AND (
                id = ? OR (type = 'transfer_in' AND account_id = ? AND to_account_id = ?)
            ) AND deleted_at IS NOT NULL
            """,
            (
                timestamp,
                user_id,
                primary["id"],
                primary["to_account_id"],
                primary["account_id"],
            ),
        )
        _change_balance(conn, primary["account_id"], -int(primary["amount"]), timestamp)
        _change_balance(conn, primary["to_account_id"], int(primary["amount"]), timestamp)
        # 分账跟着流水一起恢复，避免回收站里出现「活着但没人认领」的分摊。
        conn.execute(
            """
            UPDATE transaction_splits SET deleted_at = NULL, updated_at = ?
            WHERE ledger_id = ? AND transaction_id IN (?, ?) AND deleted_at IS NOT NULL
            """,
            (timestamp, user_id, primary["id"], row["id"]),
        )
        return str(primary["id"])

    conn.execute(
        """
        UPDATE transactions SET deleted_at = NULL, updated_at = ?
        WHERE id = ? AND ledger_id = ?
        """,
        (timestamp, transaction_id, user_id),
    )
    if row["account_id"]:
        delta = -int(row["amount"]) if row["type"] == "expense" else int(row["amount"])
        _change_balance(conn, row["account_id"], delta, timestamp)
    conn.execute(
        """
        UPDATE transaction_splits SET deleted_at = NULL, updated_at = ?
        WHERE ledger_id = ? AND transaction_id = ? AND deleted_at IS NOT NULL
        """,
        (timestamp, user_id, transaction_id),
    )
    return transaction_id


def _fetch_joined(db: Database, user_id: str, transaction_id: str) -> dict[str, Any] | None:
    row = db.fetchone(
        f"""
        SELECT {_TX_COLUMNS}
        {_TX_FROM}
        WHERE t.id = ? AND t.ledger_id = ? AND t.deleted_at IS NULL
        """,
        (transaction_id, user_id),
    )
    if row is None:
        return None
    tags = _tags_for(db, user_id, [str(row["id"])]).get(str(row["id"]), [])
    return transaction_public(row, tags)


@router.get("", summary="流水列表（月份 / 关键字 / 多条件筛选 / 分页）")
def list_transactions(
    month: str | None = Query(default=None, pattern=MONTH_PATTERN),
    keyword: str | None = Query(default=None, max_length=100),
    tx_type: Literal["expense", "income", "transfer"] | None = Query(default=None, alias="type"),
    category_id: str | None = Query(default=None, max_length=64),
    account_id: str | None = Query(default=None, max_length=64),
    min_amount: int | None = Query(default=None, ge=0, le=MAX_AMOUNT),
    max_amount: int | None = Query(default=None, ge=0, le=MAX_AMOUNT),
    start_date: str | None = Query(default=None, pattern=DATE_PATTERN),
    end_date: str | None = Query(default=None, pattern=DATE_PATTERN),
    tag: str | None = Query(default=None, max_length=16),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    conditions = ["t.ledger_id = ?", "t.deleted_at IS NULL", "t.type <> 'transfer_in'"]
    params: list[Any] = [user_id]

    if min_amount is not None and max_amount is not None and min_amount > max_amount:
        raise AppError(
            "transaction.amount_range_invalid",
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "min_amount 不能大于 max_amount",
        )
    if start_date is not None and end_date is not None and start_date > end_date:
        raise AppError(
            "transaction.date_range_invalid",
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "start_date 不能晚于 end_date",
        )

    if month:
        start, end = month_range(month)
        conditions.append("t.occurred_at >= ? AND t.occurred_at < ?")
        params.extend([start, end])

    cleaned_keyword = (keyword or "").strip()
    if cleaned_keyword:
        pattern = f"%{escape_like(cleaned_keyword)}%"
        # 关键字同时搜备注、分类名、转出/转入账户名和账单标签
        conditions.append(
            "(t.note LIKE ? ESCAPE '\\' OR c.name LIKE ? ESCAPE '\\' "
            "OR a.name LIKE ? ESCAPE '\\' OR ta.name LIKE ? ESCAPE '\\' "
            "OR t.id IN (SELECT tt.transaction_id FROM transaction_tags tt "
            "WHERE tt.user_id = t.user_id AND tt.tag LIKE ? ESCAPE '\\'))"
        )
        params.extend([pattern, pattern, pattern, pattern, pattern])

    if tx_type:
        conditions.append("t.type = ?")
        params.append(tx_type)

    if category_id and category_id.strip():
        conditions.append("t.category_id = ?")
        params.append(category_id.strip())

    if account_id and account_id.strip():
        conditions.append("(t.account_id = ? OR t.to_account_id = ?)")
        params.extend([account_id.strip(), account_id.strip()])

    if min_amount is not None:
        conditions.append("t.amount >= ?")
        params.append(min_amount)

    if max_amount is not None:
        conditions.append("t.amount <= ?")
        params.append(max_amount)

    if start_date is not None:
        conditions.append("substr(t.occurred_at, 1, 10) >= ?")
        params.append(start_date)

    if end_date is not None:
        conditions.append("substr(t.occurred_at, 1, 10) <= ?")
        params.append(end_date)

    if tag and tag.strip():
        conditions.append(
            "EXISTS (SELECT 1 FROM transaction_tags tt "
            "WHERE tt.transaction_id = t.id AND tt.user_id = t.user_id AND tt.tag = ?)"
        )
        params.append(tag.strip())

    where_sql = " AND ".join(conditions)
    total = db.scalar(
        f"SELECT COUNT(*) {_TX_FROM} WHERE {where_sql}",
        params,
    )

    offset = (page - 1) * page_size
    rows = db.fetchall(
        f"""
        SELECT {_TX_COLUMNS}
        {_TX_FROM}
        WHERE {where_sql}
        ORDER BY t.occurred_at DESC, t.created_at DESC, t.id DESC
        LIMIT ? OFFSET ?
        """,
        [*params, page_size, offset],
    )

    page_ids = [str(row["id"]) for row in rows]
    tag_map = _tags_for(db, user_id, page_ids)
    items = [transaction_public(row, tag_map.get(str(row["id"]), [])) for row in rows]

    return {
        "items": items,
        "total": int(total or 0),
        "page": page,
        "page_size": page_size,
    }


@router.get("/detail/{transaction_id}", summary="单条流水（编辑页回填用）")
def get_transaction(
    transaction_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    """编辑页只要一笔流水。

    以前前端没有单条接口，只能一页 100 条翻到第 10 页去找，最坏 10 次串行请求。
    """
    row = db.fetchone(
        f"""
        SELECT {_TX_COLUMNS}
        {_TX_FROM}
        WHERE t.id = ? AND t.ledger_id = ? AND t.deleted_at IS NULL
        """,
        [transaction_id, ledger_id],
    )
    if row is None:
        raise AppError("transaction.not_found", status.HTTP_404_NOT_FOUND, "流水不存在")
    tag_map = _tags_for(db, ledger_id, [transaction_id])
    return transaction_public(row, tag_map.get(transaction_id, []))


@router.post("", summary="新增流水（转账自动配对；支持 client_request_id 幂等）")
def create_transaction(
    payload: TransactionCreate,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    actor_id = str(user["id"])
    request_id = payload.client_request_id

    # B1 幂等：同一个 client_request_id 重放，直接返回首次落库的那条，不再重复记账
    if request_id:
        replay = _replay_transaction(db, user_id, request_id)
        if replay is not None:
            return replay

    transaction_id = str(uuid.uuid4())
    timestamp = now_iso()
    occurred_at = payload.occurred_at or local_now_iso()

    # 只有转账强制要求账户；普通收支允许不绑定账户（account_id 为空）。
    account_id = payload.account_id or None

    # 多币种：amount 一律存折算后的人民币分；外币流水额外留存原币金额与汇率。
    currency = (payload.currency or "CNY").upper()
    if payload.type == "transfer":
        if currency != "CNY":
            raise AppError(
                "transaction.fx_not_allowed",
                status.HTTP_400_BAD_REQUEST,
                "转账暂不支持外币，请按人民币金额记账",
            )
        amount = payload.amount
        original_amount = None
        rate = 1.0
    elif currency == "CNY":
        amount = payload.amount
        original_amount = None
        rate = 1.0
    else:
        if payload.original_amount is None or payload.rate is None:
            raise AppError(
                "transaction.fx_detail_required",
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "外币记账需要同时填写原币金额和汇率",
            )
        original_amount = int(payload.original_amount)
        rate = float(payload.rate)
        # 以原币 × 汇率 为准，避免前端传来自相矛盾的折算金额
        amount = int(round(original_amount * rate))
        if amount <= 0:
            raise AppError(
                "transaction.amount_invalid",
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                "折算后金额必须大于 0",
            )

    try:
        with db.transaction() as conn:
            if payload.type == "transfer":
                if not account_id:
                    raise AppError(
                        "transaction.transfer_account_required",
                        status.HTTP_422_UNPROCESSABLE_ENTITY,
                        "转账必须指定转出账户",
                    )
                _validate_account(conn, user_id, account_id)
                if not payload.to_account_id:
                    raise AppError(
                        "transaction.transfer_target_required",
                        status.HTTP_400_BAD_REQUEST,
                        "转账必须指定转入账户",
                    )
                if payload.to_account_id == payload.account_id:
                    raise AppError(
                        "transaction.transfer_same_account",
                        status.HTTP_400_BAD_REQUEST,
                        "转出账户和转入账户不能相同",
                    )
                _validate_account(conn, user_id, payload.to_account_id)

                pair_id = str(uuid.uuid4())
                # 转出记录
                conn.execute(
                    """
                    INSERT INTO transactions (
                        id, user_id, ledger_id, account_id, to_account_id, category_id,
                        amount, type, occurred_at, note, client_request_id,
                        created_at, updated_at, deleted_at
                    ) VALUES (?, ?, ?, ?, ?, NULL, ?, 'transfer', ?, ?, ?, ?, ?, NULL)
                    """,
                    (
                        transaction_id,
                        actor_id,
                        ledger_id,
                        account_id,
                        payload.to_account_id,
                        payload.amount,
                        occurred_at,
                        payload.note,
                        request_id,
                        timestamp,
                        timestamp,
                    ),
                )
                # 转入配对记录：account_id / to_account_id 与转出记录互换
                conn.execute(
                    """
                    INSERT INTO transactions (
                        id, user_id, ledger_id, account_id, to_account_id, category_id,
                        amount, type, occurred_at, note, client_request_id,
                        created_at, updated_at, deleted_at
                    ) VALUES (?, ?, ?, ?, ?, NULL, ?, 'transfer_in', ?, ?, ?, ?, ?, NULL)
                    """,
                    (
                        pair_id,
                        actor_id,
                        ledger_id,
                        payload.to_account_id,
                        payload.account_id,
                        payload.amount,
                        occurred_at,
                        payload.note,
                        request_id,
                        timestamp,
                        timestamp,
                    ),
                )
                _change_balance(conn, account_id, -payload.amount, timestamp)
                _change_balance(conn, payload.to_account_id, payload.amount, timestamp)
            else:
                if payload.to_account_id:
                    raise AppError(
                        "transaction.transfer_target_not_allowed",
                        status.HTTP_400_BAD_REQUEST,
                        "只有转账可以指定转入账户",
                    )
                if account_id:
                    _validate_account(conn, user_id, account_id)
                if payload.category_id:
                    _validate_category(conn, user_id, payload.category_id, payload.type)

                conn.execute(
                    """
                    INSERT INTO transactions (
                        id, user_id, ledger_id, account_id, to_account_id, category_id,
                        amount, type, occurred_at, note, client_request_id, source,
                        currency, original_amount, rate,
                        created_at, updated_at, deleted_at
                    ) VALUES (?, ?, ?, ?, NULL, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)
                    """,
                    (
                        transaction_id,
                        actor_id,
                        ledger_id,
                        account_id,
                        payload.category_id,
                        amount,
                        payload.type,
                        occurred_at,
                        payload.note,
                        request_id,
                        payload.source,
                        currency,
                        original_amount,
                        rate,
                        timestamp,
                        timestamp,
                    ),
                )
                if account_id:
                    delta = -amount if payload.type == "expense" else amount
                    _change_balance(conn, account_id, delta, timestamp)
                if payload.tags:
                    _replace_tags(conn, user_id, transaction_id, payload.tags)
                # 收支备注顺手记进「常用备注」，下次记账一点就填
                if payload.note:
                    remember_note(conn, actor_id, user_id, payload.note, timestamp)
    except sqlite3.IntegrityError:
        # 并发重放撞上唯一索引：把已经成功落库的那条返回给客户端
        if request_id:
            replay = _replay_transaction(db, user_id, request_id)
            if replay is not None:
                return replay
        raise

    created = _fetch_joined(db, user_id, transaction_id)
    assert created is not None
    return created


@router.put("/{transaction_id}", summary="编辑流水（先回滚旧 delta 再应用新 delta）")
def update_transaction(
    transaction_id: str,
    payload: TransactionPatch,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    fields = payload.model_dump(exclude_unset=True)
    expected_updated_at = fields.pop("expected_updated_at", None)
    timestamp = now_iso()

    with db.transaction() as conn:
        row = _get_active_transaction(conn, user_id, transaction_id)
        if expected_updated_at is not None and str(row["updated_at"]) != str(expected_updated_at):
            raise AppError(
                "transaction.version_conflict",
                status.HTTP_409_CONFLICT,
                "流水已被其他人修改，请刷新后重试",
                {"current_updated_at": str(row["updated_at"])},
            )

        if row["type"] in ("transfer", "transfer_in"):
            pair = _find_transfer_pair(conn, user_id, row)
            if pair is None:
                raise AppError(
                    "transaction.transfer_pair_missing_update",
                    status.HTTP_409_CONFLICT,
                    "转账配对记录缺失，无法修改",
                )
            if any(key in fields for key in ("type", "account_id", "currency")):
                raise AppError(
                    "transaction.transfer_edit_unsupported",
                    status.HTTP_400_BAD_REQUEST,
                    "转账不支持改账户或币种，请删除后重新转账",
                )
            # 统一以 type=transfer 的记录为主记录
            primary = row if row["type"] == "transfer" else pair
            mirror = pair if row["type"] == "transfer" else row

            new_amount = (
                int(fields["amount"])
                if "amount" in fields and fields["amount"] is not None
                else int(primary["amount"])
            )
            new_occurred_at = (
                fields["occurred_at"]
                if "occurred_at" in fields and fields["occurred_at"] is not None
                else primary["occurred_at"]
            )
            new_note = (fields["note"] or "") if "note" in fields else primary["note"]

            old_amount = int(primary["amount"])
            # 旧 delta：转出 -old、转入 +old；新 delta：转出 -new、转入 +new
            _change_balance(conn, primary["account_id"], old_amount - new_amount, timestamp)
            _change_balance(conn, primary["to_account_id"], new_amount - old_amount, timestamp)

            conn.execute(
                """
                UPDATE transactions
                SET amount = ?, occurred_at = ?, note = ?, updated_at = ?
                WHERE id IN (?, ?) AND ledger_id = ? AND deleted_at IS NULL
                """,
                (
                    new_amount,
                    new_occurred_at,
                    new_note,
                    timestamp,
                    primary["id"],
                    mirror["id"],
                    user_id,
                ),
            )
            result_id = str(primary["id"])
        else:
            new_type = fields.get("type") or row["type"]
            if new_type not in ("expense", "income"):
                raise AppError(
                    "transaction.type_change_unsupported",
                    status.HTTP_400_BAD_REQUEST,
                    "只能在支出和收入之间切换类型",
                )

            # 账户：显式传 account_id 才改绑，空串/None 表示解绑（不联动余额）。
            if "account_id" in fields:
                new_account_id = fields["account_id"]
                if new_account_id:
                    _validate_account(conn, user_id, new_account_id)
            else:
                new_account_id = row["account_id"]

            old_amount = int(row["amount"])
            old_currency = str(row["currency"] or "CNY").upper()
            new_currency = str(fields.get("currency") or old_currency).upper()
            old_original = row["original_amount"]
            old_rate = float(row["rate"]) if row["rate"] is not None else 1.0
            new_original = (
                fields["original_amount"] if "original_amount" in fields else old_original
            )
            new_rate = fields["rate"] if "rate" in fields else old_rate

            if new_currency == "CNY":
                # 人民币流水以 amount 为准，清掉历史外币字段。
                new_original = None
                new_rate = 1.0
                new_amount = (
                    int(fields["amount"])
                    if "amount" in fields and fields["amount"] is not None
                    else old_amount
                )
            else:
                # 外币流水以「原币 × 汇率」为准，和创建时保持一致。
                if new_original is None or new_rate is None:
                    raise AppError(
                        "transaction.fx_detail_required",
                        status.HTTP_422_UNPROCESSABLE_ENTITY,
                        "外币记账需要同时填写原币金额和汇率",
                    )
                new_original = int(new_original)
                new_rate = float(new_rate)
                new_amount = int(round(new_original * new_rate))
                if new_amount <= 0:
                    raise AppError(
                        "transaction.amount_invalid",
                        status.HTTP_422_UNPROCESSABLE_ENTITY,
                        "折算后金额必须大于 0",
                    )

            # 已有分账时必须保持「分账合计 = 流水金额」，否则钱对不上。
            split_row = conn.execute(
                """
                SELECT COALESCE(SUM(amount), 0) AS total, COUNT(*) AS cnt
                FROM transaction_splits
                WHERE ledger_id = ? AND transaction_id = ? AND deleted_at IS NULL
                """,
                (user_id, transaction_id),
            ).fetchone()
            if split_row is not None and int(split_row["cnt"]) > 0:
                split_total = int(split_row["total"])
                if split_total != new_amount:
                    raise AppError(
                        "split.amount_mismatch",
                        status.HTTP_409_CONFLICT,
                        "分账合计与流水金额不一致",
                        {"expected": new_amount, "actual": split_total},
                    )

            if "category_id" in fields:
                new_category_id = fields["category_id"]
                if new_category_id:
                    _validate_category(conn, user_id, new_category_id, new_type)
            elif new_type != row["type"]:
                # 类型变了却沿用旧分类，分类类型必然对不上，直接清空让用户重选。
                new_category_id = None
            else:
                new_category_id = row["category_id"]

            new_occurred_at = (
                fields["occurred_at"]
                if "occurred_at" in fields and fields["occurred_at"] is not None
                else row["occurred_at"]
            )
            new_note = (fields["note"] or "") if "note" in fields else row["note"]

            # 余额按「符号化金额」结算：支出为负、收入为正，换账户时先冲回旧账户。
            old_signed = -old_amount if row["type"] == "expense" else old_amount
            new_signed = -new_amount if new_type == "expense" else new_amount
            if row["account_id"] == new_account_id:
                if new_account_id:
                    _change_balance(conn, new_account_id, new_signed - old_signed, timestamp)
            else:
                if row["account_id"]:
                    _change_balance(conn, row["account_id"], -old_signed, timestamp)
                if new_account_id:
                    _change_balance(conn, new_account_id, new_signed, timestamp)

            conn.execute(
                """
                UPDATE transactions
                SET amount = ?, type = ?, account_id = ?, currency = ?,
                    original_amount = ?, rate = ?, category_id = ?, occurred_at = ?,
                    note = ?, updated_at = ?
                WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL
                """,
                (
                    new_amount,
                    new_type,
                    new_account_id,
                    new_currency,
                    new_original,
                    new_rate,
                    new_category_id,
                    new_occurred_at,
                    new_note,
                    timestamp,
                    transaction_id,
                    user_id,
                ),
            )
            if "tags" in fields and fields["tags"] is not None:
                _replace_tags(conn, user_id, transaction_id, fields["tags"])
            if "note" in fields and new_note:
                remember_note(conn, str(user["id"]), user_id, str(new_note), timestamp)
            result_id = transaction_id

    updated = _fetch_joined(db, user_id, result_id)
    assert updated is not None
    return updated


@router.delete("/{transaction_id}", summary="删除流水（墓碑 + 反向冲销）")
def delete_transaction(
    transaction_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    timestamp = now_iso()

    with db.transaction() as conn:
        row = _soft_delete_row(conn, user_id, transaction_id, timestamp)

        record(
            conn,
            ledger_id=user_id,
            user_id=str(user["id"]),
            action="transaction.delete",
            target=transaction_id,
            detail={
                "type": str(row["type"]),
                "amount": int(row["amount"]),
                "note": str(row["note"] or ""),
            },
            timestamp=timestamp,
        )

    return {"ok": True, "id": transaction_id}


def _soft_delete_row(
    conn: sqlite3.Connection, user_id: str, transaction_id: str, timestamp: str
) -> sqlite3.Row:
    """把单条流水（含转账配对、分账）打成墓碑并冲销余额；返回被删的那一行。"""

    row = _get_active_transaction(conn, user_id, transaction_id)

    if row["type"] in ("transfer", "transfer_in"):
        pair = _find_transfer_pair(conn, user_id, row)
        if pair is None:
            raise AppError(
                "transaction.transfer_pair_missing_delete",
                status.HTTP_409_CONFLICT,
                "转账配对记录缺失，无法删除",
            )
        primary = row if row["type"] == "transfer" else pair

        # 反向冲销：转出账户加回，转入账户扣回
        _change_balance(conn, primary["account_id"], int(primary["amount"]), timestamp)
        _change_balance(conn, primary["to_account_id"], -int(primary["amount"]), timestamp)
        conn.execute(
            """
            UPDATE transactions
            SET deleted_at = ?, updated_at = ?
            WHERE id IN (?, ?) AND ledger_id = ? AND deleted_at IS NULL
            """,
            (
                timestamp,
                timestamp,
                row["id"],
                pair["id"],
                user_id,
            ),
        )
        conn.execute(
            """
            UPDATE transaction_splits SET deleted_at = ?, updated_at = ?
            WHERE ledger_id = ? AND transaction_id IN (?, ?) AND deleted_at IS NULL
            """,
            (timestamp, timestamp, user_id, row["id"], pair["id"]),
        )
    else:
        # 反向 delta：支出把钱加回，收入把钱扣回；未绑定账户的流水不动余额。
        if row["account_id"]:
            reverse = int(row["amount"]) if row["type"] == "expense" else -int(row["amount"])
            _change_balance(conn, row["account_id"], reverse, timestamp)
        conn.execute(
            """
            UPDATE transactions
            SET deleted_at = ?, updated_at = ?
            WHERE id = ? AND ledger_id = ? AND deleted_at IS NULL
            """,
            (timestamp, timestamp, transaction_id, user_id),
        )
        conn.execute(
            """
            UPDATE transaction_splits SET deleted_at = ?, updated_at = ?
            WHERE ledger_id = ? AND transaction_id = ? AND deleted_at IS NULL
            """,
            (timestamp, timestamp, user_id, transaction_id),
        )

    return row


@router.post("/batch-delete", summary="批量删除流水（逐条冲销余额，跳过不存在/已删）")
def batch_delete_transactions(
    payload: TransactionBatchIds,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    timestamp = now_iso()
    deleted = 0
    skipped: list[str] = []

    with db.transaction() as conn:
        for transaction_id in dict.fromkeys(payload.ids):
            try:
                _soft_delete_row(conn, user_id, transaction_id, timestamp)
            except AppError:
                # 已被别人删掉或不存在的 id 不打断整批，前端只看 skipped。
                skipped.append(transaction_id)
                continue
            deleted += 1
        if deleted:
            record(
                conn,
                ledger_id=user_id,
                user_id=str(user["id"]),
                action="transaction.batch_delete",
                detail={"count": deleted, "skipped": len(skipped)},
                timestamp=timestamp,
            )

    return {"deleted": deleted, "skipped": skipped}


@router.post("/batch-category", summary="批量改分类（转账与类型不匹配的跳过）")
def batch_update_category(
    payload: TransactionBatchCategory,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    timestamp = now_iso()

    if not payload.category_id:
        raise AppError(
            "transaction.category_required",
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "请选择要应用的分类",
        )

    updated = 0
    skipped: list[str] = []
    with db.transaction() as conn:
        for transaction_id in dict.fromkeys(payload.ids):
            try:
                row = _get_active_transaction(conn, user_id, transaction_id)
            except AppError:
                skipped.append(transaction_id)
                continue
            if row["type"] in ("transfer", "transfer_in"):
                skipped.append(transaction_id)
                continue
            try:
                _validate_category(conn, user_id, payload.category_id, str(row["type"]))
            except AppError:
                skipped.append(transaction_id)
                continue
            conn.execute(
                "UPDATE transactions SET category_id = ?, updated_at = ? WHERE id = ?",
                (payload.category_id, timestamp, transaction_id),
            )
            updated += 1
        if updated:
            record(
                conn,
                ledger_id=user_id,
                user_id=str(user["id"]),
                action="transaction.batch_category",
                target=payload.category_id,
                detail={"count": updated, "skipped": len(skipped)},
                timestamp=timestamp,
            )

    return {"updated": updated, "skipped": skipped}


@router.get("/deleted", summary="回收站：已软删除的流水")
def list_deleted_transactions(
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    rows = db.fetchall(
        f"""
        SELECT {_TX_COLUMNS}, t.deleted_at
        {_TX_FROM}
        WHERE t.ledger_id = ?
          AND t.deleted_at IS NOT NULL
          AND t.type <> 'transfer_in'
        ORDER BY t.deleted_at DESC
        LIMIT 100
        """,
        (user_id,),
    )
    items: list[dict[str, Any]] = []
    for row in rows:
        item = transaction_public(row)
        item["deleted_at"] = row["deleted_at"]
        items.append(item)
    return {"items": items}


@router.post("/{transaction_id}/restore", summary="恢复已删除的流水（回补余额）")
def restore_transaction(
    transaction_id: str,
    user: dict[str, Any] = Depends(get_current_user),
    ledger_id: str = Depends(get_ledger_id),
    db: Database = Depends(get_db),
) -> dict[str, Any]:
    user_id = ledger_id
    timestamp = now_iso()

    with db.transaction() as conn:
        restore_id = restore_transaction_rows(conn, user_id, transaction_id, timestamp)

    restored = _fetch_joined(db, user_id, restore_id)
    assert restored is not None
    return restored
