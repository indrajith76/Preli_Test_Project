"""Built-in fact definitions from Night Watch Rule Language §1.5 & §2."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any

from nightwatch.validation import MONEY_OUT_TYPES


def compute_builtin_facts(
    event: dict[str, Any],
    ts_dt: datetime,
    available_balance: int | None,
    confirmed_fraud_payees: set[str],
    history: list[tuple[int, int, dict[str, Any]]],
) -> dict[str, Any]:
    """Compute all 8 built-in facts for the given event.

    `history` is a list of (seq, ts_epoch_sec, event_dict) in ascending seq order.
    """
    etype = event.get("type")
    is_money_out = etype in MONEY_OUT_TYPES

    facts: dict[str, Any] = {}

    # 1. account.balance
    facts["account.balance"] = available_balance if is_money_out else None

    # 2. txn.hour (Dhaka hour 0-23, money-out only)
    facts["txn.hour"] = ts_dt.hour if is_money_out else None

    # 3. txn.geo_is_home (money-out events carrying geo)
    if is_money_out and event.get("geo") is not None:
        cust = event.get("customer") or {}
        home_geo = cust.get("home_geo")
        if isinstance(event["geo"], str) and isinstance(home_geo, str):
            facts["txn.geo_is_home"] = event["geo"] == home_geo
        else:
            facts["txn.geo_is_home"] = None
    else:
        facts["txn.geo_is_home"] = None

    # 4. txn.amount_pct_of_monthly_avg
    if is_money_out:
        amount = event["amount"]
        avg_out = event["customer"]["avg_monthly_out"]
        facts["txn.amount_pct_of_monthly_avg"] = (amount * 100) // max(1, avg_out)
    else:
        facts["txn.amount_pct_of_monthly_avg"] = None

    # 5-8. Transfer-only counterparty facts
    if etype == "TRANSFER":
        cp = event["counterparty"]
        first_seen = cp.get("first_seen")
        cp_acc = cp.get("account_id")
        cust_id = event["customer"]["id"]

        facts["counterparty.is_new"] = first_seen is None

        if first_seen is not None:
            fs_date = date.fromisoformat(first_seen)
            facts["counterparty.first_seen_days"] = (ts_dt.date() - fs_date).days
        else:
            facts["counterparty.first_seen_days"] = None

        facts["counterparty.confirmed_fraud"] = cp_acc in confirmed_fraud_payees

        # counterparty.mins_since_beneficiary_add
        t_sec = int(ts_dt.timestamp())
        latest_ben_ts: int | None = None
        for _, h_ts, h_ev in reversed(history):
            if h_ev.get("type") != "BENEFICIARY_ADD":
                continue
            h_cust = (h_ev.get("customer") or {}).get("id")
            h_ben = (h_ev.get("beneficiary") or {}).get("account_id")
            if h_cust == cust_id and h_ben == cp_acc:
                latest_ben_ts = h_ts
                break
        if latest_ben_ts is not None:
            facts["counterparty.mins_since_beneficiary_add"] = (t_sec - latest_ben_ts) // 60
        else:
            facts["counterparty.mins_since_beneficiary_add"] = None
    else:
        facts["counterparty.is_new"] = None
        facts["counterparty.first_seen_days"] = None
        facts["counterparty.confirmed_fraud"] = None
        facts["counterparty.mins_since_beneficiary_add"] = None

    return facts
