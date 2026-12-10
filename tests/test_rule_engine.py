"""Unit tests for rule operators, compiler, and evaluator."""

from __future__ import annotations

import pytest

from nightwatch.errors import CompilationFailedError
from nightwatch.rule_engine.compiler import compile_rule, compile_ruleset
from nightwatch.rule_engine.evaluator import evaluate_ruleset
from nightwatch.rule_engine.operators import eval_operator


def test_operators_strict_semantics() -> None:
    # Missing/null makes everything false except is_missing
    assert eval_operator(None, "is_missing", None) is True
    assert eval_operator("", "is_missing", None) is False
    for op, val in [
        ("eq", 1),
        ("neq", 1),
        ("gt", 0),
        ("gte", 0),
        ("lt", 10),
        ("lte", 10),
        ("in", [1, 2]),
        ("not_in", [1, 2]),
        ("not_in", []),
        ("contains_any", ["a"]),
    ]:
        assert eval_operator(None, op, val) is False, f"Failed for {op}"

    # Strict types: bool is not int
    assert eval_operator(True, "eq", 1) is False
    assert eval_operator(True, "neq", 1) is False
    assert eval_operator(True, "gt", 0) is False
    assert eval_operator(True, "in", [1]) is False
    assert eval_operator(True, "not_in", [1]) is True

    # String exactness (case sensitive, no trimming)
    assert eval_operator("Dhaka", "eq", "Dhaka") is True
    assert eval_operator("Dhaka", "eq", "dhaka") is False
    assert eval_operator("Dhaka ", "eq", "Dhaka") is False

    # Empty array in / not_in
    assert eval_operator("BD", "in", []) is False
    assert eval_operator("BD", "not_in", []) is True

    # contains_any: Unicode NFC + lowercase + empty string
    assert eval_operator("নগদ Cash Bonus", "contains_any", ["CASH"]) is True
    assert eval_operator("anything", "contains_any", [""]) is True
    assert eval_operator("", "contains_any", [""]) is True
    assert eval_operator("abc", "contains_any", []) is False
    assert eval_operator(123, "contains_any", ["1"]) is False


def test_compiler_all_constructs_and_sentence_structures() -> None:
    # Outcome first, two sentences, colon list, either/or, contains_any with Bangla & spaces
    r1 = compile_rule(
        {
            "id": "R-1",
            "priority": 10,
            "enabled": True,
            "text": (
                'Decline it as mule activity and freeze the account when three things come together: '
                'the payee is none of these: "BD-1", "BD-2", '
                'the memo contains any of these, ignoring case: "cash ", "নগদ", '
                'and either the amount is at least 20000 Taka or the number of different sender accounts '
                'sending to this payee in the 30 minutes before this event (including this one) is 3 or more. '
                "Once that matches, don't check any further rules."
            ),
        }
    )
    assert r1.decision == "DECLINE"
    assert r1.reason == "MULE_ACTIVITY"
    assert r1.freeze is True
    assert r1.stop is True
    assert "f.cp_senders_30m" in r1.referenced_reportable_facts

    # Outcome last, not + both, empty list, age band 60+
    r2 = compile_rule(
        {
            "id": "R-2",
            "priority": 20,
            "enabled": True,
            "text": (
                "If it is not the case that both the customer is aged 60 or more and "
                "the event's geo is the customer's home geo, and the rail is one of an empty list of values, "
                "which is never true, then hold it for the analysts as a social engineering scam, "
                "and keep checking the rest."
            ),
        }
    )
    assert r2.decision == "HOLD"
    assert r2.reason == "SOCIAL_ENGINEERING_SCAM"
    assert r2.freeze is False
    assert r2.stop is False
    assert "txn.geo_is_home" in r2.referenced_reportable_facts

    # Unsupported metric treated as missing fact, NOT 422
    r3 = compile_rule(
        {
            "id": "R-3",
            "priority": 30,
            "enabled": True,
            "text": (
                "If the risk score is 80 or more, then decline it as card testing, "
                "and keep checking the rest."
            ),
        }
    )
    assert r3.when["fact"].startswith("unknown.")
    assert r3.referenced_reportable_facts == frozenset()

    # Invalid syntax raises CompilationFailedError
    with pytest.raises(CompilationFailedError):
        compile_rule(
            {
                "id": "R-BAD",
                "priority": 1,
                "enabled": True,
                "text": "This is completely invalid rule gibberish.",
            }
        )


def test_ruleset_priority_tiebreak_disabled_and_stop() -> None:
    rs = compile_ruleset(
        {
            "version": "V1",
            "default": {"decision": "APPROVE", "reason": "NONE"},
            "rules": [
                {
                    "id": "R-B",
                    "priority": 10,
                    "enabled": True,
                    "text": "If the amount is at least 100, hold it as card testing, and keep checking the rest.",
                },
                {
                    "id": "R-A",
                    "priority": 10,
                    "enabled": True,
                    "text": "If the amount is at least 100, decline it as account takeover, and don't check any further rules.",
                },
                {
                    "id": "R-DIS",
                    "priority": 1,
                    "enabled": False,
                    "text": "If the customer's SIM was swapped 60 minutes ago or less, approve it with no fraud reason, and don't check any further rules.",
                },
            ],
        }
    )
    # Disabled rule's fact must NOT be in enabled_reportable_facts
    assert "f.mins_since_sim_swap" not in rs.enabled_reportable_facts
    # R-A sorts before R-B on tie priority 10, and has stop=True
    res = evaluate_ruleset(rs, {"event.amount": 500})
    assert res.decision == "DECLINE"
    assert res.matched_rules == ["R-A"]
    assert res.reason_codes == ["ACCOUNT_TAKEOVER"]
