"""Strict request validation for Night Watch API."""

from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from typing import Any

from nightwatch.errors import (
    InvalidFieldError,
    MissingFieldError,
    UnknownAccountError,
    UnknownTypeError,
)

DHAKA_TZ = timezone(timedelta(hours=6))

TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\+06:00$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

VALID_EVENT_TYPES = frozenset(
    {
        "ANALYST_VERDICT",
        "BENEFICIARY_ADD",
        "BILL_PAY",
        "CARD_TXN",
        "DEVICE_CHANGE",
        "LOGIN",
        "MFS_CASHOUT",
        "PASSWORD_RESET",
        "REMITTANCE_IN",
        "RULES_UPDATE",
        "SALARY_CREDIT",
        "SESSION_END",
        "SESSION_START",
        "SIM_SWAP",
        "TRANSFER",
    }
)

MONEY_IN_TYPES = frozenset({"SALARY_CREDIT", "REMITTANCE_IN"})
MONEY_OUT_TYPES = frozenset({"TRANSFER", "MFS_CASHOUT", "CARD_TXN", "BILL_PAY"})
MONEY_EVENT_TYPES = MONEY_IN_TYPES | MONEY_OUT_TYPES

VALID_RAILS = frozenset({"NPSB", "BEFTN", "RTGS", "INTERNAL"})
VALID_ENTRY_MODES = frozenset({"ONLINE", "POS"})
VALID_VERDICTS = frozenset({"FRAUD", "LEGIT"})
VALID_SEGMENTS = frozenset(
    {"STUDENT", "SALARIED", "BUSINESS", "ELDERLY", "EXPAT_FAMILY", "GENERAL"}
)
VALID_AGE_BANDS = frozenset({"18-25", "26-35", "36-45", "46-59", "60+"})
VALID_DECISIONS = frozenset({"APPROVE", "HOLD", "DECLINE"})
VALID_REASONS = frozenset(
    {
        "ACCOUNT_TAKEOVER",
        "MULE_ACTIVITY",
        "SOCIAL_ENGINEERING_SCAM",
        "CARD_TESTING",
        "DORMANT_REACTIVATION",
        "NONE",
    }
)


def is_strict_int(value: Any) -> bool:
    """Return True if value is an int and NOT a bool."""
    return isinstance(value, int) and not isinstance(value, bool)


def parse_dhaka_timestamp(value: Any, field_name: str) -> datetime:
    """Validate YYYY-MM-DDTHH:MM:SS+06:00 and return aware datetime."""
    if not isinstance(value, str) or not TIMESTAMP_RE.match(value):
        raise InvalidFieldError(f"Invalid timestamp for {field_name}")
    try:
        dt = datetime.strptime(value[:19], "%Y-%m-%dT%H:%M:%S")
    except ValueError as exc:
        raise InvalidFieldError(f"Invalid calendar timestamp for {field_name}") from exc
    return dt.replace(tzinfo=DHAKA_TZ)


def parse_date_str(value: Any, field_name: str) -> date:
    """Validate YYYY-MM-DD date string."""
    if not isinstance(value, str) or not DATE_RE.match(value):
        raise InvalidFieldError(f"Invalid date for {field_name}")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise InvalidFieldError(f"Invalid calendar date for {field_name}") from exc


def _require_key(obj: dict[str, Any], key: str, path: str = "") -> Any:
    full = f"{path}.{key}" if path else key
    if key not in obj or obj[key] is None:
        raise MissingFieldError(f"Missing or null field: {full}")
    return obj[key]


def _require_str(obj: dict[str, Any], key: str, path: str = "", non_empty: bool = False) -> str:
    val = _require_key(obj, key, path)
    if not isinstance(val, str):
        raise InvalidFieldError(f"Expected string for {path}.{key}" if path else key)
    if non_empty and not val:
        raise InvalidFieldError(f"Empty string not allowed for {path}.{key}" if path else key)
    return val


def _require_int(
    obj: dict[str, Any],
    key: str,
    path: str = "",
    min_val: int | None = None,
) -> int:
    val = _require_key(obj, key, path)
    if not is_strict_int(val):
        raise InvalidFieldError(f"Expected integer for {path}.{key}" if path else key)
    if min_val is not None and val < min_val:
        raise InvalidFieldError(f"Integer {path}.{key} below minimum {min_val}")
    return val


def _require_enum(obj: dict[str, Any], key: str, allowed: frozenset[str], path: str = "") -> str:
    val = _require_str(obj, key, path)
    if val not in allowed:
        raise InvalidFieldError(f"Invalid enum value for {path}.{key}: {val}")
    return val


def _require_dict(obj: dict[str, Any], key: str, path: str = "") -> dict[str, Any]:
    val = _require_key(obj, key, path)
    if not isinstance(val, dict):
        raise InvalidFieldError(f"Expected object for {path}.{key}" if path else key)
    return val


def _validate_customer(event: dict[str, Any]) -> None:
    cust = _require_dict(event, "customer")
    _require_str(cust, "id", "customer", non_empty=True)
    _require_enum(cust, "segment", VALID_SEGMENTS, "customer")
    _require_enum(cust, "age_band", VALID_AGE_BANDS, "customer")
    _require_int(cust, "account_age_days", "customer", min_val=0)
    _require_int(cust, "last_active_days", "customer", min_val=0)
    _require_int(cust, "avg_monthly_out", "customer", min_val=0)
    _require_str(cust, "home_geo", "customer")


def _validate_counterparty(event: dict[str, Any]) -> None:
    cp = _require_dict(event, "counterparty")
    _require_str(cp, "account_id", "counterparty", non_empty=True)
    _require_str(cp, "bank", "counterparty")
    _require_str(cp, "name", "counterparty")
    if "first_seen" not in cp:
        raise MissingFieldError("Missing field: counterparty.first_seen")
    first_seen = cp["first_seen"]
    if first_seen is not None:
        parse_date_str(first_seen, "counterparty.first_seen")


def _validate_beneficiary(event: dict[str, Any]) -> None:
    ben = _require_dict(event, "beneficiary")
    _require_str(ben, "account_id", "beneficiary", non_empty=True)
    _require_str(ben, "bank", "beneficiary")
    _require_str(ben, "name", "beneficiary")


def _validate_merchant(event: dict[str, Any]) -> None:
    m = _require_dict(event, "merchant")
    _require_str(m, "id", "merchant", non_empty=True)
    _require_str(m, "category", "merchant")
    _require_str(m, "country", "merchant")


def _validate_optional_memo(event: dict[str, Any]) -> None:
    if "memo" in event and event["memo"] is not None:
        if not isinstance(event["memo"], str):
            raise InvalidFieldError("Expected string or null for memo")


def _validate_ruleset_structure(rules_obj: dict[str, Any], path: str = "rules") -> None:
    _require_str(rules_obj, "version", path)
    default_obj = _require_dict(rules_obj, "default", path)
    _require_enum(default_obj, "decision", VALID_DECISIONS, f"{path}.default")
    _require_enum(default_obj, "reason", VALID_REASONS, f"{path}.default")
    rules_list = _require_key(rules_obj, "rules", path)
    if not isinstance(rules_list, list):
        raise InvalidFieldError(f"Expected array for {path}.rules")
    for idx, rule in enumerate(rules_list):
        rpath = f"{path}.rules[{idx}]"
        if not isinstance(rule, dict):
            raise InvalidFieldError(f"Expected object for {rpath}")
        _require_str(rule, "id", rpath, non_empty=True)
        _require_int(rule, "priority", rpath)
        enabled = _require_key(rule, "enabled", rpath)
        if not isinstance(enabled, bool):
            raise InvalidFieldError(f"Expected boolean for {rpath}.enabled")
        _require_str(rule, "text", rpath)


def _validate_config(event: dict[str, Any]) -> None:
    cfg = _require_dict(event, "config")
    night_start = _require_key(cfg, "night_start", "config")
    parse_dhaka_timestamp(night_start, "config.night_start")
    night_end = _require_key(cfg, "night_end", "config")
    parse_dhaka_timestamp(night_end, "config.night_end")
    _require_int(cfg, "hold_capacity_per_hour", "config", min_val=0)
    _require_int(cfg, "gap_timeout_ms", "config", min_val=0)
    accounts = _require_key(cfg, "accounts", "config")
    if not isinstance(accounts, list):
        raise InvalidFieldError("Expected array for config.accounts")
    for idx, acc in enumerate(accounts):
        apath = f"config.accounts[{idx}]"
        if not isinstance(acc, dict):
            raise InvalidFieldError(f"Expected object for {apath}")
        _require_str(acc, "account_id", apath, non_empty=True)
        _require_str(acc, "customer_id", apath, non_empty=True)
        _require_int(acc, "balance", apath, min_val=0)
    rules_obj = _require_dict(cfg, "rules", "config")
    _validate_ruleset_structure(rules_obj, "config.rules")


def validate_event_schema(event: dict[str, Any]) -> datetime:
    """Validate envelope and event-specific fields. Returns parsed ts datetime.

    Raises ApiError (400) if any validation fails.
    """
    _require_str(event, "session_id", non_empty=True)
    seq = _require_int(event, "seq", min_val=1)
    event_type = _require_str(event, "type")
    if event_type not in VALID_EVENT_TYPES:
        raise UnknownTypeError(f"Unknown event type: {event_type}")

    ts_raw = _require_key(event, "ts")
    ts_dt = parse_dhaka_timestamp(ts_raw, "ts")
    received_raw = _require_key(event, "received_at")
    parse_dhaka_timestamp(received_raw, "received_at")

    if event_type == "SESSION_START":
        if seq != 1:
            raise InvalidFieldError("SESSION_START must have seq == 1")
        _validate_config(event)
    elif event_type == "SESSION_END":
        pass
    elif event_type == "RULES_UPDATE":
        rules_obj = _require_dict(event, "rules")
        _validate_ruleset_structure(rules_obj, "rules")
    elif event_type == "ANALYST_VERDICT":
        _require_int(event, "ref_seq", min_val=1)
        _require_enum(event, "verdict", VALID_VERDICTS)
    elif event_type == "BENEFICIARY_ADD":
        _validate_customer(event)
        _validate_beneficiary(event)
    elif event_type == "BILL_PAY":
        _validate_customer(event)
        _require_str(event, "account_id", non_empty=True)
        _require_int(event, "amount", min_val=1)
        _require_str(event, "biller_category")
    elif event_type == "CARD_TXN":
        _validate_customer(event)
        _require_str(event, "account_id", non_empty=True)
        _require_int(event, "amount", min_val=1)
        _require_str(event, "card_id", non_empty=True)
        _validate_merchant(event)
        _require_enum(event, "entry_mode", VALID_ENTRY_MODES)
    elif event_type == "DEVICE_CHANGE":
        _validate_customer(event)
        _require_str(event, "old_device_id", non_empty=True)
        _require_str(event, "new_device_id", non_empty=True)
    elif event_type == "LOGIN":
        _validate_customer(event)
        _require_str(event, "device_id", non_empty=True)
        _require_str(event, "geo")
        success = _require_key(event, "success")
        if not isinstance(success, bool):
            raise InvalidFieldError("Expected boolean for success")
    elif event_type == "MFS_CASHOUT":
        _validate_customer(event)
        _require_str(event, "account_id", non_empty=True)
        _require_int(event, "amount", min_val=1)
        _require_str(event, "agent_id", non_empty=True)
        _require_str(event, "geo")
        _validate_optional_memo(event)
    elif event_type == "PASSWORD_RESET":
        _validate_customer(event)
        _require_str(event, "device_id", non_empty=True)
        _require_str(event, "method")
    elif event_type == "REMITTANCE_IN":
        _validate_customer(event)
        _require_str(event, "account_id", non_empty=True)
        _require_int(event, "amount", min_val=1)
        _require_str(event, "source_country")
    elif event_type == "SALARY_CREDIT":
        _validate_customer(event)
        _require_str(event, "account_id", non_empty=True)
        _require_int(event, "amount", min_val=1)
        _require_str(event, "source")
    elif event_type == "SIM_SWAP":
        _validate_customer(event)
    elif event_type == "TRANSFER":
        _validate_customer(event)
        _require_str(event, "account_id", non_empty=True)
        _require_int(event, "amount", min_val=1)
        _require_enum(event, "rail", VALID_RAILS)
        _require_str(event, "device_id", non_empty=True)
        _require_str(event, "geo")
        _validate_counterparty(event)
        _validate_optional_memo(event)

    return ts_dt


def validate_session_accounts(event: dict[str, Any], account_ids: set[str]) -> None:
    """Validate account_id and INTERNAL transfer counterparty.account_id against session accounts."""
    event_type = event["type"]
    if event_type in MONEY_EVENT_TYPES:
        acc_id = event["account_id"]
        if acc_id not in account_ids:
            raise UnknownAccountError(f"Unknown account_id: {acc_id}")
        if event_type == "TRANSFER" and event["rail"] == "INTERNAL":
            cp_acc = event["counterparty"]["account_id"]
            if cp_acc not in account_ids:
                raise UnknownAccountError(f"Unknown INTERNAL counterparty account_id: {cp_acc}")
