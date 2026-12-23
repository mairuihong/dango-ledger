"""多币种汇率工具：rate = 1 单位外币折合多少人民币（CNY 固定 1）。

汇率是用户可改的参考值，不接外部行情接口；账本只需要一个稳定的折算口径，
历史流水记下当时的 rate，后续改汇率不会让旧账金额变动。
"""

from __future__ import annotations

from typing import Any

from ..db import Database, now_iso

BASE_CURRENCY = "CNY"

# 首次使用时写入的参考汇率（近似值，用户可在「我的 → 汇率」里改）。
DEFAULT_RATES: tuple[tuple[str, float], ...] = (
    ("CNY", 1.0),
    ("USD", 7.10),
    ("EUR", 7.75),
    ("JPY", 0.0485),
    ("HKD", 0.91),
    ("GBP", 9.05),
    ("KRW", 0.0052),
    ("AUD", 4.70),
    ("CAD", 5.20),
    ("SGD", 5.35),
)


def ensure_fx_rates(db: Database) -> None:
    """空表时灌入默认汇率；已有行不覆盖（用户改过的值优先）。"""

    existing = db.scalar("SELECT COUNT(*) FROM fx_rates")
    if existing:
        return
    timestamp = now_iso()
    with db.transaction() as conn:
        for code, rate in DEFAULT_RATES:
            conn.execute(
                "INSERT OR IGNORE INTO fx_rates (code, rate, updated_at) VALUES (?, ?, ?)",
                (code, rate, timestamp),
            )


def fx_rates(db: Database) -> dict[str, float]:
    """当前汇率表；未知币种按 1:1 兜底，避免统计直接崩。"""

    ensure_fx_rates(db)
    rows = db.fetchall("SELECT code, rate FROM fx_rates")
    rates = {str(row["code"]): float(row["rate"]) for row in rows}
    rates.setdefault(BASE_CURRENCY, 1.0)
    return rates


def to_base_cents(amount: int, currency: str, rates: dict[str, float] | None = None) -> int:
    """把某币种的最小单位金额折算成人民币分（四舍五入到分）。"""

    if not currency or currency == BASE_CURRENCY:
        return int(amount)
    rate = (rates or {}).get(currency, 1.0)
    return int(round(int(amount) * rate))


def rate_of(rates: dict[str, float], currency: str) -> float:
    if not currency or currency == BASE_CURRENCY:
        return 1.0
    return float(rates.get(currency, 1.0))


def fx_payload(db: Database) -> dict[str, Any]:
    ensure_fx_rates(db)
    rows = db.fetchall("SELECT code, rate, updated_at FROM fx_rates ORDER BY code ASC")
    items = [
        {"code": row["code"], "rate": float(row["rate"]), "updated_at": row["updated_at"]}
        for row in rows
    ]
    return {"base": BASE_CURRENCY, "items": items}
