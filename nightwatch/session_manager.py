"""Thread-safe session manager and per-session out-of-order event sequencer."""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from nightwatch.bank_engine import ack_response, process_money_event
from nightwatch.errors import (
    CompilationFailedError,
    PayloadMismatchError,
    StaleSeqError,
    UnknownSessionError,
)
from nightwatch.ledger import AccountState, NightLedger
from nightwatch.rule_engine.compiler import CompiledRuleset, compile_ruleset
from nightwatch.session_store import SessionStore
from nightwatch.validation import (
    MONEY_EVENT_TYPES,
    parse_dhaka_timestamp,
    validate_event_schema,
    validate_session_accounts,
)


def canonicalize_payload(payload: dict[str, Any]) -> str:
    """Return a deterministic canonical JSON string for exact duplicate checking."""
    return json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))


@dataclass
class CompletedEntry:
    canonical_payload: str
    status_code: int
    response_body: dict[str, Any]


@dataclass
class PendingEntry:
    seq: int
    event: dict[str, Any]
    ts_dt: datetime
    canonical_payload: str


@dataclass
class SessionState:
    session_id: str
    account_ids: set[str]
    gap_timeout_ms: int
    ledger: NightLedger
    ruleset: CompiledRuleset
    next_expected_seq: int = 1
    completed: dict[int, CompletedEntry] = field(default_factory=dict)
    skipped_seqs: set[int] = field(default_factory=set)
    pending: dict[int, PendingEntry] = field(default_factory=dict)
    history: list[tuple[int, int, dict[str, Any]]] = field(default_factory=list)
    events_by_seq: dict[int, dict[str, Any]] = field(default_factory=dict)
    gap_started_at: float | None = None
    cond: threading.Condition = field(default_factory=threading.Condition)


class SessionManager:
    """Manages isolated simulated nights with per-session sequencing and persistence."""

    def __init__(self, db_path: str = "instance/nightwatch.db") -> None:
        self.store = SessionStore(db_path)
        self._sessions_lock = threading.Lock()
        self._sessions: dict[str, SessionState] = {}
        self._recover_from_store()

    def _empty_ruleset(self, rules_dict: dict[str, Any]) -> CompiledRuleset:
        return CompiledRuleset(
            version=rules_dict["version"],
            default_decision=rules_dict["default"]["decision"],
            default_reason=rules_dict["default"]["reason"],
            rules=(),
            enabled_reportable_facts=frozenset(),
        )

    def _build_ledger_from_config(self, config: dict[str, Any]) -> tuple[NightLedger, set[str]]:
        accounts: dict[str, AccountState] = {}
        account_ids: set[str] = set()
        for acc in config["accounts"]:
            aid = acc["account_id"]
            account_ids.add(aid)
            accounts[aid] = AccountState(
                account_id=aid,
                customer_id=acc["customer_id"],
                balance=acc["balance"],
                frozen=False,
            )
        ledger = NightLedger(
            hold_capacity_per_hour=config["hold_capacity_per_hour"],
            accounts=accounts,
        )
        return ledger, account_ids

    def _recover_from_store(self) -> None:
        """Replay persisted events on startup to rebuild in-memory session state."""
        saved_sessions = self.store.load_all_sessions()
        for data in saved_sessions:
            sid = data["session_id"]
            config = data["config"]
            ledger, account_ids = self._build_ledger_from_config(config)
            try:
                ruleset = compile_ruleset(config["rules"])
            except CompilationFailedError:
                ruleset = self._empty_ruleset(config["rules"])

            session = SessionState(
                session_id=sid,
                account_ids=account_ids,
                gap_timeout_ms=config["gap_timeout_ms"],
                ledger=ledger,
                ruleset=ruleset,
                next_expected_seq=data["next_expected_seq"],
                skipped_seqs=set(data["skipped_seqs"]),
            )
            for r in data["responses"]:
                seq = r["seq"]
                session.completed[seq] = CompletedEntry(
                    canonical_payload=r["canonical_payload"],
                    status_code=r["status_code"],
                    response_body=r["response_body"],
                )
                if r["include_in_history"]:
                    ev = r["event"]
                    ts_dt = parse_dhaka_timestamp(ev["ts"], "ts")
                    if seq == 1 and ev["type"] == "SESSION_START":
                        session.history.append((seq, r["ts_sec"], ev))
                        session.events_by_seq[seq] = ev
                    else:
                        self._apply_event_in_memory(session, seq, ev, ts_dt)
            self._sessions[sid] = session

    def _apply_event_in_memory(
        self,
        session: SessionState,
        seq: int,
        event: dict[str, Any],
        ts_dt: datetime,
    ) -> tuple[int, dict[str, Any], bool, dict[str, Any] | None]:
        """Execute one event against the session in seq order.

        Returns (status_code, response_body, include_in_history, new_rules_json_if_updated).
        """
        etype = event["type"]
        ts_sec = int(ts_dt.timestamp())

        if etype == "RULES_UPDATE":
            try:
                new_ruleset = compile_ruleset(event["rules"])
            except CompilationFailedError:
                # 422 takes its seq turn, keeps previous ruleset, not added to feature history
                return 422, {"error": "COMPILATION_FAILED"}, False, None
            session.ruleset = new_ruleset
            session.history.append((seq, ts_sec, event))
            session.events_by_seq[seq] = event
            return 200, ack_response(), True, event["rules"]

        if etype == "ANALYST_VERDICT":
            ref_seq = event["ref_seq"]
            ref_event = session.events_by_seq.get(ref_seq)
            session.ledger.apply_analyst_verdict(ref_seq, event["verdict"], ref_event)
            session.history.append((seq, ts_sec, event))
            session.events_by_seq[seq] = event
            return 200, ack_response(), True, None

        if etype in MONEY_EVENT_TYPES:
            resp = process_money_event(
                event=event,
                ts_dt=ts_dt,
                ledger=session.ledger,
                ruleset=session.ruleset,
                history=session.history,
            )
            session.history.append((seq, ts_sec, event))
            session.events_by_seq[seq] = event
            return 200, resp, True, None

        # Other non-money events: LOGIN, DEVICE_CHANGE, SIM_SWAP, PASSWORD_RESET, BENEFICIARY_ADD, SESSION_END
        session.history.append((seq, ts_sec, event))
        session.events_by_seq[seq] = event
        return 200, ack_response(), True, None

    def _process_and_store(
        self,
        session: SessionState,
        seq: int,
        event: dict[str, Any],
        ts_dt: datetime,
        canonical_payload: str,
    ) -> None:
        status_code, response_body, include_in_history, updated_rules = self._apply_event_in_memory(
            session, seq, event, ts_dt
        )
        session.completed[seq] = CompletedEntry(
            canonical_payload=canonical_payload,
            status_code=status_code,
            response_body=response_body,
        )
        session.next_expected_seq = seq + 1
        self.store.save_event_result(
            session_id=session.session_id,
            seq=seq,
            canonical_payload=canonical_payload,
            status_code=status_code,
            response_body=response_body,
            ts_sec=int(ts_dt.timestamp()),
            event_dict=event,
            include_in_history=include_in_history,
            next_expected_seq=session.next_expected_seq,
            active_rules_json=updated_rules,
        )

    def _drain_pending(self, session: SessionState) -> None:
        """Process all contiguous buffered events starting at session.next_expected_seq."""
        while session.next_expected_seq in session.pending:
            entry = session.pending.pop(session.next_expected_seq)
            self._process_and_store(
                session,
                entry.seq,
                entry.event,
                entry.ts_dt,
                entry.canonical_payload,
            )

    def _handle_session_start(
        self,
        event: dict[str, Any],
        ts_dt: datetime,
        canonical_payload: str,
    ) -> tuple[dict[str, Any], int]:
        sid = event["session_id"]
        with self._sessions_lock:
            existing = self._sessions.get(sid)
            if existing is not None:
                session = existing
            else:
                config = event["config"]
                ledger, account_ids = self._build_ledger_from_config(config)
                rules_dict = config["rules"]
                compile_ok = True
                try:
                    compiled_rules = compile_ruleset(rules_dict)
                except CompilationFailedError:
                    compile_ok = False
                    compiled_rules = self._empty_ruleset(rules_dict)

                session = SessionState(
                    session_id=sid,
                    account_ids=account_ids,
                    gap_timeout_ms=config["gap_timeout_ms"],
                    ledger=ledger,
                    ruleset=compiled_rules,
                    next_expected_seq=2,
                )
                status_code = 200 if compile_ok else 422
                response_body = ack_response() if compile_ok else {"error": "COMPILATION_FAILED"}
                session.completed[1] = CompletedEntry(
                    canonical_payload=canonical_payload,
                    status_code=status_code,
                    response_body=response_body,
                )
                if compile_ok:
                    session.history.append((1, int(ts_dt.timestamp()), event))
                    session.events_by_seq[1] = event

                self.store.save_session(
                    session_id=sid,
                    config=config,
                    active_rules_json=rules_dict if compile_ok else None,
                    next_expected_seq=2,
                )
                self.store.save_event_result(
                    session_id=sid,
                    seq=1,
                    canonical_payload=canonical_payload,
                    status_code=status_code,
                    response_body=response_body,
                    ts_sec=int(ts_dt.timestamp()),
                    event_dict=event,
                    include_in_history=compile_ok,
                    next_expected_seq=2,
                )
                self._sessions[sid] = session
                return response_body, status_code

        # Existing session: check duplicate or payload mismatch on seq=1
        with session.cond:
            entry = session.completed.get(1)
            if entry is not None:
                if entry.canonical_payload == canonical_payload:
                    return entry.response_body, entry.status_code
                raise PayloadMismatchError("Duplicate SESSION_START with different payload")
            raise StaleSeqError("seq 1 already passed")

    def handle_event(self, event: dict[str, Any]) -> tuple[dict[str, Any], int]:
        """Validate, order, execute, and respond to a single JSON event."""
        ts_dt = validate_event_schema(event)
        canonical_payload = canonicalize_payload(event)

        if event["type"] == "SESSION_START":
            return self._handle_session_start(event, ts_dt, canonical_payload)

        sid = event["session_id"]
        with self._sessions_lock:
            session = self._sessions.get(sid)
        if session is None:
            raise UnknownSessionError(f"Unknown session_id: {sid}")

        # Validate account IDs against session configuration (400 does not consume seq)
        validate_session_accounts(event, session.account_ids)

        seq = event["seq"]
        with session.cond:
            # 1. Duplicate / payload mismatch on completed seq
            if seq in session.completed:
                comp = session.completed[seq]
                if comp.canonical_payload == canonical_payload:
                    return comp.response_body, comp.status_code
                raise PayloadMismatchError(f"Payload mismatch for seq {seq}")

            # 2. Abandoned / stale seq
            if seq in session.skipped_seqs or seq < session.next_expected_seq:
                raise StaleSeqError(f"Stale seq {seq}; next expected is {session.next_expected_seq}")

            # 3. Duplicate / payload mismatch on currently pending seq
            if seq in session.pending:
                pend = session.pending[seq]
                if pend.canonical_payload != canonical_payload:
                    raise PayloadMismatchError(f"Payload mismatch for pending seq {seq}")
                while seq not in session.completed and seq not in session.skipped_seqs:
                    session.cond.wait(timeout=0.5)
                if seq in session.completed:
                    comp = session.completed[seq]
                    return comp.response_body, comp.status_code
                raise StaleSeqError(f"Stale seq {seq}")

            # 4. In-order arrival
            if seq == session.next_expected_seq:
                self._process_and_store(session, seq, event, ts_dt, canonical_payload)
                self._drain_pending(session)
                session.gap_started_at = None if not session.pending else time.monotonic()
                session.cond.notify_all()
                comp = session.completed[seq]
                return comp.response_body, comp.status_code

            # 5. Out-of-order arrival (seq > next_expected_seq)
            session.pending[seq] = PendingEntry(
                seq=seq,
                event=event,
                ts_dt=ts_dt,
                canonical_payload=canonical_payload,
            )
            if session.gap_started_at is None:
                session.gap_started_at = time.monotonic()

            timeout_sec = session.gap_timeout_ms / 1000.0
            while seq not in session.completed and seq not in session.skipped_seqs:
                if session.next_expected_seq in session.pending:
                    self._drain_pending(session)
                    session.gap_started_at = None if not session.pending else time.monotonic()
                    session.cond.notify_all()
                    continue

                if session.gap_started_at is None:
                    session.gap_started_at = time.monotonic()

                remaining = (session.gap_started_at + timeout_sec) - time.monotonic()
                if remaining <= 0:
                    skipped = session.next_expected_seq
                    session.skipped_seqs.add(skipped)
                    session.next_expected_seq += 1
                    self.store.save_skipped_seq(session.session_id, skipped, session.next_expected_seq)
                    session.gap_started_at = None
                    self._drain_pending(session)
                    if session.pending:
                        session.gap_started_at = time.monotonic()
                    session.cond.notify_all()
                    continue

                session.cond.wait(timeout=remaining)

            if seq in session.completed:
                comp = session.completed[seq]
                return comp.response_body, comp.status_code
            raise StaleSeqError(f"Stale seq {seq}")
