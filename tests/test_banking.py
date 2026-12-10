"""Tests for banking pipeline, holds, freezes, analyst verdicts, and internal transfers."""

from __future__ import annotations

from nightwatch.api import create_app


def _make_start(hold_cap: int = 1) -> dict:
    return {
        "session_id": "S-BANK",
        "seq": 1,
        "type": "SESSION_START",
        "ts": "2026-12-10T22:00:00+06:00",
        "received_at": "2026-12-10T22:00:00+06:00",
        "config": {
            "night_start": "2026-12-10T22:00:00+06:00",
            "night_end": "2026-12-11T04:00:00+06:00",
            "hold_capacity_per_hour": hold_cap,
            "gap_timeout_ms": 200,
            "accounts": [
                {"account_id": "A-1", "customer_id": "C-1", "balance": 10000},
                {"account_id": "A-2", "customer_id": "C-2", "balance": 5000},
            ],
            "rules": {
                "version": "R-1",
                "default": {"decision": "APPROVE", "reason": "NONE"},
                "rules": [
                    {
                        "id": "R-HOLD",
                        "priority": 10,
                        "enabled": True,
                        "text": "If the amount is at least 3000 Taka and the amount is less than 7000 Taka, hold it for the analysts as mule activity, and don't check any further rules.",
                    },
                    {
                        "id": "R-FREEZE",
                        "priority": 20,
                        "enabled": True,
                        "text": "If the amount is 7000 Taka or more, decline it as account takeover, freeze the account, and don't check any further rules.",
                    },
                ],
            },
        },
    }


def _cust(cid: str = "C-1") -> dict:
    return {
        "id": cid,
        "segment": "SALARIED",
        "age_band": "26-35",
        "account_age_days": 100,
        "last_active_days": 1,
        "avg_monthly_out": 10000,
        "home_geo": "Dhaka",
    }


def _transfer(seq: int, ts: str, amount: int, rail: str = "INTERNAL", cp_id: str = "A-2") -> dict:
    return {
        "session_id": "S-BANK",
        "seq": seq,
        "type": "TRANSFER",
        "ts": ts,
        "received_at": ts,
        "customer": _cust("C-1"),
        "account_id": "A-1",
        "amount": amount,
        "rail": rail,
        "device_id": "D-1",
        "geo": "Dhaka",
        "counterparty": {"account_id": cp_id, "bank": "Byte Bank", "name": "C2", "first_seen": None},
    }


def test_holds_internal_transfers_capacity_freeze_and_money_in() -> None:
    app = create_app(":memory:")
    c = app.test_client()

    assert c.post("/decide", json=_make_start(hold_cap=1)).status_code == 200

    # seq 2: 4000 INTERNAL transfer -> HOLD (A-1: 10000 -> 6000, A-2 stays 5000 until LEGIT)
    r2 = c.post("/decide", json=_transfer(2, "2026-12-10T22:10:00+06:00", 4000)).get_json()
    assert r2["decision"] == "HOLD"
    assert r2["balance_after"] == 6000

    # seq 3: another 3500 in same hour 22 -> HOLD capacity exceeded -> APPROVE with HOLD_CAPACITY_EXCEEDED!
    # A-1: 6000 -> 2500, A-2 immediately credited: 5000 -> 8500
    r3 = c.post("/decide", json=_transfer(3, "2026-12-10T22:20:00+06:00", 3500)).get_json()
    assert r3["decision"] == "APPROVE"
    assert r3["reason_codes"] == ["HOLD_CAPACITY_EXCEEDED"]
    assert r3["matched_rules"] == ["R-HOLD"]
    assert r3["balance_after"] == 2500

    # seq 4: ANALYST_VERDICT LEGIT on seq 2 -> captures hold & credits A-2 (+4000 -> 12500)
    r4 = c.post(
        "/decide",
        json={
            "session_id": "S-BANK",
            "seq": 4,
            "type": "ANALYST_VERDICT",
            "ts": "2026-12-10T22:25:00+06:00",
            "received_at": "2026-12-10T22:25:00+06:00",
            "ref_seq": 2,
            "verdict": "LEGIT",
        },
    )
    assert r4.status_code == 200

    # Verify A-2 now has 12500 by doing a 12500 transfer from A-2 (insufficient if <12500!)
    # Actually let's test A-1 insufficient funds at seq 5 (A-1 has 2500, try 5000)
    r5 = c.post("/decide", json=_transfer(5, "2026-12-10T22:30:00+06:00", 5000)).get_json()
    assert r5["decision"] == "DECLINE"
    assert r5["reason_codes"] == ["INSUFFICIENT_FUNDS"]
    assert r5["balance_after"] == 2500

    # seq 6: SALARY_CREDIT into A-1 (+10000 -> 12500)
    r6 = c.post(
        "/decide",
        json={
            "session_id": "S-BANK",
            "seq": 6,
            "type": "SALARY_CREDIT",
            "ts": "2026-12-10T22:35:00+06:00",
            "received_at": "2026-12-10T22:35:00+06:00",
            "customer": _cust("C-1"),
            "account_id": "A-1",
            "amount": 10000,
            "source": "ACME Corp",
        },
    ).get_json()
    assert r6["decision"] == "APPROVE"
    assert r6["balance_after"] == 12500

    # seq 7: 8000 transfer -> DECLINE + FREEZE
    r7 = c.post("/decide", json=_transfer(7, "2026-12-10T22:40:00+06:00", 8000)).get_json()
    assert r7["decision"] == "DECLINE"
    assert r7["actions"] == [{"type": "FREEZE", "account_id": "A-1"}]
    assert r7["balance_after"] == 12500

    # seq 8: money-out from frozen A-1 -> DECLINE ACCOUNT_FROZEN
    r8 = c.post("/decide", json=_transfer(8, "2026-12-10T22:45:00+06:00", 100)).get_json()
    assert r8["decision"] == "DECLINE"
    assert r8["reason_codes"] == ["ACCOUNT_FROZEN"]
    assert r8["balance_after"] == 12500

    # seq 9: REMITTANCE_IN into frozen A-1 -> still credited!
    r9 = c.post(
        "/decide",
        json={
            "session_id": "S-BANK",
            "seq": 9,
            "type": "REMITTANCE_IN",
            "ts": "2026-12-10T22:50:00+06:00",
            "received_at": "2026-12-10T22:50:00+06:00",
            "customer": _cust("C-1"),
            "account_id": "A-1",
            "amount": 2000,
            "source_country": "UAE",
        },
    ).get_json()
    assert r9["decision"] == "APPROVE"
    assert r9["balance_after"] == 14500

    # seq 10: A-2 checks balance (should be 12500 from initial 5000 + seq3 3500 + seq4 4000)
    r10 = c.post(
        "/decide",
        json={
            "session_id": "S-BANK",
            "seq": 10,
            "type": "TRANSFER",
            "ts": "2026-12-10T23:05:00+06:00",
            "received_at": "2026-12-10T23:05:00+06:00",
            "customer": _cust("C-2"),
            "account_id": "A-2",
            "amount": 500,
            "rail": "NPSB",
            "device_id": "D-2",
            "geo": "Dhaka",
            "counterparty": {"account_id": "X-1", "bank": "B", "name": "N", "first_seen": None},
        },
    ).get_json()
    assert r10["decision"] == "APPROVE"
    assert r10["balance_after"] == 12000


def test_fraud_verdict_releases_hold_and_marks_confirmed_fraud() -> None:
    app = create_app(":memory:")
    c = app.test_client()
    start = _make_start(hold_cap=5)
    start["config"]["rules"]["rules"] = [
        {
            "id": "R-HOLD-X",
            "priority": 10,
            "enabled": True,
            "text": "If the amount is at least 1000 Taka and the payee is new, hold it as mule activity, and keep checking the rest.",
        },
        {
            "id": "R-FRAUD-CP",
            "priority": 5,
            "enabled": True,
            "text": "If the bank's analysts have confirmed this payee as a fraudster, decline it as mule activity, and don't check any further rules.",
        },
    ]
    # Note: phrasing for counterparty.is_new vs confirmed_fraud
    start["config"]["rules"]["rules"][0]["text"] = (
        "If it's a transfer to a payee they have never paid before, hold it as mule activity, and keep checking the rest."
    )
    assert c.post("/decide", json=start).status_code == 200

    # seq 2: transfer to X-9 -> HOLD (10000 -> 7000)
    r2 = c.post("/decide", json=_transfer(2, "2026-12-10T22:10:00+06:00", 3000, rail="NPSB", cp_id="X-9")).get_json()
    assert r2["decision"] == "HOLD"
    assert r2["balance_after"] == 7000
    assert r2["facts"]["counterparty.confirmed_fraud"] is False

    # seq 3: FRAUD verdict on seq 2 -> releases 3000 (7000 -> 10000) and marks X-9 confirmed_fraud
    c.post(
        "/decide",
        json={
            "session_id": "S-BANK",
            "seq": 3,
            "type": "ANALYST_VERDICT",
            "ts": "2026-12-10T22:15:00+06:00",
            "received_at": "2026-12-10T22:15:00+06:00",
            "ref_seq": 2,
            "verdict": "FRAUD",
        },
    )

    # seq 4: transfer to X-9 -> DECLINE by R-FRAUD-CP, balance stays 10000
    r4 = c.post("/decide", json=_transfer(4, "2026-12-10T22:20:00+06:00", 1000, rail="NPSB", cp_id="X-9")).get_json()
    assert r4["decision"] == "DECLINE"
    assert r4["matched_rules"] == ["R-FRAUD-CP"]
    assert r4["balance_after"] == 10000
    assert r4["facts"]["counterparty.confirmed_fraud"] is True
