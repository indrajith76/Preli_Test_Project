"""Strict rule operators implementing Night Watch Rule Language §1.4."""

from __future__ import annotations

import unicodedata
from typing import Any


def is_strict_int(value: Any) -> bool:
    """Return True if value is an integer and not a boolean."""
    return isinstance(value, int) and not isinstance(value, bool)


def _json_type_tag(value: Any) -> str | None:
    if value is None:
        return None
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, str):
        return "str"
    return None


def _strict_equal(a: Any, b: Any) -> bool:
    tag_a = _json_type_tag(a)
    tag_b = _json_type_tag(b)
    if tag_a is None or tag_a != tag_b:
        return False
    return a == b


def eval_operator(fact_value: Any, op: str, target_value: Any) -> bool:
    """Evaluate a leaf operator against a fact value with strict JSON type semantics."""
    if op == "is_missing":
        return fact_value is None

    if fact_value is None:
        return False

    if op == "eq":
        return _strict_equal(fact_value, target_value)

    if op == "neq":
        tag_a = _json_type_tag(fact_value)
        tag_b = _json_type_tag(target_value)
        if tag_a is None or tag_a != tag_b:
            return False
        return fact_value != target_value

    if op in ("gt", "gte", "lt", "lte"):
        if not (is_strict_int(fact_value) and is_strict_int(target_value)):
            return False
        if op == "gt":
            return fact_value > target_value
        if op == "gte":
            return fact_value >= target_value
        if op == "lt":
            return fact_value < target_value
        return fact_value <= target_value

    if op == "in":
        if not isinstance(target_value, list):
            return False
        if _json_type_tag(fact_value) is None:
            return False
        return any(_strict_equal(fact_value, item) for item in target_value)

    if op == "not_in":
        if not isinstance(target_value, list):
            return False
        if _json_type_tag(fact_value) is None:
            return False
        return not any(_strict_equal(fact_value, item) for item in target_value)

    if op == "contains_any":
        if not isinstance(fact_value, str) or not isinstance(target_value, list):
            return False
        if not target_value:
            return False
        fact_norm = unicodedata.normalize("NFC", fact_value).lower()
        for item in target_value:
            if isinstance(item, str):
                item_norm = unicodedata.normalize("NFC", item).lower()
                if item_norm in fact_norm:
                    return True
        return False

    return False
