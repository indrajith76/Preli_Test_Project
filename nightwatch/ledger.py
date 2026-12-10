"""Account ledger, holds, freezes, and confirmed fraud payee tracking."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any


@dataclass
class AccountState:
    account_id: str
    customer_id: str
    balance: int
    frozen: bool = False


@dataclass
class HoldRecord:
    seq: int
    account_id: str
    amount: int
    is_internal_transfer: bool = False
    receiver_account_id: str | None = None
    status: str = "OPEN"  # OPEN | RELEASED | CAPTURED


@dataclass
class NightLedger:
    """Financial state for a single night (session)."""

    hold_capacity_per_hour: int
    accounts: dict[str, AccountState] = field(default_factory=dict)
    holds: dict[int, HoldRecord] = field(default_factory=dict)
    hour_hold_counts: dict[tuple[int, int, int, int], int] = field(default_factory=dict)
    confirmed_fraud_payees: set[str] = field(default_factory=set)

    def get_account(self, account_id: str) -> AccountState:
        return self.accounts[account_id]

    def _hour_key(self, ts_dt: datetime) -> tuple[int, int, int, int]:
        return (ts_dt.year, ts_dt.month, ts_dt.day, ts_dt.hour)

    def has_hold_capacity(self, ts_dt: datetime) -> bool:
        used = self.hour_hold_counts.get(self._hour_key(ts_dt), 0)
        return used < self.hold_capacity_per_hour

    def consume_hold_capacity(self, ts_dt: datetime) -> None:
        key = self._hour_key(ts_dt)
        self.hour_hold_counts[key] = self.hour_hold_counts.get(key, 0) + 1

    def create_hold(
        self,
        seq: int,
        account_id: str,
        amount: int,
        is_internal: bool = False,
        receiver_account_id: str | None = None,
    ) -> None:
        self.holds[seq] = HoldRecord(
            seq=seq,
            account_id=account_id,
            amount=amount,
            is_internal_transfer=is_internal,
            receiver_account_id=receiver_account_id,
            status="OPEN",
        )

    def apply_analyst_verdict(
        self,
        ref_seq: int,
        verdict: str,
        referenced_event: dict[str, Any] | None,
    ) -> None:
        """Process ANALYST_VERDICT according to Problem Statement §10.4."""
        # 1. Financial effect only if ref_seq is an OPEN hold
        hold = self.holds.get(ref_seq)
        if hold is not None and hold.status == "OPEN":
            if verdict == "FRAUD":
                self.accounts[hold.account_id].balance += hold.amount
                hold.status = "RELEASED"
            elif verdict == "LEGIT":
                if hold.is_internal_transfer and hold.receiver_account_id is not None:
                    self.accounts[hold.receiver_account_id].balance += hold.amount
                hold.status = "CAPTURED"

        # 2. Confirmed fraudster tracking on TRANSFER regardless of original decision
        if verdict == "FRAUD" and referenced_event is not None:
            if referenced_event.get("type") == "TRANSFER":
                cp = referenced_event.get("counterparty") or {}
                cp_acc = cp.get("account_id")
                if isinstance(cp_acc, str) and cp_acc:
                    self.confirmed_fraud_payees.add(cp_acc)
