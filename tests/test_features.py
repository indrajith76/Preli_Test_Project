"""Tests for all built-in facts and every historical feature in Rule Language §2."""

from __future__ import annotations

from nightwatch.features.builtins import compute_builtin_facts
from nightwatch.features.historical_features import compute_feature
from nightwatch.rule_engine.keyword_registry import FEATURE_KEYWORDS
from nightwatch.validation import parse_dhaka_timestamp


def _ev(etype: str, seq: int, ts: str, **extra: object) -> tuple[int, int, dict]:
    dt = parse_dhaka_timestamp(ts, "ts")
    d = {
        "session_id": "S-F",
        "seq": seq,
        "type": etype,
        "ts": ts,
        "received_at": ts,
        **extra,
    }
    return (seq, int(dt.timestamp()), d)


def _cust(cid: str = "C-1", home_geo: str = "Dhaka", avg_out: int = 10000) -> dict:
    return {
        "id": cid,
        "segment": "SALARIED",
        "age_band": "26-35",
        "account_age_days": 100,
        "last_active_days": 2,
        "avg_monthly_out": avg_out,
        "home_geo": home_geo,
    }


def test_builtin_facts() -> None:
    history = [
        _ev("BENEFICIARY_ADD", 2, "2026-12-10T22:00:00+06:00", customer=_cust(), beneficiary={"account_id": "X-1", "bank": "B", "name": "N"}),
    ]
    curr_ts = "2026-12-10T22:15:30+06:00"
    dt = parse_dhaka_timestamp(curr_ts, "ts")
    curr = {
        "type": "TRANSFER",
        "seq": 3,
        "ts": curr_ts,
        "customer": _cust(home_geo="Dhaka", avg_out=0),
        "account_id": "A-1",
        "amount": 250,
        "geo": "Dhaka",
        "counterparty": {"account_id": "X-1", "bank": "B", "name": "N", "first_seen": "2026-12-08"},
    }
    b = compute_builtin_facts(curr, dt, available_balance=5000, confirmed_fraud_payees={"X-1"}, history=history)
    assert b["account.balance"] == 5000
    assert b["txn.hour"] == 22
    assert b["txn.geo_is_home"] is True
    assert b["txn.amount_pct_of_monthly_avg"] == 25000  # 250 * 100 // max(1, 0)
    assert b["counterparty.is_new"] is False
    assert b["counterparty.first_seen_days"] == 2
    assert b["counterparty.confirmed_fraud"] is True
    assert b["counterparty.mins_since_beneficiary_add"] == 15  # 15m30s rounded down


def test_all_historical_features_boundaries_and_filtering() -> None:
    c1 = _cust("C-1")
    c2 = _cust("C-2")
    history = [
        _ev("SIM_SWAP", 2, "2026-12-10T21:50:00+06:00", customer=c1),
        _ev("DEVICE_CHANGE", 3, "2026-12-10T21:55:00+06:00", customer=c1, old_device_id="D-0", new_device_id="D-1"),
        _ev("PASSWORD_RESET", 4, "2026-12-10T22:00:00+06:00", customer=c1, device_id="D-1", method="CALL_CENTER"),
        _ev("LOGIN", 5, "2026-12-10T22:05:00+06:00", customer=c1, device_id="D-1", geo="Dhaka", success=False),
        _ev("LOGIN", 6, "2026-12-10T22:10:00+06:00", customer=c1, device_id="D-2", geo="Dhaka", success=True),
        _ev("MFS_CASHOUT", 7, "2026-12-10T22:12:00+06:00", customer=c1, account_id="A-1", amount=12000, agent_id="AG-1", geo="Dhaka", memo="cash1"),
        _ev("CARD_TXN", 8, "2026-12-10T22:20:00+06:00", customer=c1, account_id="A-1", amount=50, card_id="CARD-1", merchant={"id": "M1", "category": "G", "country": "BD"}, entry_mode="POS"),
        _ev("BILL_PAY", 9, "2026-12-10T22:25:00+06:00", customer=c1, account_id="A-1", amount=500, biller_category="ELECTRICITY"),
        _ev("TRANSFER", 10, "2026-12-10T22:30:00+06:00", customer=c1, account_id="A-1", amount=15000, rail="NPSB", device_id="D-1", geo="Dhaka", counterparty={"account_id": "X-1", "bank": "B", "name": "N", "first_seen": None}, memo="hello"),
        _ev("TRANSFER", 11, "2026-12-10T22:32:00+06:00", customer=c2, account_id="A-2", amount=3000, rail="NPSB", device_id="D-1", geo="Dhaka", counterparty={"account_id": "X-1", "bank": "B", "name": "N", "first_seen": "2026-12-01"}, memo=None),
    ]

    curr_ts = "2026-12-10T22:35:00+06:00"
    curr_sec = int(parse_dhaka_timestamp(curr_ts, "ts").timestamp())

    # Test on a TRANSFER for A-1 -> X-1 on D-1
    curr_tr = {
        "type": "TRANSFER",
        "customer": c1,
        "account_id": "A-1",
        "amount": 2000,
        "device_id": "D-1",
        "counterparty": {"account_id": "X-1", "bank": "B", "name": "N", "first_seen": None},
    }

    assert compute_feature("f.mins_since_sim_swap", curr_tr, curr_sec, history) == 45
    assert compute_feature("f.mins_since_device_change", curr_tr, curr_sec, history) == 40
    assert compute_feature("f.mins_since_reset", curr_tr, curr_sec, history) == 35
    assert compute_feature("f.last_reset_method", curr_tr, curr_sec, history) == "CALL_CENTER"
    assert compute_feature("f.new_device", curr_tr, curr_sec, history) == "D-1"
    assert compute_feature("f.mins_since_fail", curr_tr, curr_sec, history) == 30
    assert compute_feature("f.mins_since_login", curr_tr, curr_sec, history) == 25
    assert compute_feature("f.mins_since_out", curr_tr, curr_sec, history) == 5
    assert compute_feature("f.last_memo", curr_tr, curr_sec, history) == "hello"
    assert compute_feature("f.last_out_memo", curr_tr, curr_sec, history) == "hello"
    assert compute_feature("f.devices_60m", curr_tr, curr_sec, history) == 2
    assert compute_feature("f.dev_people_60m", curr_tr, curr_sec, history) == 2  # C-1 and C-2 on D-1
    assert compute_feature("f.dev_big_60m", curr_tr, curr_sec, history) == 1  # seq 10 (15000) on D-1; seq 7 is MFS_CASHOUT with no device_id
    assert compute_feature("f.dev_fail_30m", curr_tr, curr_sec, history) == 1  # seq 5 at 22:05 is exact [t-30m, t] inclusive!
    assert compute_feature("f.failed_25m", curr_tr, curr_sec, history) == 0
    assert compute_feature("f.failed_logins_30m", curr_tr, curr_sec, history) == 1
    assert compute_feature("f.out_count_10m", curr_tr, curr_sec, history) == 2  # seq 9 (22:25, inclusive!) + seq 10
    assert compute_feature("f.out_cnt_60m", curr_tr, curr_sec, history) == 4  # seq 7,8,9,10
    assert compute_feature("f.out_sum_30m", curr_tr, curr_sec, history) == 27550  # 12000+50+500+15000
    assert compute_feature("f.out_sum_30m_inc", curr_tr, curr_sec, history) == 29550  # + 2000 current!
    assert compute_feature("f.out_new_sum_90m", curr_tr, curr_sec, history) == 15000  # seq 10 only
    assert compute_feature("f.tr_max_60m", curr_tr, curr_sec, history) == 15000
    assert compute_feature("f.payers_60m", curr_tr, curr_sec, history) == 2  # A-1, A-2
    assert compute_feature("f.senders_to_cp_60m", curr_tr, curr_sec, history) == 2  # A-1, A-2 (curr is A-1)
    assert compute_feature("f.cp_senders_30m", curr_tr, curr_sec, history) == 2
    assert compute_feature("f.senders_15m", curr_tr, curr_sec, history) == 2
    assert compute_feature("f.bills_20m", curr_tr, curr_sec, history) == 1
    assert compute_feature("f.cashouts_10m", curr_tr, curr_sec, history) == 0
    assert compute_feature("f.cash_count_60m", curr_tr, curr_sec, history) == 1
    assert compute_feature("f.cash_max_45m", curr_tr, curr_sec, history) == 12000
    assert compute_feature("f.cust_amt_60m", curr_tr, curr_sec, history) == 15000  # LOGIN has no amount, TRANSFER 15000

    # Test on MFS_CASHOUT (f.agents_90m includes current!)
    curr_mfs = {"type": "MFS_CASHOUT", "customer": c1, "account_id": "A-1", "amount": 1000, "agent_id": "AG-2"}
    assert compute_feature("f.agents_90m", curr_mfs, curr_sec, history) == 2  # AG-1 + AG-2

    # Test on CARD_TXN (f.card_max_120m includes current; f.small_card_10m excludes current)
    curr_card = {"type": "CARD_TXN", "customer": c1, "account_id": "A-1", "amount": 500, "card_id": "CARD-1"}
    assert compute_feature("f.card_cnt_5m", curr_card, curr_sec, history) == 0
    assert compute_feature("f.card_count_10m", curr_card, curr_sec, history) == 0
    assert compute_feature("f.card_txn_15m", curr_card, curr_sec, history) == 1  # seq 8 at 22:20 inclusive!
    assert compute_feature("f.card_30m", curr_card, curr_sec, history) == 1
    assert compute_feature("f.card_max_30m", curr_card, curr_sec, history) == 50
    assert compute_feature("f.card_max_120m", curr_card, curr_sec, history) == 500
    assert compute_feature("f.small_card_10m", curr_card, curr_sec + 0, history) == 0
    # At 22:30:00, seq 8 (22:20:00) is within 10m inclusive
    sec_2230 = int(parse_dhaka_timestamp("2026-12-10T22:30:00+06:00", "ts").timestamp())
    assert compute_feature("f.small_card_10m", curr_card, sec_2230, history) == 1

    # Verify all 47 keywords in FEATURE_KEYWORDS are implemented
    for fk in FEATURE_KEYWORDS:
        compute_feature(fk, curr_tr, curr_sec, history)
