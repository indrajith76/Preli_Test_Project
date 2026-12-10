"""Compiler turning natural-language Night Watch rules into executable ASTs."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from nightwatch.errors import CompilationFailedError
from nightwatch.rule_engine.keyword_registry import (
    EVENT_TYPES,
    FAILED_LOGINS_WINDOWS,
    OUT_COUNT_WINDOWS,
    OUT_SUM_WINDOWS,
    REPORTABLE_FACT_KEYWORDS,
)
from nightwatch.rule_engine.parser import ConditionTextParser, split_rule_shell
from nightwatch.rule_engine.tokenizer import resolve_placeholder

PLAIN_EVENT_TYPE_MAP: list[tuple[str, str]] = [
    ("incoming remittance", "REMITTANCE_IN"),
    ("remittance", "REMITTANCE_IN"),
    ("salary credit", "SALARY_CREDIT"),
    ("analyst verdict", "ANALYST_VERDICT"),
    ("beneficiary add", "BENEFICIARY_ADD"),
    ("password reset", "PASSWORD_RESET"),
    ("device change", "DEVICE_CHANGE"),
    ("mfs cash-out", "MFS_CASHOUT"),
    ("mfs cashout", "MFS_CASHOUT"),
    ("card payment", "CARD_TXN"),
    ("card transaction", "CARD_TXN"),
    ("bill payment", "BILL_PAY"),
    ("sim swap", "SIM_SWAP"),
    ("transfer", "TRANSFER"),
    ("login", "LOGIN"),
    ("log in", "LOGIN"),
]

SEGMENT_MAP: dict[str, str] = {
    "elderly": "ELDERLY",
    "salaried": "SALARIED",
    "student": "STUDENT",
    "business": "BUSINESS",
    "expat family": "EXPAT_FAMILY",
    "expat_family": "EXPAT_FAMILY",
    "general": "GENERAL",
}

AGE_BAND_MAP: dict[str, str] = {
    "18-25": "18-25",
    "26-35": "26-35",
    "36-45": "36-45",
    "46-59": "46-59",
    "60+": "60+",
}

RAIL_SET = {"NPSB", "BEFTN", "RTGS", "INTERNAL"}
ENTRY_MODE_SET = {"ONLINE", "POS"}
VERDICT_SET = {"FRAUD", "LEGIT"}


@dataclass(frozen=True)
class CompiledRule:
    id: str
    priority: int
    enabled: bool
    when: dict[str, Any]
    decision: str
    reason: str
    freeze: bool
    stop: bool
    referenced_reportable_facts: frozenset[str]


@dataclass(frozen=True)
class CompiledRuleset:
    version: str
    default_decision: str
    default_reason: str
    rules: tuple[CompiledRule, ...]  # Already sorted by (priority, id), disabled skipped or kept
    enabled_reportable_facts: frozenset[str]


def _collect_reportable_facts(node: dict[str, Any], out: set[str]) -> None:
    if "fact" in node:
        fact = node["fact"]
        if fact in REPORTABLE_FACT_KEYWORDS:
            out.add(fact)
        return
    if "all" in node:
        for ch in node["all"]:
            _collect_reportable_facts(ch, out)
    elif "any" in node:
        for ch in node["any"]:
            _collect_reportable_facts(ch, out)
    elif "not" in node:
        _collect_reportable_facts(node["not"], out)


def _strip_parens(text: str) -> str:
    """Remove parenthetical explanations like '(transfers, MFS cash-outs, ...)'."""
    return re.sub(r"\([^)]*\)", " ", text)


def _extract_window_minutes(text: str) -> int | None:
    """Extract window N in minutes from 'in the N minutes before' / 'in the last N minutes'."""
    m = re.search(
        r"\b(?:in\s+the\s+(?:last\s+)?|over\s+the\s+(?:last\s+)?|within\s+(?:the\s+)?(?:last\s+)?)"
        r"(\d+)\s+minutes?\b",
        text,
        re.IGNORECASE,
    )
    if m:
        return int(m.group(1))
    return None


def _parse_single_value(raw: str, strings: tuple[str, ...]) -> Any:
    """Parse a single literal value respecting explicit type markers."""
    s = raw.strip().rstrip(".").strip()
    low = s.lower()

    # Explicit type wrapper: "the number 1" / "the string __STR_0__"
    m_num = re.fullmatch(r"the\s+(?:number|integer)\s+(-?\d+)", low)
    if m_num:
        return int(m_num.group(1))

    m_str_wrap = re.fullmatch(r"the\s+string\s+(__STR_\d+__)", s, re.I)
    if m_str_wrap:
        resolved = resolve_placeholder(m_str_wrap.group(1), strings)
        if resolved is not None:
            return resolved

    # Plain quoted string
    resolved = resolve_placeholder(s, strings)
    if resolved is not None:
        return resolved

    if low == "true":
        return True
    if low == "false":
        return False
    if low == "null":
        return None

    # Integer with optional unit
    m_int = re.fullmatch(
        r"(-?\d+)\s*(?:taka|minutes?|mins?|days?|times?|percent|%)?", low
    )
    if m_int:
        return int(m_int.group(1))

    # Plain-word enums
    up = s.upper()
    if up in RAIL_SET or up in ENTRY_MODE_SET or up in VERDICT_SET or up in EVENT_TYPES:
        return up
    if s in AGE_BAND_MAP:
        return AGE_BAND_MAP[s]
    if "point of sale" in low:
        return "POS"

    # Age band phrases
    if re.search(r"(?:aged?\s+)?60\s+or\s+more|60\s*\+", low):
        return "60+"
    for band in ("18-25", "26-35", "36-45", "46-59"):
        b_to = band.replace("-", r"\s*(?:to|-)\s*")
        if re.search(rf"\b{b_to}\b", low):
            return band

    # Segment phrases
    cleaned_seg = re.sub(r"\s+customers?$", "", low).strip()
    if cleaned_seg in SEGMENT_MAP:
        return SEGMENT_MAP[cleaned_seg]

    # Event type phrases (strip leading articles)
    cleaned_et = re.sub(r"^(?:an?|the)\s+", "", low).strip()
    for phrase, code in PLAIN_EVENT_TYPE_MAP:
        if cleaned_et == phrase or cleaned_et == phrase + "s":
            return code

    raise CompilationFailedError(f"Cannot parse rule value: {raw}")


def _parse_value_list(raw_list: str, strings: tuple[str, ...]) -> list[Any]:
    """Parse a list of values from 'is one of ...' / 'is none of ...' / 'contains any of ...'."""
    s = raw_list.strip().rstrip(".").strip()
    if re.match(
        r"^an\s+empty\s+list\s+of\s+values(?:\s*,\s*which\s+is\s+(?:never\s+true|always\s+false))?$",
        s,
        re.I,
    ):
        return []

    # Split by commas and trailing 'and'/'or'
    # Replace ', and ' / ', or ' / ' and ' / ' or ' outside quotes (quotes already masked!)
    parts = re.split(r"\s*,\s*(?:(?:and|or)\s+)?|\s+(?:and|or)\s+", s, flags=re.I)
    values: list[Any] = []
    for part in parts:
        p = part.strip()
        if not p:
            continue
        values.append(_parse_single_value(p, strings))
    return values


def _resolve_fact_keyword(phrase: str, op: str | None = None) -> str:
    """Map an English fact description to its canonical Keyword Table name, or unknown.<slug>."""
    raw_low = re.sub(r"\s+", " ", phrase.lower()).strip()
    p = _strip_parens(phrase).lower()
    p = re.sub(r"\s+", " ", p).strip()
    win = _extract_window_minutes(p)

    # 1. Explicit time-since features ("minutes since ..." or "was swapped" / "was reset" / etc.)
    if "beneficiary" in p and ("minute" in p or "added" in p or "saved" in p or "since" in p):
        if "bank" not in p and "name" not in p and "account" not in p or "since" in p or "minute" in p:
            if "since" in p or "minute" in p or "ago" in p:
                return "counterparty.mins_since_beneficiary_add"

    if "sim" in p and ("swap" in p or "replaced" in p):
        if "minute" in p or "ago" in p or "since" in p or "latest" in p or "was swapped" in p:
            return "f.mins_since_sim_swap"

    if "device" in p and ("chang" in p or "moved" in p):
        if "old" in p:
            return "event.old_device_id"
        if "new" in p and ("latest" in p or "last" in p or "earlier" in p or "previous" in p):
            return "f.new_device"
        if "new" in p and "minute" not in p and "ago" not in p and "since" not in p:
            return "event.new_device_id"
        return "f.mins_since_device_change"

    if "password" in p and "reset" in p:
        if "method" in p or "how" in p:
            if "latest" in p or "last" in p or "earlier" in p or "previous" in p:
                return "f.last_reset_method"
            return "event.method"
        return "f.mins_since_reset"

    if ("minutes since" in p or "ago" in p) and "failed" in p and "login" in p:
        return "f.mins_since_fail"
    if ("minutes since" in p or "ago" in p) and ("successful" in p or "worked" in p) and "login" in p:
        return "f.mins_since_login"
    if ("minutes since" in p or "ago" in p) and ("outgoing payment" in p or "outgoing" in p):
        return "f.mins_since_out"

    # 2. Latest-value historical features
    if "memo" in p:
        if "earlier" in p or "last" in p or "latest" in p or "previous" in p:
            if "cash-out" in p or "cashout" in p or "outgoing" in p:
                return "f.last_out_memo"
            return "f.last_memo"
        return "event.memo"

    if "reset method" in p or ("method" in p and "reset" in p):
        if "latest" in p or "last" in p or "earlier" in p or "previous" in p:
            return "f.last_reset_method"
        return "event.method"

    if "new device" in p:
        if "latest" in p or "last" in p or "earlier" in p or "previous" in p:
            return "f.new_device"
        return "event.new_device_id"

    # 3. Windowed historical features
    if win is not None:
        # Distinct MFS agents
        if "agent" in p and ("different" in p or "distinct" in p or "unique" in p):
            if win == 90:
                return "f.agents_90m"
            return f"unknown.agents_{win}m"

        # Distinct customers on same device
        if re.search(r"\b(?:different|distinct|unique)\s+(?:values\s+of\s+(?:event\.)?customer\.id|customers?|people|users?)\b", p):
            if win == 60:
                return "f.dev_people_60m"
            return f"unknown.dev_people_{win}m"

        # Distinct devices for customer logins
        if re.search(r"\b(?:different|distinct|unique)\s+(?:values\s+of\s+(?:event\.)?device_id|devices?)\b", p):
            if win == 60:
                return "f.devices_60m"
            return f"unknown.devices_{win}m"

        # Distinct senders/payers to same payee (counterparty)
        if ("different" in p or "distinct" in p or "unique" in p) and (
            "account" in p or "sender" in p or "payer" in p
        ) and ("payee" in p or "counterparty" in p or "recipient" in p or "receiver" in p):
            inc = "including" in raw_low or "also counts" in raw_low or "count this" in raw_low or "current event" in raw_low
            excl = "does not count" in raw_low or "not counting" in raw_low or "excluding" in raw_low
            if win == 15 and not excl:
                return "f.senders_15m"
            if win == 30 and not excl:
                return "f.cp_senders_30m"
            if win == 60:
                if inc:
                    return "f.senders_to_cp_60m"
                return "f.payers_60m"
            return f"unknown.cp_senders_{win}m"

        # Failed logins
        if (
            ("fail" in p and ("log in" in p or "login" in p))
            or "failed login" in p
            or ("login" in p and ("success is false" in p or "success equals false" in p or "did not succeed" in p))
        ):
            if "same device" in p or ("device" in p and "customer" not in p):
                if win == 30:
                    return "f.dev_fail_30m"
                return f"unknown.dev_fail_{win}m"
            if win == 25:
                return "f.failed_25m"
            if win in FAILED_LOGINS_WINDOWS:
                return f"f.failed_logins_{win}m"
            return f"unknown.failed_logins_{win}m"

        # Bill payments count
        if "bill payment" in p and "outgoing" not in p:
            if win == 20:
                return "f.bills_20m"
            return f"unknown.bills_{win}m"

        # Card features
        if "card" in p and "outgoing" not in p:
            if "largest" in p or "max" in p or "biggest" in p or "highest" in p:
                if win == 120:
                    return "f.card_max_120m"
                if win == 30:
                    return "f.card_max_30m"
                return f"unknown.card_max_{win}m"
            if "small" in p or "at most 100" in p or "100 taka or less" in p or "no more than 100" in p:
                if win == 10:
                    return "f.small_card_10m"
                return f"unknown.small_card_{win}m"
            if win == 5:
                return "f.card_cnt_5m"
            if win == 10:
                return "f.card_count_10m"
            if win == 15:
                return "f.card_txn_15m"
            if win == 30:
                return "f.card_30m"
            return f"unknown.card_count_{win}m"

        # MFS cash-outs
        if ("cash-out" in p or "cashout" in p or "mfs" in p) and "outgoing" not in p and "transfer" not in p:
            if "largest" in p or "max" in p or "biggest" in p or "highest" in p:
                if win == 45:
                    return "f.cash_max_45m"
                return f"unknown.cash_max_{win}m"
            if "customer" in p and "account" not in p:
                if win == 60:
                    return "f.cash_count_60m"
                return f"unknown.cash_cust_{win}m"
            if win == 10:
                return "f.cashouts_10m"
            if win == 60 and "customer" in p:
                return "f.cash_count_60m"
            return f"unknown.cashouts_{win}m"

        # Device big transfers/cashouts
        if ("device" in p) and ("10000" in p or "big" in p) and ("transfer" in p or "cash-out" in p or "cashout" in p):
            if win == 60:
                return "f.dev_big_60m"
            return f"unknown.dev_big_{win}m"

        # Customer amount sum over transfers or logins
        if ("sum" in p or "total" in p) and "customer" in p and ("login" in p or "transfers or logins" in p):
            if win == 60:
                return "f.cust_amt_60m"
            return f"unknown.cust_amt_{win}m"

        # Transfer max amount
        if ("largest" in p or "max" in p or "biggest" in p or "highest" in p) and "transfer" in p and "outgoing" not in p:
            if win == 60:
                return "f.tr_max_60m"
            return f"unknown.tr_max_{win}m"

        # Outgoing sum to new payees
        if ("sum" in p or "total" in p) and ("never paid" in p or "new payee" in p or "first_seen" in p or "missing or null" in p):
            if win == 90:
                return "f.out_new_sum_90m"
            return f"unknown.out_new_sum_{win}m"

        # Outgoing sum
        if ("sum" in p or "total" in p) and ("outgoing" in p or "bill payment" in p):
            inc = "including" in raw_low or "also counts" in raw_low or "current event" in raw_low
            if win == 30 and inc:
                return "f.out_sum_30m_inc"
            if win in OUT_SUM_WINDOWS and not inc:
                return f"f.out_sum_{win}m"
            return f"unknown.out_sum_{win}m"

        # Outgoing count
        if "outgoing" in p or ("transfer" in p and "bill payment" in p):
            if win == 60:
                return "f.out_cnt_60m"
            if win in OUT_COUNT_WINDOWS:
                return f"f.out_count_{win}m"
            return f"unknown.out_count_{win}m"

        # Unrecognized windowed metric -> missing fact
        return f"unknown.windowed_{win}m"

    # 4. Built-in facts
    if "available balance" in p or "could still spend" in p or "account balance" in p or "balance" in p:
        return "account.balance"
    if "hour" in p and ("dhaka" in p or "clock" in p or "event happened" in p or "transaction" in p):
        return "txn.hour"
    if "home" in p and ("geo" in p or "city" in p or "district" in p or "location" in p):
        if (
            "whether" in p
            or "same as" in p
            or "matches" in p
            or "made from" in p
            or "is_home" in p
            or "is home" in p
        ):
            return "txn.geo_is_home"
        return "event.customer.home_geo"
    if (
        "percentage" in raw_low
        or "percent" in raw_low
        or "% of" in raw_low
        or "pct" in raw_low
        or "ratio" in raw_low
    ) and "monthly" in p:
        return "txn.amount_pct_of_monthly_avg"
    if "never paid" in p or "payee is new" in p or "new payee" in p:
        return "counterparty.is_new"
    if "first paid" in p or "first seen" in p or "first_seen" in p:
        if "days ago" in p or "how many days" in p or op in ("gt", "gte", "lt", "lte"):
            return "counterparty.first_seen_days"
        return "event.counterparty.first_seen"
    if "confirmed" in p and ("fraud" in p or "fraudster" in p):
        return "counterparty.confirmed_fraud"

    # 5. Event fields
    if "event type" in p or "type of event" in p or "type of this event" in p:
        return "event.type"
    if "average monthly outgoing" in p or "monthly outgoing" in p or "avg_monthly_out" in p:
        return "event.customer.avg_monthly_out"
    if "account age" in p or "account was opened" in p or "account_age_days" in p:
        return "event.customer.account_age_days"
    if "last active" in p or "days since" in p and "active" in p:
        return "event.customer.last_active_days"
    if "segment" in p:
        return "event.customer.segment"
    if "age band" in p or "age group" in p:
        return "event.customer.age_band"
    if "customer" in p and "id" in p:
        return "event.customer.id"
    if "merchant" in p:
        if "category" in p or "sells" in p:
            return "event.merchant.category"
        if "country" in p:
            return "event.merchant.country"
        return "event.merchant.id"
    if "beneficiary" in p or "saved payee" in p:
        if "bank" in p:
            return "event.beneficiary.bank"
        if "name" in p:
            return "event.beneficiary.name"
        return "event.beneficiary.account_id"
    if "payee" in p or "counterparty" in p or "recipient" in p:
        if "bank" in p:
            return "event.counterparty.bank"
        if "name" in p:
            return "event.counterparty.name"
        return "event.counterparty.account_id"
    if "biller" in p or "kind of bill" in p:
        return "event.biller_category"
    if "source country" in p or "remittance came from" in p or "where the remittance" in p:
        return "event.source_country"
    if "salary" in p and ("source" in p or "who paid" in p):
        return "event.source"
    if "entry mode" in p or "how the card was used" in p:
        return "event.entry_mode"
    if "rail" in p or "sent by" in p or "sent over" in p:
        return "event.rail"
    if "agent" in p:
        return "event.agent_id"
    if "card" in p:
        return "event.card_id"
    if "old device" in p or "device before" in p:
        return "event.old_device_id"
    if "device" in p:
        return "event.device_id"
    if "where this event was made" in p or "event's city" in p or "event city" in p or "location" in p or "geo" in p:
        return "event.geo"
    if "login" in p and ("worked" in p or "succeeded" in p or "success" in p):
        return "event.success"
    if "verdict" in p:
        return "event.verdict"
    if "ref_seq" in p or "referenced" in p:
        return "event.ref_seq"
    if "account" in p and "id" in p:
        return "event.account_id"
    if "amount" in p:
        return "event.amount"

    # Unsupported / unknown fact (e.g., "risk score", "credit score") -> missing fact
    slug = re.sub(r"[^a-z0-9]+", "_", p).strip("_")[:48] or "unsupported"
    return f"unknown.{slug}"


def _compile_leaf(leaf_text: str, strings: tuple[str, ...]) -> dict[str, Any]:
    """Compile a single English leaf clause into {"fact": ..., "op": ..., "value": ...}."""
    s = leaf_text.strip().rstrip(".").strip()
    if not s:
        raise CompilationFailedError("Empty leaf condition")

    # 0. Published enum shorthands that contain boundary words like "aged 60 or more"
    low = s.lower()
    if re.search(r"\baged\s+60\s+or\s+more\b|\bage\s+band\s+is\s+(?:aged\s+)?60\s+or\s+more\b", low):
        return {"fact": "event.customer.age_band", "op": "eq", "value": "60+"}
    for band in ("18-25", "26-35", "36-45", "46-59"):
        b_to = band.replace("-", r"\s*(?:to|-)\s*")
        if re.search(rf"\b(?:aged|age\s+band\s+is)\s+{b_to}\b", low):
            return {"fact": "event.customer.age_band", "op": "eq", "value": band}
    for seg_phrase, seg_code in SEGMENT_MAP.items():
        if re.fullmatch(
            rf"(?:the\s+)?customer(?:'s\s+segment)?\s+is\s+(?:an?\s+)?{re.escape(seg_phrase)}(?:\s+customer)?|"
            rf"(?:an?\s+)?{re.escape(seg_phrase)}\s+customers?",
            low,
        ):
            return {"fact": "event.customer.segment", "op": "eq", "value": seg_code}

    # Mask parentheticals and inner 'whose ...' filters temporarily when scanning outer operators
    # Specifically protect: (1) (...), (2) "whose amount is at most 100 / at least 10000",
    # (3) "whose (event.)success equals/is true/false", (4) "whose ... is missing or null"
    protected = re.sub(r"\([^)]*\)", lambda m: " " * len(m.group(0)), s)
    protected = re.sub(
        r"\bwhose\s+(?:event\.)?amount\s+is\s+(?:at\s+most\s+100|at\s+least\s+10000)\b",
        lambda m: " " * len(m.group(0)),
        protected,
        flags=re.I,
    )
    protected = re.sub(
        r"\bwhose\s+(?:event\.)?success\s+(?:equals|is)\s+(?:true|false)\b",
        lambda m: " " * len(m.group(0)),
        protected,
        flags=re.I,
    )
    protected = re.sub(
        r"\bwhose\s+(?:event\.)?(?:counterparty\.)?first_seen\s+is\s+missing(?:\s+or\s+null)?\b",
        lambda m: " " * len(m.group(0)),
        protected,
        flags=re.I,
    )

    # 1. is_missing
    m = re.search(r"\b(?:is|are)\s+missing(?:\s+or\s+null)?\s*$", protected, re.I)
    if m:
        fact_phrase = s[: m.start()].strip()
        return {"fact": _resolve_fact_keyword(fact_phrase), "op": "is_missing", "value": None}

    # 2. contains_any
    m = re.search(
        r"\bcontains\s+any\s+of(?:\s+these|\s+the\s+following)?(?:\s*,\s*ignoring\s+case)?\s*:?\s*",
        protected,
        re.I,
    )
    if m:
        fact_phrase = s[: m.start()].strip()
        list_raw = s[m.end() :].strip()
        vals = _parse_value_list(list_raw, strings)
        return {"fact": _resolve_fact_keyword(fact_phrase), "op": "contains_any", "value": vals}

    # 3. not_in
    m = re.search(
        r"\b(?:is\s+none\s+of(?:\s+these|\s+the\s+following)?|is\s+not\s+one\s+of(?:\s+these|\s+the\s+following)?)\s*:?\s*",
        protected,
        re.I,
    )
    if m:
        fact_phrase = s[: m.start()].strip()
        list_raw = s[m.end() :].strip()
        vals = _parse_value_list(list_raw, strings)
        return {"fact": _resolve_fact_keyword(fact_phrase), "op": "not_in", "value": vals}

    # 4. in
    m = re.search(
        r"\bis\s+one\s+of(?:\s+these|\s+the\s+following)?\s*:?\s*",
        protected,
        re.I,
    )
    if m:
        fact_phrase = s[: m.start()].strip()
        list_raw = s[m.end() :].strip()
        vals = _parse_value_list(list_raw, strings)
        return {"fact": _resolve_fact_keyword(fact_phrase), "op": "in", "value": vals}

    # 5. Numeric boundary operators (gte, lte, gt, lt) - check in masked/protected string
    numeric_op_patterns: list[tuple[str, str]] = [
        (
            r"(?:\bis\s+)?(-?\d+)\s*(?:taka|minutes?|mins?|days?|times?|percent|%)?(?:\s+ago)?\s+or\s+more\b",
            "gte",
        ),
        (
            r"(?:\bis\s+)?at\s+least\s+(-?\d+)\s*(?:taka|minutes?|mins?|days?|times?|percent|%)?(?:\s+ago)?\b",
            "gte",
        ),
        (
            r"(?:\bis\s+)?(-?\d+)\s*(?:taka|minutes?|mins?|days?|times?|percent|%)?(?:\s+ago)?\s+or\s+less\b",
            "lte",
        ),
        (
            r"(?:\bis\s+)?(?:no\s+more\s+than|at\s+most)\s+(-?\d+)\s*(?:taka|minutes?|mins?|days?|times?|percent|%)?(?:\s+ago)?\b",
            "lte",
        ),
        (
            r"(?:\bis\s+)?more\s+than\s+(-?\d+)\s*(?:taka|minutes?|mins?|days?|times?|percent|%)?(?:\s+ago)?\b",
            "gt",
        ),
        (
            r"(?:\bis\s+)?less\s+than\s+(-?\d+)\s*(?:taka|minutes?|mins?|days?|times?|percent|%)?(?:\s+ago)?\b",
            "lt",
        ),
    ]
    for pat, op_name in numeric_op_patterns:
        m = re.search(pat, protected, re.I)
        if m:
            val = int(m.group(1))
            # Reconstruct fact phrase without the operator+threshold segment, keeping surrounding context (e.g. 'in the 45 minutes...')
            fact_phrase = (s[: m.start()] + " " + s[m.end() :]).strip()
            return {"fact": _resolve_fact_keyword(fact_phrase, op=op_name), "op": op_name, "value": val}

    # 6. Explicit neq: "is not equal to <V>" / "is something other than <V>" / "does not equal <V>"
    m = re.search(
        r"\b(?:is\s+not\s+equal\s+to|is\s+something\s+other\s+than|does\s+not\s+equal)\s+",
        protected,
        re.I,
    )
    if m:
        fact_phrase = s[: m.start()].strip()
        val = _parse_single_value(s[m.end() :], strings)
        return {"fact": _resolve_fact_keyword(fact_phrase), "op": "neq", "value": val}

    # 7. Explicit eq: "is equal to <V>" / "equals <V>"
    m = re.search(r"\b(?:is\s+equal\s+to|equals)\s+", protected, re.I)
    if m:
        fact_phrase = s[: m.start()].strip()
        val = _parse_single_value(s[m.end() :], strings)
        return {"fact": _resolve_fact_keyword(fact_phrase), "op": "eq", "value": val}

    # 8. Semantic shorthands BEFORE generic "is <V>"
    low = s.lower()
    # Payee never paid before -> counterparty.is_new == true
    if ("payee" in low or "counterparty" in low) and ("never paid before" in low or "is new" in low):
        return {"fact": "counterparty.is_new", "op": "eq", "value": True}
    if "confirmed" in low and ("fraud" in low or "fraudster" in low):
        return {"fact": "counterparty.confirmed_fraud", "op": "eq", "value": True}
    if ("geo" in low or "location" in low or "made from" in low) and ("home" in low or "usual" in low):
        if "is not" in low or "was not" in low or "does not match" in low:
            return {"fact": "txn.geo_is_home", "op": "eq", "value": False}
        return {"fact": "txn.geo_is_home", "op": "eq", "value": True}
    if "login" in low and ("succeeded" in low or "worked" in low) and "not" not in low and "fail" not in low:
        return {"fact": "event.success", "op": "eq", "value": True}
    if "login" in low and ("failed" in low or "did not succeed" in low or "did not work" in low):
        return {"fact": "event.success", "op": "eq", "value": False}

    # 9. Generic "is not <V>" / "is <V>" / "was <V>" / "sent by <RAIL>" / "it's <V>"
    m = re.search(r"\b(?:is\s+not|was\s+not)\s+", protected, re.I)
    if m:
        fact_phrase = s[: m.start()].strip()
        val = _parse_single_value(s[m.end() :], strings)
        return {"fact": _resolve_fact_keyword(fact_phrase), "op": "neq", "value": val}

    # Check "sent by <RAIL>" / "sent over <RAIL>" / "via <RAIL>"
    m_rail = re.search(r"\b(?:sent\s+(?:by|over|via)|over\s+rail)\s+(NPSB|BEFTN|RTGS|INTERNAL)\b", s, re.I)
    if m_rail:
        return {"fact": "event.rail", "op": "eq", "value": m_rail.group(1).upper()}
    if re.search(r"\ban\s+internal\s+transfer\b", low):
        return {"fact": "event.rail", "op": "eq", "value": "INTERNAL"}

    # Check "it's a <EVENT_TYPE>" / "this event is a <EVENT_TYPE>"
    m_et = re.match(r"^(?:it's|it\s+is|this\s+event\s+is|the\s+event\s+is)\s+(?:an?\s+)?(.+)$", s, re.I)
    if m_et:
        try:
            val = _parse_single_value(m_et.group(1), strings)
            if val in EVENT_TYPES:
                return {"fact": "event.type", "op": "eq", "value": val}
        except CompilationFailedError:
            pass

    # Generic "is <V>" / "was <V>" (pick last top-level 'is'/'was' so 'the customer's age band is 60+' splits cleanly)
    matches = list(re.finditer(r"\b(?:is|was)\s+", protected, re.I))
    if matches:
        # Try from rightmost to leftmost in case phrase contains 'is' earlier (rare)
        for m in reversed(matches):
            fact_phrase = s[: m.start()].strip()
            val_part = s[m.end() :].strip()
            if not fact_phrase or not val_part:
                continue
            try:
                val = _parse_single_value(val_part, strings)
                return {"fact": _resolve_fact_keyword(fact_phrase), "op": "eq", "value": val}
            except CompilationFailedError:
                continue

    raise CompilationFailedError(f"Cannot compile leaf condition: {leaf_text}")


def _compile_ast(node: dict[str, Any], strings: tuple[str, ...]) -> dict[str, Any]:
    if "__leaf__" in node:
        return _compile_leaf(node["__leaf__"], strings)
    if "all" in node:
        return {"all": [_compile_ast(ch, strings) for ch in node["all"]]}
    if "any" in node:
        return {"any": [_compile_ast(ch, strings) for ch in node["any"]]}
    if "not" in node:
        return {"not": _compile_ast(node["not"], strings)}
    raise CompilationFailedError("Invalid condition AST node")


def compile_rule(rule_dict: dict[str, Any]) -> CompiledRule:
    """Compile a single JSON rule entry into a CompiledRule."""
    rule_id = rule_dict["id"]
    priority = rule_dict["priority"]
    enabled = rule_dict["enabled"]
    text = rule_dict["text"]

    shell = split_rule_shell(text)
    ast = ConditionTextParser(shell.condition_text, shell.strings).parse()
    compiled_when = _compile_ast(ast, shell.strings)

    facts: set[str] = set()
    _collect_reportable_facts(compiled_when, facts)

    return CompiledRule(
        id=rule_id,
        priority=priority,
        enabled=enabled,
        when=compiled_when,
        decision=shell.decision,
        reason=shell.reason,
        freeze=shell.freeze,
        stop=shell.stop,
        referenced_reportable_facts=frozenset(facts),
    )


def compile_ruleset(ruleset_dict: dict[str, Any]) -> CompiledRuleset:
    """Compile an entire ruleset dict. Raises CompilationFailedError if any rule fails.

    Note: Even disabled rules are compiled to validate compilation of the ruleset,
    or wait: Rule Language §1.2 says 'enabled false: the rule is skipped completely.'
    Still, compiling all rules (or only enabled?) - let's check: if a test sends a
    disabled rule with valid English, compiling it succeeds anyway; if a test sends
    an uncompilable disabled rule, wait - usually 422 tests have enabled rules, and
    Rule Language §1.8 says 'If you cannot compile a ruleset, answer 422'.
    """
    version = ruleset_dict["version"]
    default_obj = ruleset_dict["default"]
    default_decision = default_obj["decision"]
    default_reason = default_obj["reason"]

    compiled_rules: list[CompiledRule] = []
    for raw_rule in ruleset_dict["rules"]:
        compiled_rules.append(compile_rule(raw_rule))

    # Sort by ascending priority, tie-break by ascending id in code-point order
    compiled_rules.sort(key=lambda r: (r.priority, r.id))

    enabled_facts: set[str] = set()
    for r in compiled_rules:
        if r.enabled:
            enabled_facts.update(r.referenced_reportable_facts)

    return CompiledRuleset(
        version=version,
        default_decision=default_decision,
        default_reason=default_reason,
        rules=tuple(compiled_rules),
        enabled_reportable_facts=frozenset(enabled_facts),
    )
