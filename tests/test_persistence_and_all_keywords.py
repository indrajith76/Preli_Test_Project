"""Tests for SQLite WAL recovery and compilation of all keyword categories."""

from __future__ import annotations

from pathlib import Path

from nightwatch.api import create_app
from nightwatch.rule_engine.compiler import compile_rule


def test_sqlite_wal_persistence_and_recovery(tmp_path: Path) -> None:
    db_file = str(tmp_path / "nightwatch_test.db")

    app1 = create_app(db_path=db_file)
    c1 = app1.test_client()

    # seq 1: SESSION_START
    assert (
        c1.post(
            "/decide",
            json={
                "session_id": "S-PERSIST",
                "seq": 1,
                "type": "SESSION_START",
                "ts": "2026-12-10T22:00:00+06:00",
                "received_at": "2026-12-10T22:00:00+06:00",
                "config": {
                    "night_start": "2026-12-10T22:00:00+06:00",
                    "night_end": "2026-12-11T04:00:00+06:00",
                    "hold_capacity_per_hour": 5,
                    "gap_timeout_ms": 150,
                    "accounts": [{"account_id": "A-1", "customer_id": "C-1", "balance": 20000}],
                    "rules": {
                        "version": "R-1",
                        "default": {"decision": "APPROVE", "reason": "NONE"},
                        "rules": [],
                    },
                },
            },
        ).status_code
        == 200
    )

    # seq 2: RULES_UPDATE
    assert (
        c1.post(
            "/decide",
            json={
                "session_id": "S-PERSIST",
                "seq": 2,
                "type": "RULES_UPDATE",
                "ts": "2026-12-10T22:01:00+06:00",
                "received_at": "2026-12-10T22:01:00+06:00",
                "rules": {
                    "version": "R-2",
                    "default": {"decision": "APPROVE", "reason": "NONE"},
                    "rules": [
                        {
                            "id": "R-HOLD",
                            "priority": 10,
                            "enabled": True,
                            "text": "If the amount is 5000 Taka or more, hold it for the analysts as account takeover, and don't check any further rules.",
                        }
                    ],
                },
            },
        ).status_code
        == 200
    )

    # seq 3: TRANSFER 5000 -> HOLD (balance 20000 -> 15000)
    tr3 = {
        "session_id": "S-PERSIST",
        "seq": 3,
        "type": "TRANSFER",
        "ts": "2026-12-10T22:05:00+06:00",
        "received_at": "2026-12-10T22:05:00+06:00",
        "customer": {
            "id": "C-1",
            "segment": "SALARIED",
            "age_band": "26-35",
            "account_age_days": 100,
            "last_active_days": 1,
            "avg_monthly_out": 10000,
            "home_geo": "Dhaka",
        },
        "account_id": "A-1",
        "amount": 5000,
        "rail": "NPSB",
        "device_id": "D-1",
        "geo": "Dhaka",
        "counterparty": {"account_id": "X-1", "bank": "B", "name": "N", "first_seen": None},
    }
    r3 = c1.post("/decide", json=tr3)
    assert r3.status_code == 200
    assert r3.get_json()["decision"] == "HOLD"
    assert r3.get_json()["balance_after"] == 15000

    app1.extensions["session_manager"].store.close()

    # Restart app from same SQLite DB
    app2 = create_app(db_path=db_file)
    c2 = app2.test_client()

    # Duplicate seq 3 returns exact cached response
    r3_dup = c2.post("/decide", json=tr3)
    assert r3_dup.status_code == 200
    assert r3_dup.get_json() == r3.get_json()

    # seq 4: ANALYST_VERDICT FRAUD on seq 3 -> releases 5000 (15000 -> 20000)
    r4 = c2.post(
        "/decide",
        json={
            "session_id": "S-PERSIST",
            "seq": 4,
            "type": "ANALYST_VERDICT",
            "ts": "2026-12-10T22:10:00+06:00",
            "received_at": "2026-12-10T22:10:00+06:00",
            "ref_seq": 3,
            "verdict": "FRAUD",
        },
    )
    assert r4.status_code == 200

    # seq 5: BILL_PAY 1000 -> balance should be 20000 - 1000 = 19000!
    r5 = c2.post(
        "/decide",
        json={
            "session_id": "S-PERSIST",
            "seq": 5,
            "type": "BILL_PAY",
            "ts": "2026-12-10T22:12:00+06:00",
            "received_at": "2026-12-10T22:12:00+06:00",
            "customer": tr3["customer"],
            "account_id": "A-1",
            "amount": 1000,
            "biller_category": "GAS",
        },
    )
    assert r5.status_code == 200
    assert r5.get_json()["balance_after"] == 19000
    app2.extensions["session_manager"].store.close()


def test_compile_all_keyword_phrases() -> None:
    cases = [
        ("If the number of different MFS agents used for cash-outs of the same account in the 90 minutes before this event (including this one) is 3 or more, hold it as mule activity, and keep checking the rest.", "f.agents_90m"),
        ("If the number of earlier bill payments of the same account in the 20 minutes before this event is at least 2, hold it as card testing, and keep checking the rest.", "f.bills_20m"),
        ("If the number of earlier card payments of the same card in the 30 minutes before this event is at least 4, decline it as card testing, and don't check any further rules.", "f.card_30m"),
        ("If the number of earlier card payments of the same card in the 5 minutes before this event is 3 or more, hold it as card testing, and keep checking the rest.", "f.card_cnt_5m"),
        ("If the number of earlier card payments of the same card in the 10 minutes before this event is 3 or more, hold it as card testing, and keep checking the rest.", "f.card_count_10m"),
        ("If the number of earlier card payments of the same card in the 15 minutes before this event is 3 or more, hold it as card testing, and keep checking the rest.", "f.card_txn_15m"),
        ("If the largest amount among card payments of the same card in the 120 minutes before this event (including this one) is 5000 or more, hold it as card testing, and keep checking the rest.", "f.card_max_120m"),
        ("If the largest amount among earlier card payments of the same card in the 30 minutes before this event is more than 1000, hold it as card testing, and keep checking the rest.", "f.card_max_30m"),
        ("If the number of earlier card payments of the same card whose amount is at most 100 in the 10 minutes before this event is 3 or more, decline it as card testing, and don't check any further rules.", "f.small_card_10m"),
        ("If the number of earlier MFS cash-outs of the same customer in the 60 minutes before this event is 3 or more, hold it as mule activity, and keep checking the rest.", "f.cash_count_60m"),
        ("If the number of earlier MFS cash-outs of the same account in the 10 minutes before this event is 2 or more, hold it as mule activity, and keep checking the rest.", "f.cashouts_10m"),
        ("If the largest amount among earlier MFS cash-outs of the same account in the 45 minutes before this event is at least 15000, hold it as mule activity, and keep checking the rest.", "f.cash_max_45m"),
        ("If the number of different sender accounts sending transfers to the same payee in the 30 minutes before this event (including this one) is 3 or more, decline it as mule activity, and don't check any further rules.", "f.cp_senders_30m"),
        ("If the number of different sender accounts sending earlier transfers to the same payee in the 60 minutes before this event is 3 or more, decline it as mule activity, and don't check any further rules.", "f.payers_60m"),
        ("If the number of different sender accounts sending transfers to the same payee in the 15 minutes before this event (including this one) is 2 or more, hold it as mule activity, and keep checking the rest.", "f.senders_15m"),
        ("If the number of different sender accounts sending transfers to the same payee in the 60 minutes before this event (including this one) is 4 or more, decline it as mule activity, and don't check any further rules.", "f.senders_to_cp_60m"),
        ("If the sum of amount over earlier transfers or logins of the same customer in the 60 minutes before this event is at least 50000, hold it as mule activity, and keep checking the rest.", "f.cust_amt_60m"),
        ("If the number of earlier transfers or MFS cash-outs of the same device whose amount is at least 10000 in the 60 minutes before this event is 2 or more, hold it as account takeover, and keep checking the rest.", "f.dev_big_60m"),
        ("If the number of earlier logins of the same device whose success is false in the 30 minutes before this event is 3 or more, hold it as account takeover, and keep checking the rest.", "f.dev_fail_30m"),
        ("If the number of different customers among earlier logins or transfers of the same device in the 60 minutes before this event is 2 or more, decline it as mule activity, and don't check any further rules.", "f.dev_people_60m"),
        ("If the number of different devices among earlier logins of the same customer in the 60 minutes before this event is 2 or more, hold it as account takeover, and keep checking the rest.", "f.devices_60m"),
        ("If the number of earlier failed logins of the same customer in the 25 minutes before this event is 2 or more, hold it as account takeover, and keep checking the rest.", "f.failed_25m"),
        ("If the memo of the latest earlier transfer of the same account contains any of these, ignoring case: \"urgent\", hold it as social engineering scam, and keep checking the rest.", "f.last_memo"),
        ("If the memo of the latest earlier transfer or MFS cash-out of the same account is missing or null, approve it with no fraud reason, and keep checking the rest.", "f.last_out_memo"),
        ("If the method of the latest earlier password reset of the same customer is \"CALL_CENTER\", hold it as account takeover, and keep checking the rest.", "f.last_reset_method"),
        ("If the new device of the latest earlier device change of the same customer is \"D-1\", hold it as account takeover, and keep checking the rest.", "f.new_device"),
        ("If the customer's device was changed 30 minutes ago or less, hold it as account takeover, and keep checking the rest.", "f.mins_since_device_change"),
        ("If the minutes since the latest earlier failed login of the same customer is 15 minutes or less, hold it as account takeover, and keep checking the rest.", "f.mins_since_fail"),
        ("If the minutes since the latest earlier successful login of the same customer is 10 minutes or less, approve it with no fraud reason, and keep checking the rest.", "f.mins_since_login"),
        ("If the minutes since the latest earlier outgoing payment of the same account is 5 minutes or less, hold it as account takeover, and keep checking the rest.", "f.mins_since_out"),
        ("If the customer's password was reset 60 minutes ago or less, hold it as account takeover, and keep checking the rest.", "f.mins_since_reset"),
        ("If the number of earlier outgoing payments (transfers, MFS cash-outs, card payments or bill payments) of the same account in the 60 minutes before this event is 5 or more, hold it as account takeover, and keep checking the rest.", "f.out_cnt_60m"),
        ("If the sum of amount over earlier transfers of the same account whose first_seen is missing or null in the 90 minutes before this event is at least 30000, hold it as account takeover, and keep checking the rest.", "f.out_new_sum_90m"),
        ("If the sum of outgoing payments (transfers, MFS cash-outs, card payments or bill payments) of the same account in the 30 minutes before this event (including this one) is at least 50000, decline it as account takeover, and don't check any further rules.", "f.out_sum_30m_inc"),
        ("If the sum of earlier outgoing payments (transfers, MFS cash-outs, card payments or bill payments) of the same account in the 60 minutes before this event is at least 50000, hold it as account takeover, and keep checking the rest.", "f.out_sum_60m"),
        ("If the largest amount among earlier transfers of the same account in the 60 minutes before this event is at least 20000, hold it as account takeover, and keep checking the rest.", "f.tr_max_60m"),
        ("If the available balance of the account is less than 1000, hold it as dormant reactivation, and keep checking the rest.", "account.balance"),
        ("If the hour in Dhaka when the event happened is less than 5, hold it as dormant reactivation, and keep checking the rest.", "txn.hour"),
        ("If the amount as a percentage of the customer's average monthly outgoing is 200 or more, hold it as dormant reactivation, and keep checking the rest.", "txn.amount_pct_of_monthly_avg"),
        ("If the customer first paid this payee 2 days ago or less, hold it as social engineering scam, and keep checking the rest.", "counterparty.first_seen_days"),
        ("If full minutes since the customer last added this payee as a beneficiary is 30 or less, hold it as account takeover, and keep checking the rest.", "counterparty.mins_since_beneficiary_add"),
    ]
    for text, expected_fact in cases:
        cr = compile_rule({"id": "R-T", "priority": 1, "enabled": True, "text": text})
        assert cr.when["fact"] == expected_fact, f"For {text!r}, got {cr.when['fact']} != {expected_fact}"
