"""Unified fact resolver for event.* fields, built-ins, and historical features."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from nightwatch.features.builtins import compute_builtin_facts
from nightwatch.features.historical_features import compute_feature
from nightwatch.rule_engine.keyword_registry import (
    BUILTIN_FACT_KEYWORDS,
    EVENT_FIELD_KEYWORDS,
    FEATURE_KEYWORDS,
)


def resolve_event_field(event: dict[str, Any], keyword: str) -> Any:
    """Resolve an `event.<path>` keyword via dotted lookup."""
    if not keyword.startswith("event."):
        return None
    parts = keyword[6:].split(".")
    cur: Any = event
    for part in parts:
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
        if cur is None:
            return None
    return cur


def build_facts_for_event(
    event: dict[str, Any],
    ts_dt: datetime,
    available_balance: int | None,
    confirmed_fraud_payees: set[str],
    history: list[tuple[int, int, dict[str, Any]]],
    reportable_facts_needed: frozenset[str],
    all_event_fields_needed: set[str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Compute facts needed for rule evaluation and the response `facts` object.

    Returns:
        (eval_lookup, response_facts)
        - eval_lookup contains event.* fields + all reportable facts needed by rules.
        - response_facts contains ONLY the built-in facts and f.* features referenced
          by enabled rules of the live ruleset (with None -> JSON null for missing).
    """
    builtins = compute_builtin_facts(
        event=event,
        ts_dt=ts_dt,
        available_balance=available_balance,
        confirmed_fraud_payees=confirmed_fraud_payees,
        history=history,
    )
    ts_sec = int(ts_dt.timestamp())

    response_facts: dict[str, Any] = {}
    eval_lookup: dict[str, Any] = {}

    # Populate all event fields that rules might reference
    fields_to_populate = all_event_fields_needed or EVENT_FIELD_KEYWORDS
    for ek in fields_to_populate:
        if ek in EVENT_FIELD_KEYWORDS:
            eval_lookup[ek] = resolve_event_field(event, ek)

    # Populate reportable facts (built-ins + features) referenced by enabled rules
    for name in reportable_facts_needed:
        if name in BUILTIN_FACT_KEYWORDS:
            val = builtins.get(name)
            eval_lookup[name] = val
            response_facts[name] = val
        elif name in FEATURE_KEYWORDS:
            val = compute_feature(name, event, ts_sec, history)
            eval_lookup[name] = val
            response_facts[name] = val

    return eval_lookup, response_facts
