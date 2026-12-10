"""Integration test for Night 0 (P-03) reconstructing waves and out-of-order delivery."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from nightwatch.api import create_app

NIGHT_0_PATH = Path(r"G:\Port City\RUET_Hackathon\problem_set\Night_Watch_Night_0.json")


def _assert_matches_expected(actual_status: int, actual_body: dict, expected_status: int, expected_body: dict) -> None:
    assert actual_status == expected_status, f"Expected status {expected_status}, got {actual_status}: {actual_body}"
    for key in ("decision", "reason_codes", "matched_rules", "actions"):
        assert actual_body.get(key) == expected_body.get(key), (
            f"Mismatch on {key}: actual={actual_body.get(key)} expected={expected_body.get(key)}"
        )
    if "balance_after" in expected_body:
        assert actual_body.get("balance_after") == expected_body["balance_after"]
    if "facts" in expected_body:
        assert actual_body.get("facts") == expected_body["facts"]
    if "explanation" in expected_body:
        assert isinstance(actual_body.get("explanation"), str) and actual_body["explanation"]


def test_night_0_full_wave_simulation() -> None:
    data = json.loads(NIGHT_0_PATH.read_text(encoding="utf-8"))
    deliveries = data["deliveries"]
    waves = data["waves"]

    app = create_app(db_path=":memory:")

    # Index deliveries by seq for wave reconstruction
    by_seq = {d["event"]["seq"]: d for d in deliveries}
    results: dict[int, tuple[int, dict]] = {}

    # Track blocks of OOO waves
    ooo_idx = 0
    i = 0
    while i < len(deliveries):
        d = deliveries[i]
        if d["wave"] == "seq":
            with app.test_client() as client:
                resp = client.post("/decide", json=d["event"])
                results[d["event"]["seq"]] = (resp.status_code, resp.get_json())
            i += 1
        elif d["wave"] == "ooo":
            block_id = d["block"]
            block_seqs: list[int] = []
            while i < len(deliveries) and deliveries[i]["wave"] == "ooo" and deliveries[i]["block"] == block_id:
                block_seqs.append(deliveries[i]["event"]["seq"])
                i += 1
            # Reconstruct delivery order from top-level waves metadata
            wave_meta = waves[ooo_idx]
            ooo_idx += 1
            assert wave_meta["kind"] == "ooo"
            send_order = wave_meta["order"]
            assert set(send_order) == set(block_seqs)

            # Send in out-of-order sequence concurrently (staggered by 30ms, matching <=100ms spec)
            threads: list[threading.Thread] = []

            def _send(seq_num: int, delay: float) -> None:
                if delay > 0:
                    time.sleep(delay)
                with app.test_client() as client:
                    resp = client.post("/decide", json=by_seq[seq_num]["event"])
                    results[seq_num] = (resp.status_code, resp.get_json())

            for idx, seq_num in enumerate(send_order):
                t = threading.Thread(target=_send, args=(seq_num, idx * 0.03))
                threads.append(t)
                t.start()
            for t in threads:
                t.join()

    # Verify all responses against Night 0 expected outputs
    for d in deliveries:
        seq = d["event"]["seq"]
        actual_status, actual_body = results[seq]
        _assert_matches_expected(actual_status, actual_body, d["status"], d["body"])

    # Explicit verification of P-03 seq 6
    s6_status, s6_body = results[6]
    assert s6_status == 200
    assert s6_body["decision"] == "HOLD"
    assert s6_body["reason_codes"] == ["ACCOUNT_TAKEOVER"]
    assert s6_body["matched_rules"] == ["R-ATO-03"]
    assert s6_body["balance_after"] == 65000
    assert s6_body["facts"] == {
        "f.mins_since_sim_swap": 15,
        "counterparty.is_new": True,
        "f.out_count_10m": 0,
        "f.failed_logins_45m": 2,
    }
