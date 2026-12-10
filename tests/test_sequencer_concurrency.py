"""Tests for sequencing, gap timeout, duplicates, 422 compilation failure, concurrency, and isolation."""

from __future__ import annotations

import copy
import threading
import time

from nightwatch.api import create_app


def _start(sid: str, gap_ms: int = 200, balance: int = 10000, bad_rules: bool = False) -> dict:
    return {
        "session_id": sid,
        "seq": 1,
        "type": "SESSION_START",
        "ts": "2026-12-10T22:00:00+06:00",
        "received_at": "2026-12-10T22:00:00+06:00",
        "config": {
            "night_start": "2026-12-10T22:00:00+06:00",
            "night_end": "2026-12-11T04:00:00+06:00",
            "hold_capacity_per_hour": 5,
            "gap_timeout_ms": gap_ms,
            "accounts": [{"account_id": "A-1", "customer_id": "C-1", "balance": balance}],
            "rules": {
                "version": "R-1",
                "default": {"decision": "APPROVE", "reason": "NONE"},
                "rules": (
                    [{"id": "R-BAD", "priority": 1, "enabled": True, "text": "invalid unparseable gibberish"}]
                    if bad_rules
                    else []
                ),
            },
        },
    }


def _login(sid: str, seq: int, ts: str) -> dict:
    return {
        "session_id": sid,
        "seq": seq,
        "type": "LOGIN",
        "ts": ts,
        "received_at": ts,
        "customer": {
            "id": "C-1",
            "segment": "SALARIED",
            "age_band": "26-35",
            "account_age_days": 100,
            "last_active_days": 1,
            "avg_monthly_out": 5000,
            "home_geo": "Dhaka",
        },
        "device_id": "D-1",
        "geo": "Dhaka",
        "success": True,
    }


def _bill(sid: str, seq: int, ts: str, amount: int = 1000) -> dict:
    return {
        "session_id": sid,
        "seq": seq,
        "type": "BILL_PAY",
        "ts": ts,
        "received_at": ts,
        "customer": {
            "id": "C-1",
            "segment": "SALARIED",
            "age_band": "26-35",
            "account_age_days": 100,
            "last_active_days": 1,
            "avg_monthly_out": 5000,
            "home_geo": "Dhaka",
        },
        "account_id": "A-1",
        "amount": amount,
        "biller_category": "ELECTRICITY",
    }


def test_gap_timeout_stale_seq_and_duplicates() -> None:
    app = create_app(":memory:")
    client = app.test_client()
    assert client.post("/decide", json=_start("S-GAP", gap_ms=150)).status_code == 200

    # seq 2 is dropped; send seq 3 -> waits ~150ms then processes
    t0 = time.monotonic()
    r3 = client.post("/decide", json=_login("S-GAP", 3, "2026-12-10T22:02:00+06:00"))
    elapsed = time.monotonic() - t0
    assert r3.status_code == 200
    assert elapsed >= 0.12

    # Late seq 2 arrives -> 409 STALE_SEQ
    r2_late = client.post("/decide", json=_login("S-GAP", 2, "2026-12-10T22:01:00+06:00"))
    assert r2_late.status_code == 409
    assert r2_late.get_json() == {"error": "STALE_SEQ"}

    # Exact duplicate of seq 3 -> 200 cached
    r3_dup = client.post("/decide", json=_login("S-GAP", 3, "2026-12-10T22:02:00+06:00"))
    assert r3_dup.status_code == 200
    assert r3_dup.get_json() == r3.get_json()

    # Different payload on seq 3 -> 409 PAYLOAD_MISMATCH
    diff3 = _login("S-GAP", 3, "2026-12-10T22:02:00+06:00")
    diff3["device_id"] = "D-999"
    r3_mismatch = client.post("/decide", json=diff3)
    assert r3_mismatch.status_code == 409
    assert r3_mismatch.get_json() == {"error": "PAYLOAD_MISMATCH"}


def test_422_compilation_failures_session_start_and_rules_update() -> None:
    app = create_app(":memory:")
    client = app.test_client()

    # Failed SESSION_START -> 422, consumes seq 1, session exists with default rules
    s1 = _start("S-422", bad_rules=True)
    r1 = client.post("/decide", json=s1)
    assert r1.status_code == 422
    assert r1.get_json() == {"error": "COMPILATION_FAILED"}

    # Duplicate of failed SESSION_START -> same 422
    r1_dup = client.post("/decide", json=copy.deepcopy(s1))
    assert r1_dup.status_code == 422

    # Subsequent event works using default APPROVE
    r2 = client.post("/decide", json=_bill("S-422", 2, "2026-12-10T22:05:00+06:00", amount=1000))
    assert r2.status_code == 200
    assert r2.get_json()["decision"] == "APPROVE"
    assert r2.get_json()["balance_after"] == 9000

    # Valid RULES_UPDATE at seq 3
    r3 = client.post(
        "/decide",
        json={
            "session_id": "S-422",
            "seq": 3,
            "type": "RULES_UPDATE",
            "ts": "2026-12-10T22:06:00+06:00",
            "received_at": "2026-12-10T22:06:00+06:00",
            "rules": {
                "version": "R-2",
                "default": {"decision": "APPROVE", "reason": "NONE"},
                "rules": [
                    {
                        "id": "R-BILL",
                        "priority": 10,
                        "enabled": True,
                        "text": "If the amount is at least 500 Taka, hold it as card testing, and don't check any further rules.",
                    }
                ],
            },
        },
    )
    assert r3.status_code == 200

    # Failed RULES_UPDATE at seq 4 -> 422, keeps R-2 active, consumes seq 4
    r4 = client.post(
        "/decide",
        json={
            "session_id": "S-422",
            "seq": 4,
            "type": "RULES_UPDATE",
            "ts": "2026-12-10T22:07:00+06:00",
            "received_at": "2026-12-10T22:07:00+06:00",
            "rules": {
                "version": "R-3",
                "default": {"decision": "APPROVE", "reason": "NONE"},
                "rules": [{"id": "X", "priority": 1, "enabled": True, "text": "broken gibberish"}],
            },
        },
    )
    assert r4.status_code == 422

    # seq 5 still uses R-2 (HOLD)
    r5 = client.post("/decide", json=_bill("S-422", 5, "2026-12-10T22:08:00+06:00", amount=600))
    assert r5.status_code == 200
    assert r5.get_json()["decision"] == "HOLD"


def test_concurrency_burst_and_session_isolation() -> None:
    app = create_app(":memory:")
    with app.test_client() as c:
        assert c.post("/decide", json=_start("S-ISO-1", gap_ms=500, balance=10000)).status_code == 200
        assert c.post("/decide", json=_start("S-ISO-2", gap_ms=500, balance=10000)).status_code == 200

    # Fire 30 concurrent bill_pay requests (seq 2..31) in shuffled order across two sessions
    # Balance is 10000, each bill is 1000 -> first 10 APPROVE, remaining 20 INSUFFICIENT_FUNDS!
    results_s1: dict[int, dict] = {}
    results_s2: dict[int, dict] = {}
    lock = threading.Lock()

    def _worker(sid: str, seq: int, out: dict) -> None:
        sec_str = f"2026-12-10T22:00:{seq:02d}+06:00"
        with app.test_client() as client:
            resp = client.post("/decide", json=_bill(sid, seq, sec_str, amount=1000))
            assert resp.status_code == 200
            with lock:
                out[seq] = resp.get_json()

    threads: list[threading.Thread] = []
    # Reverse order to maximize out-of-order concurrency!
    for seq in range(31, 1, -1):
        threads.append(threading.Thread(target=_worker, args=("S-ISO-1", seq, results_s1)))
        threads.append(threading.Thread(target=_worker, args=("S-ISO-2", seq, results_s2)))
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    for res_map in (results_s1, results_s2):
        assert len(res_map) == 30
        for seq in range(2, 12):
            assert res_map[seq]["decision"] == "APPROVE"
            assert res_map[seq]["balance_after"] == 10000 - (seq - 1) * 1000
        for seq in range(12, 32):
            assert res_map[seq]["decision"] == "DECLINE"
            assert res_map[seq]["reason_codes"] == ["INSUFFICIENT_FUNDS"]
            assert res_map[seq]["balance_after"] == 0
