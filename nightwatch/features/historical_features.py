"""Historical feature computation implementing every entry in Rule Language §2."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from nightwatch.rule_engine.keyword_registry import (
    FAILED_LOGINS_WINDOWS,
    OUT_COUNT_WINDOWS,
    OUT_SUM_WINDOWS,
)
from nightwatch.rule_engine.operators import is_strict_int

OUTGOING_TYPES = frozenset({"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"})


def _get_key(event: dict[str, Any], key_name: str) -> Any:
    if key_name == "account_id":
        return event.get("account_id")
    if key_name == "customer.id":
        cust = event.get("customer")
        return cust.get("id") if isinstance(cust, dict) else None
    if key_name == "card_id":
        return event.get("card_id")
    if key_name == "device_id":
        return event.get("device_id")
    if key_name == "counterparty.account_id":
        cp = event.get("counterparty")
        return cp.get("account_id") if isinstance(cp, dict) else None
    return None


def _typed_key(value: Any) -> tuple[type, Any] | None:
    if value is None:
        return None
    return (type(value), value)


@dataclass(frozen=True)
class FeatureSpec:
    event_types: frozenset[str]
    key_name: str
    agg: str  # count | sum_amount | max_amount | distinct | mins_since | latest
    window_minutes: int | None = None
    include_current: bool = False
    empty_value: Any = 0
    filter_fn: Callable[[dict[str, Any]], bool] | None = None
    target_fn: Callable[[dict[str, Any]], Any] | None = None


def _build_feature_specs() -> dict[str, FeatureSpec]:
    specs: dict[str, FeatureSpec] = {
        "f.agents_90m": FeatureSpec(
            event_types=frozenset({"MFS_CASHOUT"}),
            key_name="account_id",
            agg="distinct",
            window_minutes=90,
            include_current=True,
            empty_value=0,
            target_fn=lambda e: e.get("agent_id"),
        ),
        "f.bills_20m": FeatureSpec(
            event_types=frozenset({"BILL_PAY"}),
            key_name="account_id",
            agg="count",
            window_minutes=20,
            empty_value=0,
        ),
        "f.card_30m": FeatureSpec(
            event_types=frozenset({"CARD_TXN"}),
            key_name="card_id",
            agg="count",
            window_minutes=30,
            empty_value=0,
        ),
        "f.card_cnt_5m": FeatureSpec(
            event_types=frozenset({"CARD_TXN"}),
            key_name="card_id",
            agg="count",
            window_minutes=5,
            empty_value=0,
        ),
        "f.card_count_10m": FeatureSpec(
            event_types=frozenset({"CARD_TXN"}),
            key_name="card_id",
            agg="count",
            window_minutes=10,
            empty_value=0,
        ),
        "f.card_max_120m": FeatureSpec(
            event_types=frozenset({"CARD_TXN"}),
            key_name="card_id",
            agg="max_amount",
            window_minutes=120,
            include_current=True,
            empty_value=None,
        ),
        "f.card_max_30m": FeatureSpec(
            event_types=frozenset({"CARD_TXN"}),
            key_name="card_id",
            agg="max_amount",
            window_minutes=30,
            empty_value=None,
        ),
        "f.card_txn_15m": FeatureSpec(
            event_types=frozenset({"CARD_TXN"}),
            key_name="card_id",
            agg="count",
            window_minutes=15,
            empty_value=0,
        ),
        "f.cash_count_60m": FeatureSpec(
            event_types=frozenset({"MFS_CASHOUT"}),
            key_name="customer.id",
            agg="count",
            window_minutes=60,
            empty_value=0,
        ),
        "f.cash_max_45m": FeatureSpec(
            event_types=frozenset({"MFS_CASHOUT"}),
            key_name="account_id",
            agg="max_amount",
            window_minutes=45,
            empty_value=None,
        ),
        "f.cashouts_10m": FeatureSpec(
            event_types=frozenset({"MFS_CASHOUT"}),
            key_name="account_id",
            agg="count",
            window_minutes=10,
            empty_value=0,
        ),
        "f.cp_senders_30m": FeatureSpec(
            event_types=frozenset({"TRANSFER"}),
            key_name="counterparty.account_id",
            agg="distinct",
            window_minutes=30,
            include_current=True,
            empty_value=0,
            target_fn=lambda e: e.get("account_id"),
        ),
        "f.cust_amt_60m": FeatureSpec(
            event_types=frozenset({"TRANSFER", "LOGIN"}),
            key_name="customer.id",
            agg="sum_amount",
            window_minutes=60,
            empty_value=0,
        ),
        "f.dev_big_60m": FeatureSpec(
            event_types=frozenset({"TRANSFER", "MFS_CASHOUT"}),
            key_name="device_id",
            agg="count",
            window_minutes=60,
            empty_value=0,
            filter_fn=lambda e: is_strict_int(e.get("amount")) and e["amount"] >= 10000,
        ),
        "f.dev_fail_30m": FeatureSpec(
            event_types=frozenset({"LOGIN"}),
            key_name="device_id",
            agg="count",
            window_minutes=30,
            empty_value=0,
            filter_fn=lambda e: e.get("success") is False,
        ),
        "f.dev_people_60m": FeatureSpec(
            event_types=frozenset({"LOGIN", "TRANSFER"}),
            key_name="device_id",
            agg="distinct",
            window_minutes=60,
            empty_value=0,
            target_fn=lambda e: (e.get("customer") or {}).get("id"),
        ),
        "f.devices_60m": FeatureSpec(
            event_types=frozenset({"LOGIN"}),
            key_name="customer.id",
            agg="distinct",
            window_minutes=60,
            empty_value=0,
            target_fn=lambda e: e.get("device_id"),
        ),
        "f.failed_25m": FeatureSpec(
            event_types=frozenset({"LOGIN"}),
            key_name="customer.id",
            agg="count",
            window_minutes=25,
            empty_value=0,
            filter_fn=lambda e: e.get("success") is False,
        ),
        "f.last_memo": FeatureSpec(
            event_types=frozenset({"TRANSFER"}),
            key_name="account_id",
            agg="latest",
            empty_value=None,
            target_fn=lambda e: e.get("memo"),
        ),
        "f.last_out_memo": FeatureSpec(
            event_types=frozenset({"TRANSFER", "MFS_CASHOUT"}),
            key_name="account_id",
            agg="latest",
            empty_value=None,
            target_fn=lambda e: e.get("memo"),
        ),
        "f.last_reset_method": FeatureSpec(
            event_types=frozenset({"PASSWORD_RESET"}),
            key_name="customer.id",
            agg="latest",
            empty_value=None,
            target_fn=lambda e: e.get("method"),
        ),
        "f.mins_since_device_change": FeatureSpec(
            event_types=frozenset({"DEVICE_CHANGE"}),
            key_name="customer.id",
            agg="mins_since",
            empty_value=None,
        ),
        "f.mins_since_fail": FeatureSpec(
            event_types=frozenset({"LOGIN"}),
            key_name="customer.id",
            agg="mins_since",
            empty_value=None,
            filter_fn=lambda e: e.get("success") is False,
        ),
        "f.mins_since_login": FeatureSpec(
            event_types=frozenset({"LOGIN"}),
            key_name="customer.id",
            agg="mins_since",
            empty_value=None,
            filter_fn=lambda e: e.get("success") is True,
        ),
        "f.mins_since_out": FeatureSpec(
            event_types=OUTGOING_TYPES,
            key_name="account_id",
            agg="mins_since",
            empty_value=None,
        ),
        "f.mins_since_reset": FeatureSpec(
            event_types=frozenset({"PASSWORD_RESET"}),
            key_name="customer.id",
            agg="mins_since",
            empty_value=None,
        ),
        "f.mins_since_sim_swap": FeatureSpec(
            event_types=frozenset({"SIM_SWAP"}),
            key_name="customer.id",
            agg="mins_since",
            empty_value=None,
        ),
        "f.new_device": FeatureSpec(
            event_types=frozenset({"DEVICE_CHANGE"}),
            key_name="customer.id",
            agg="latest",
            empty_value=None,
            target_fn=lambda e: e.get("new_device_id"),
        ),
        "f.out_cnt_60m": FeatureSpec(
            event_types=OUTGOING_TYPES,
            key_name="account_id",
            agg="count",
            window_minutes=60,
            empty_value=0,
        ),
        "f.out_new_sum_90m": FeatureSpec(
            event_types=frozenset({"TRANSFER"}),
            key_name="account_id",
            agg="sum_amount",
            window_minutes=90,
            empty_value=0,
            filter_fn=lambda e: (e.get("counterparty") or {}).get("first_seen") is None,
        ),
        "f.out_sum_30m_inc": FeatureSpec(
            event_types=OUTGOING_TYPES,
            key_name="account_id",
            agg="sum_amount",
            window_minutes=30,
            include_current=True,
            empty_value=0,
        ),
        "f.payers_60m": FeatureSpec(
            event_types=frozenset({"TRANSFER"}),
            key_name="counterparty.account_id",
            agg="distinct",
            window_minutes=60,
            empty_value=0,
            target_fn=lambda e: e.get("account_id"),
        ),
        "f.senders_15m": FeatureSpec(
            event_types=frozenset({"TRANSFER"}),
            key_name="counterparty.account_id",
            agg="distinct",
            window_minutes=15,
            include_current=True,
            empty_value=0,
            target_fn=lambda e: e.get("account_id"),
        ),
        "f.senders_to_cp_60m": FeatureSpec(
            event_types=frozenset({"TRANSFER"}),
            key_name="counterparty.account_id",
            agg="distinct",
            window_minutes=60,
            include_current=True,
            empty_value=0,
            target_fn=lambda e: e.get("account_id"),
        ),
        "f.small_card_10m": FeatureSpec(
            event_types=frozenset({"CARD_TXN"}),
            key_name="card_id",
            agg="count",
            window_minutes=10,
            empty_value=0,
            filter_fn=lambda e: is_strict_int(e.get("amount")) and e["amount"] <= 100,
        ),
        "f.tr_max_60m": FeatureSpec(
            event_types=frozenset({"TRANSFER"}),
            key_name="account_id",
            agg="max_amount",
            window_minutes=60,
            empty_value=None,
        ),
    }

    for n in FAILED_LOGINS_WINDOWS:
        specs[f"f.failed_logins_{n}m"] = FeatureSpec(
            event_types=frozenset({"LOGIN"}),
            key_name="customer.id",
            agg="count",
            window_minutes=n,
            empty_value=0,
            filter_fn=lambda e: e.get("success") is False,
        )

    for n in OUT_COUNT_WINDOWS:
        specs[f"f.out_count_{n}m"] = FeatureSpec(
            event_types=OUTGOING_TYPES,
            key_name="account_id",
            agg="count",
            window_minutes=n,
            empty_value=0,
        )

    for n in OUT_SUM_WINDOWS:
        specs[f"f.out_sum_{n}m"] = FeatureSpec(
            event_types=OUTGOING_TYPES,
            key_name="account_id",
            agg="sum_amount",
            window_minutes=n,
            empty_value=0,
        )

    return specs


FEATURE_SPECS = _build_feature_specs()


def compute_feature(
    feature_name: str,
    current_event: dict[str, Any],
    current_ts_sec: int,
    history: list[tuple[int, int, dict[str, Any]]],
) -> Any:
    """Compute a single historical feature from Rule Language §2."""
    spec = FEATURE_SPECS.get(feature_name)
    if spec is None:
        return None

    curr_key_raw = _get_key(current_event, spec.key_name)
    curr_key = _typed_key(curr_key_raw)
    if curr_key is None:
        return None

    win_start = (
        current_ts_sec - spec.window_minutes * 60
        if spec.window_minutes is not None
        else None
    )

    if spec.agg in ("mins_since", "latest"):
        for _, h_ts, h_ev in reversed(history):
            if h_ev.get("type") not in spec.event_types:
                continue
            if _typed_key(_get_key(h_ev, spec.key_name)) != curr_key:
                continue
            if spec.filter_fn is not None and not spec.filter_fn(h_ev):
                continue
            if spec.agg == "mins_since":
                return (current_ts_sec - h_ts) // 60
            # latest attribute of the latest matching event
            return spec.target_fn(h_ev) if spec.target_fn else None
        return spec.empty_value

    # Windowed aggregations
    candidates: list[dict[str, Any]] = []
    for _, h_ts, h_ev in history:
        if h_ev.get("type") not in spec.event_types:
            continue
        if win_start is not None and not (win_start <= h_ts <= current_ts_sec):
            continue
        if _typed_key(_get_key(h_ev, spec.key_name)) != curr_key:
            continue
        if spec.filter_fn is not None and not spec.filter_fn(h_ev):
            continue
        candidates.append(h_ev)

    if spec.include_current:
        if current_event.get("type") in spec.event_types:
            if spec.filter_fn is None or spec.filter_fn(current_event):
                candidates.append(current_event)

    if spec.agg == "count":
        return len(candidates)

    if spec.agg == "sum_amount":
        total = 0
        for ev in candidates:
            amt = ev.get("amount")
            if is_strict_int(amt):
                total += amt
        return total

    if spec.agg == "max_amount":
        amounts = [ev["amount"] for ev in candidates if is_strict_int(ev.get("amount"))]
        return max(amounts) if amounts else None

    if spec.agg == "distinct":
        seen: set[tuple[type, Any]] = set()
        for ev in candidates:
            val = spec.target_fn(ev) if spec.target_fn else None
            tk = _typed_key(val)
            if tk is not None:
                seen.add(tk)
        return len(seen)

    return spec.empty_value
