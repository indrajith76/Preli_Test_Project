"""SQLite WAL persistence layer for Night Watch sessions."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from typing import Any


class SessionStore:
    """Thread-safe SQLite storage with WAL mode for session recovery and durability."""

    def __init__(self, db_path: str) -> None:
        self.db_path = db_path
        self._lock = threading.Lock()
        if db_path != ":memory:":
            parent = os.path.dirname(os.path.abspath(db_path))
            if parent:
                os.makedirs(parent, exist_ok=True)
        self._conn = sqlite3.connect(db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            if db_path != ":memory:":
                self._conn.execute("PRAGMA journal_mode=WAL;")
                self._conn.execute("PRAGMA synchronous=NORMAL;")
            self._conn.execute("PRAGMA busy_timeout=5000;")
            self._init_schema()

    def _init_schema(self) -> None:
        self._conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS sessions (
                session_id TEXT PRIMARY KEY,
                config_json TEXT NOT NULL,
                active_rules_json TEXT,
                next_expected_seq INTEGER NOT NULL
            );

            CREATE TABLE IF NOT EXISTS responses (
                session_id TEXT NOT NULL,
                seq INTEGER NOT NULL,
                canonical_payload TEXT NOT NULL,
                status_code INTEGER NOT NULL,
                response_json TEXT NOT NULL,
                ts_sec INTEGER NOT NULL,
                event_json TEXT NOT NULL,
                include_in_history INTEGER NOT NULL,
                PRIMARY KEY (session_id, seq)
            );

            CREATE TABLE IF NOT EXISTS skipped_seqs (
                session_id TEXT NOT NULL,
                seq INTEGER NOT NULL,
                PRIMARY KEY (session_id, seq)
            );
            """
        )
        self._conn.commit()

    def save_session(
        self,
        session_id: str,
        config: dict[str, Any],
        active_rules_json: dict[str, Any] | None,
        next_expected_seq: int,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO sessions (session_id, config_json, active_rules_json, next_expected_seq)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(session_id) DO UPDATE SET
                    config_json=excluded.config_json,
                    active_rules_json=excluded.active_rules_json,
                    next_expected_seq=excluded.next_expected_seq
                """,
                (
                    session_id,
                    json.dumps(config, separators=(",", ":")),
                    json.dumps(active_rules_json, separators=(",", ":"))
                    if active_rules_json is not None
                    else None,
                    next_expected_seq,
                ),
            )
            self._conn.commit()

    def update_session_progress(
        self,
        session_id: str,
        next_expected_seq: int,
        active_rules_json: dict[str, Any] | None = None,
    ) -> None:
        with self._lock:
            if active_rules_json is not None:
                self._conn.execute(
                    "UPDATE sessions SET next_expected_seq = ?, active_rules_json = ? WHERE session_id = ?",
                    (
                        next_expected_seq,
                        json.dumps(active_rules_json, separators=(",", ":")),
                        session_id,
                    ),
                )
            else:
                self._conn.execute(
                    "UPDATE sessions SET next_expected_seq = ? WHERE session_id = ?",
                    (next_expected_seq, session_id),
                )
            self._conn.commit()

    def save_event_result(
        self,
        session_id: str,
        seq: int,
        canonical_payload: str,
        status_code: int,
        response_body: dict[str, Any],
        ts_sec: int,
        event_dict: dict[str, Any],
        include_in_history: bool,
        next_expected_seq: int,
        active_rules_json: dict[str, Any] | None = None,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO responses
                (session_id, seq, canonical_payload, status_code, response_json, ts_sec, event_json, include_in_history)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    session_id,
                    seq,
                    canonical_payload,
                    status_code,
                    json.dumps(response_body, separators=(",", ":")),
                    ts_sec,
                    json.dumps(event_dict, separators=(",", ":")),
                    1 if include_in_history else 0,
                ),
            )
            if active_rules_json is not None:
                self._conn.execute(
                    "UPDATE sessions SET next_expected_seq = ?, active_rules_json = ? WHERE session_id = ?",
                    (
                        next_expected_seq,
                        json.dumps(active_rules_json, separators=(",", ":")),
                        session_id,
                    ),
                )
            else:
                self._conn.execute(
                    "UPDATE sessions SET next_expected_seq = ? WHERE session_id = ?",
                    (next_expected_seq, session_id),
                )
            self._conn.commit()

    def save_skipped_seq(
        self,
        session_id: str,
        seq: int,
        next_expected_seq: int,
    ) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO skipped_seqs (session_id, seq) VALUES (?, ?)",
                (session_id, seq),
            )
            self._conn.execute(
                "UPDATE sessions SET next_expected_seq = ? WHERE session_id = ?",
                (next_expected_seq, session_id),
            )
            self._conn.commit()

    def load_all_sessions(self) -> list[dict[str, Any]]:
        """Load persisted sessions, responses, and skipped seqs for startup recovery."""
        with self._lock:
            session_rows = self._conn.execute(
                "SELECT session_id, config_json, active_rules_json, next_expected_seq FROM sessions"
            ).fetchall()
            out: list[dict[str, Any]] = []
            for srow in session_rows:
                sid = srow["session_id"]
                resp_rows = self._conn.execute(
                    """
                    SELECT seq, canonical_payload, status_code, response_json, ts_sec, event_json, include_in_history
                    FROM responses
                    WHERE session_id = ?
                    ORDER BY seq ASC
                    """,
                    (sid,),
                ).fetchall()
                skip_rows = self._conn.execute(
                    "SELECT seq FROM skipped_seqs WHERE session_id = ?",
                    (sid,),
                ).fetchall()
                out.append(
                    {
                        "session_id": sid,
                        "config": json.loads(srow["config_json"]),
                        "active_rules": json.loads(srow["active_rules_json"])
                        if srow["active_rules_json"] is not None
                        else None,
                        "next_expected_seq": srow["next_expected_seq"],
                        "responses": [
                            {
                                "seq": r["seq"],
                                "canonical_payload": r["canonical_payload"],
                                "status_code": r["status_code"],
                                "response_body": json.loads(r["response_json"]),
                                "ts_sec": r["ts_sec"],
                                "event": json.loads(r["event_json"]),
                                "include_in_history": bool(r["include_in_history"]),
                            }
                            for r in resp_rows
                        ],
                        "skipped_seqs": [r["seq"] for r in skip_rows],
                    }
                )
            return out

    def close(self) -> None:
        with self._lock:
            self._conn.close()
