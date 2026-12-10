"""Tests for API endpoints and strict request validation."""

from __future__ import annotations

import copy

from nightwatch.api import create_app


def _session_start(session_id: str = "S-1") -> dict:
    return {
        "session_id": session_id,
        "seq": 1,
        "type": "SESSION_START",
        "ts": "2026-12-10T22:00:00+06:00",
        "received_at": "2026-12-10T22:00:00+06:00",
        "config": {
            "night_start": "2026-12-10T22:00:00+06:00",
            "night_end": "2026-12-11T04:00:00+06:00",
            "hold_capacity_per_hour": 3,
            "gap_timeout_ms": 200,
            "accounts": [
                {"account_id": "A-1", "customer_id": "C-1", "balance": 50000},
                {"account_id": "A-2", "customer_id": "C-2", "balance": 10000},
            ],
            "rules": {
                "version": "R-1",
                "default": {"decision": "APPROVE", "reason": "NONE"},
                "rules": [],
            },
        },
    }


def _transfer(session_id: str = "S-1", seq: int = 2) -> dict:
    return {
        "session_id": session_id,
        "seq": seq,
        "type": "TRANSFER",
        "ts": "2026-12-10T22:05:00+06:00",
        "received_at": "2026-12-10T22:05:01+06:00",
        "customer": {
            "id": "C-1",
            "segment": "SALARIED",
            "age_band": "26-35",
            "account_age_days": 365,
            "last_active_days": 1,
            "avg_monthly_out": 20000,
            "home_geo": "Dhaka",
        },
        "account_id": "A-1",
        "amount": 5000,
        "rail": "NPSB",
        "device_id": "D-1",
        "geo": "Dhaka",
        "counterparty": {
            "account_id": "X-99",
            "bank": "City Bank",
            "name": "Alice",
            "first_seen": None,
        },
        "memo": "rent",
    }


def test_health_endpoint() -> None:
    app = create_app(":memory:")
    client = app.test_client()
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.get_json() == {"status": "ok"}


def test_malformed_json_and_array() -> None:
    app = create_app(":memory:")
    client = app.test_client()

    r1 = client.post("/decide", data="{bad json", content_type="application/json")
    assert r1.status_code == 400
    assert r1.get_json() == {"error": "MALFORMED_JSON"}

    r2 = client.post("/decide", json=[1, 2, 3])
    assert r2.status_code == 400
    assert r2.get_json() == {"error": "MALFORMED_JSON"}

    r3 = client.post("/decide", data="", content_type="application/json")
    assert r3.status_code == 400
    assert r3.get_json() == {"error": "MALFORMED_JSON"}


def test_missing_null_and_invalid_fields_do_not_consume_seq() -> None:
    app = create_app(":memory:")
    client = app.test_client()

    assert client.post("/decide", json=_session_start()).status_code == 200

    # Unknown type
    bad_type = _transfer()
    bad_type["type"] = "WIRE_TRANSFER"
    r = client.post("/decide", json=bad_type)
    assert r.status_code == 400 and r.get_json() == {"error": "UNKNOWN_TYPE"}

    # Missing field
    missing = _transfer()
    del missing["rail"]
    r = client.post("/decide", json=missing)
    assert r.status_code == 400 and r.get_json() == {"error": "MISSING_FIELD"}

    # Null required field
    null_field = _transfer()
    null_field["amount"] = None
    r = client.post("/decide", json=null_field)
    assert r.status_code == 400 and r.get_json() == {"error": "MISSING_FIELD"}

    # Missing counterparty.first_seen key
    no_fs = _transfer()
    del no_fs["counterparty"]["first_seen"]
    r = client.post("/decide", json=no_fs)
    assert r.status_code == 400 and r.get_json() == {"error": "MISSING_FIELD"}

    # Boolean amount rejected as invalid integer
    bool_amt = _transfer()
    bool_amt["amount"] = True
    r = client.post("/decide", json=bool_amt)
    assert r.status_code == 400 and r.get_json() == {"error": "INVALID_FIELD"}

    # Non-positive amount
    zero_amt = _transfer()
    zero_amt["amount"] = 0
    r = client.post("/decide", json=zero_amt)
    assert r.status_code == 400 and r.get_json() == {"error": "INVALID_FIELD"}

    # Invalid enum
    bad_rail = _transfer()
    bad_rail["rail"] = "SWIFT"
    r = client.post("/decide", json=bad_rail)
    assert r.status_code == 400 and r.get_json() == {"error": "INVALID_FIELD"}

    # Invalid timestamp
    bad_ts = _transfer()
    bad_ts["ts"] = "2026-12-10T22:05:00Z"
    r = client.post("/decide", json=bad_ts)
    assert r.status_code == 400 and r.get_json() == {"error": "INVALID_FIELD"}

    # Unknown account
    unk_acc = _transfer()
    unk_acc["account_id"] = "A-999"
    r = client.post("/decide", json=unk_acc)
    assert r.status_code == 400 and r.get_json() == {"error": "UNKNOWN_ACCOUNT"}

    # Unknown INTERNAL transfer counterparty
    unk_int = _transfer()
    unk_int["rail"] = "INTERNAL"
    unk_int["counterparty"]["account_id"] = "A-999"
    r = client.post("/decide", json=unk_int)
    assert r.status_code == 400 and r.get_json() == {"error": "UNKNOWN_ACCOUNT"}

    # Unknown session
    unk_sess = _transfer(session_id="S-NOPE")
    r = client.post("/decide", json=unk_sess)
    assert r.status_code == 400 and r.get_json() == {"error": "UNKNOWN_SESSION"}

    # Now send valid seq=2; must succeed because 400s did not consume seq=2!
    valid = copy.deepcopy(_transfer())
    del valid["memo"]  # optional memo absent is valid
    valid["extra_ignored_field"] = "hello"  # extra fields ignored
    r_ok = client.post("/decide", json=valid)
    assert r_ok.status_code == 200
    assert r_ok.get_json()["decision"] == "APPROVE"
    assert r_ok.get_json()["balance_after"] == 45000
