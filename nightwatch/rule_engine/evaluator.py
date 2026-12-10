"""Rule AST evaluator and conflict-resolution logic."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from nightwatch.rule_engine.compiler import CompiledRule, CompiledRuleset
from nightwatch.rule_engine.operators import eval_operator


def eval_condition(node: dict[str, Any], facts_lookup: dict[str, Any]) -> bool:
    """Recursively evaluate a compiled condition AST node. Always returns bool."""
    if "fact" in node:
        fact_name = node["fact"]
        fact_value = facts_lookup.get(fact_name)
        return eval_operator(fact_value, node["op"], node.get("value"))
    if "all" in node:
        return all(eval_condition(child, facts_lookup) for child in node["all"])
    if "any" in node:
        return any(eval_condition(child, facts_lookup) for child in node["any"])
    if "not" in node:
        return not eval_condition(node["not"], facts_lookup)
    return False


@dataclass(frozen=True)
class RuleEvalResult:
    decision: str
    reason_codes: list[str]
    matched_rules: list[str]
    freeze: bool


_DECISION_SEVERITY = {
    "APPROVE": 0,
    "HOLD": 1,
    "DECLINE": 2,
}


def resolve_matched_rules(
    matched: list[CompiledRule],
    default_decision: str,
    default_reason: str,
) -> RuleEvalResult:
    """Resolve final decision, reason_codes, matched_rules, and freeze from matched rules.

    Isolated per specification guidance:
    - If no rule matched, returns the ruleset default.
    - If multiple rules matched (because earlier ones had stop=False):
      * Decision follows strictest severity: DECLINE > HOLD > APPROVE.
      * matched_rules preserves evaluation order.
      * reason_codes preserves distinct non-NONE reasons in evaluation order
        (or ["NONE"] if only NONE reasons matched).
      * freeze is True iff final decision is DECLINE and any matched DECLINE rule
        has freeze=True (Problem Statement §10.2 step 6).
    """
    if not matched:
        return RuleEvalResult(
            decision=default_decision,
            reason_codes=[default_reason],
            matched_rules=[],
            freeze=False,
        )

    final_decision = max(matched, key=lambda r: _DECISION_SEVERITY[r.decision]).decision
    matched_ids = [r.id for r in matched]

    reasons: list[str] = []
    seen_reasons: set[str] = set()
    for r in matched:
        if r.reason != "NONE" and r.reason not in seen_reasons:
            seen_reasons.add(r.reason)
            reasons.append(r.reason)
    if not reasons:
        reasons = ["NONE"]

    should_freeze = (
        final_decision == "DECLINE"
        and any(r.decision == "DECLINE" and r.freeze for r in matched)
    )

    return RuleEvalResult(
        decision=final_decision,
        reason_codes=reasons,
        matched_rules=matched_ids,
        freeze=should_freeze,
    )


def evaluate_ruleset(
    ruleset: CompiledRuleset,
    facts_lookup: dict[str, Any],
) -> RuleEvalResult:
    """Evaluate all enabled rules in priority/id order and resolve the outcome."""
    matched: list[CompiledRule] = []
    for rule in ruleset.rules:
        if not rule.enabled:
            continue
        if eval_condition(rule.when, facts_lookup):
            matched.append(rule)
            if rule.stop:
                break

    return resolve_matched_rules(
        matched,
        ruleset.default_decision,
        ruleset.default_reason,
    )
