"""Live threaded HTTP server integration test over real TCP sockets."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import requests
from werkzeug.serving import make_server

from nightwatch.api import create_app

NIGHT_0_PATH = Path(r"G:\Port City\RUET_Hackathon\problem_set\Night_Watch_Night_0.json")


def test_live_http_server_night_0_and_errors(tmp_path: Path) -> None:
    app = create_app(db_path=str(tmp_path / "live.db"))
    server = make_server("127.0.0.1", 0, app, threaded=True)
    port = server.server_port
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    base = f"http://127.0.0.1:{port}"
    try:
        # 1. Health check
        h = requests.get(f"{base}/health", timeout=5)
        assert h.status_code == 200
        assert h.json() == {"status": "ok"}

        # 2. Malformed JSON -> 400 JSON (no HTML)
        bad = requests.post(
            f"{base}/decide",
            data="{invalid",
            headers={"Content-Type": "application/json"},
            timeout=5,
        )
        assert bad.status_code == 400
        assert bad.json() == {"error": "MALFORMED_JSON"}

        # 3. Run Night 0 over real HTTP with OOO wave [4, 3]
        data = json.loads(NIGHT_0_PATH.read_text(encoding="utf-8"))
        deliveries = data["deliveries"]
        by_seq = {d["event"]["seq"]: d for d in deliveries}
        results: dict[int, tuple[int, dict]] = {}

        for seq in (1, 2):
            r = requests.post(f"{base}/decide", json=by_seq[seq]["event"], timeout=8)
            results[seq] = (r.status_code, r.json())

        # OOO wave [4, 3]
        def _send_seq(seq_num: int, delay: float) -> None:
            if delay:
                threading.Event().wait(delay)
            r = requests.post(f"{base}/decide", json=by_seq[seq_num]["event"], timeout=8)
            results[seq_num] = (r.status_code, r.json())

        t4 = threading.Thread(target=_send_seq, args=(4, 0.0))
        t3 = threading.Thread(target=_send_seq, args=(3, 0.04))
        t4.start()
        t3.start()
        t4.join()
        t3.join()

        for seq in (5, 6, 7):
            r = requests.post(f"{base}/decide", json=by_seq[seq]["event"], timeout=8)
            results[seq] = (r.status_code, r.json())

        for d in deliveries:
            seq = d["event"]["seq"]
            st, body = results[seq]
            assert st == d["status"]
            assert body["decision"] == d["body"]["decision"]
            assert body["reason_codes"] == d["body"]["reason_codes"]
            assert body["matched_rules"] == d["body"]["matched_rules"]
            assert body["actions"] == d["body"]["actions"]
            if "balance_after" in d["body"]:
                assert body["balance_after"] == d["body"]["balance_after"]
            if "facts" in d["body"]:
                assert body["facts"] == d["body"]["facts"]
    finally:
        server.shutdown()
        app.extensions["session_manager"].store.close()
