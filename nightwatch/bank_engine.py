"""Banking decision pipeline implementing Problem Statement §10.2."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from nightwatch.features.fact_resolver import build_facts_for_event
from nightwatch.ledger import NightLedger
from nightwatch.rule_engine.compiler import CompiledRuleset
from nightwatch.rule_engine.evaluator import evaluate_ruleset
from nightwatch.validation import MONEY_IN_TYPES, MONEY_OUT_TYPES


def ack_response() -> dict[str, Any]:
    """Standard response for all non-money events."""
    return {
        "decision": "ACK",
        "reason_codes": ["NONE"],
        "matched_rules": [],
        "actions": [],
    }


def _build_explanation(
    decision: str,
    reason_codes: list[str],
    matched_rules: list[str],
    facts: dict[str, Any] | None = None,
    system_note: str | None = None,
) -> str:
    if system_note:
        return system_note
    reasons_str = ", ".join(reason_codes)
    if matched_rules:
        rules_str = ", ".join(matched_rules)
        base = f"{decision} by {rules_str} ({reasons_str})"
    else:
        base = f"{decision} by default ({reasons_str})"
    if facts:
        parts = [
            f"{k}={'null' if v is None else ('true' if v is True else ('false' if v is False else v))}"
            for k, v in facts.items()
        ]
        return f"{base}; facts: {', '.join(parts)}."
    return f"{base}."


def process_money_event(
    event: dict[str, Any],
    ts_dt: datetime,
    ledger: NightLedger,
    ruleset: CompiledRuleset,
    history: list[tuple[int, int, dict[str, Any]]],
) -> dict[str, Any]:
    """Run the 7-step banking decision pipeline for a valid money event."""
    etype = event["type"]
    account_id = event["account_id"]
    amount = event["amount"]
    account = ledger.get_account(account_id)

    # Step 1: Money coming in (allowed even into a frozen account)
    if etype in MONEY_IN_TYPES:
        account.balance += amount
        return {
            "decision": "APPROVE",
            "reason_codes": ["NONE"],
            "matched_rules": [],
            "actions": [],
            "balance_after": account.balance,
            "explanation": f"APPROVE incoming {etype} of {amount} Taka.",
        }

    # Money-out events (TRANSFER, MFS_CASHOUT, CARD_TXN, BILL_PAY)
    assert etype in MONEY_OUT_TYPES

    # Step 2: Frozen account
    if account.frozen:
        return {
            "decision": "DECLINE",
            "reason_codes": ["ACCOUNT_FROZEN"],
            "matched_rules": [],
            "actions": [],
            "balance_after": account.balance,
            "explanation": f"DECLINE because account {account_id} is frozen.",
        }

    # Step 3: Insufficient funds
    if account.balance < amount:
        return {
            "decision": "DECLINE",
            "reason_codes": ["INSUFFICIENT_FUNDS"],
            "matched_rules": [],
            "actions": [],
            "balance_after": account.balance,
            "explanation": (
                f"DECLINE because available balance {account.balance} "
                f"is lower than amount {amount}."
            ),
        }

    # Step 4: Rule engine
    eval_lookup, response_facts = build_facts_for_event(
        event=event,
        ts_dt=ts_dt,
        available_balance=account.balance,
        confirmed_fraud_payees=ledger.confirmed_fraud_payees,
        history=history,
        reportable_facts_needed=ruleset.enabled_reportable_facts,
    )
    eval_result = evaluate_ruleset(ruleset, eval_lookup)

    decision = eval_result.decision
    reason_codes = list(eval_result.reason_codes)
    matched_rules = list(eval_result.matched_rules)
    freeze = eval_result.freeze

    # Step 5: Hold capacity
    if decision == "HOLD":
        if ledger.has_hold_capacity(ts_dt):
            ledger.consume_hold_capacity(ts_dt)
        else:
            decision = "APPROVE"
            reason_codes = ["HOLD_CAPACITY_EXCEEDED"]

    # Step 6: Freeze
    actions: list[dict[str, str]] = []
    if decision == "DECLINE" and freeze:
        actions = [{"type": "FREEZE", "account_id": account_id}]
        account.frozen = True

    # Step 7: Apply financial effect
    is_internal_transfer = etype == "TRANSFER" and event["rail"] == "INTERNAL"
    receiver_id = event["counterparty"]["account_id"] if is_internal_transfer else None

    if decision == "APPROVE":
        account.balance -= amount
        if is_internal_transfer and receiver_id is not None:
            ledger.get_account(receiver_id).balance += amount
    elif decision == "HOLD":
        account.balance -= amount
        ledger.create_hold(
            seq=event["seq"],
            account_id=account_id,
            amount=amount,
            is_internal=is_internal_transfer,
            receiver_account_id=receiver_id,
        )
    # DECLINE: no balance effect

    explanation = _build_explanation(
        decision=decision,
        reason_codes=reason_codes,
        matched_rules=matched_rules,
        facts=response_facts,
    )

    return {
        "decision": decision,
        "reason_codes": reason_codes,
        "matched_rules": matched_rules,
        "actions": actions,
        "balance_after": account.balance,
        "facts": response_facts,
        "explanation": explanation,
    }
