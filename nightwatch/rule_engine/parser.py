"""Natural-language rule text parser into an intermediate AST."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from nightwatch.errors import CompilationFailedError
from nightwatch.rule_engine.keyword_registry import EVENT_TYPES
from nightwatch.rule_engine.tokenizer import MaskedText, mask_quoted_strings, resolve_placeholder

REASON_PHRASES: list[tuple[str, str]] = [
    ("account takeover", "ACCOUNT_TAKEOVER"),
    ("mule activity", "MULE_ACTIVITY"),
    ("social engineering scam", "SOCIAL_ENGINEERING_SCAM"),
    ("card testing", "CARD_TESTING"),
    ("dormant reactivation", "DORMANT_REACTIVATION"),
    ("no fraud reason", "NONE"),
]

# Phrases where "or" connects nouns inside a single leaf phrase rather than two conditions.
NON_BOUNDARY_OR_NEXT_RE = re.compile(
    r"^(?:more\b|less\b|null\b|district\b|mfs\s+cash-?outs?\b|logins?\b|transfers?\b|"
    r"card\s+payments?\b|bill\s+payments?\b|legit\b|pos\b)",
    re.IGNORECASE,
)
NON_BOUNDARY_OR_PREV_RE = re.compile(
    r"(?:\bmissing|\bcity|\btransfers?|\blogins?|\bmfs\s+cash-?outs?|\bfraud|\bonline|\b\d+)\s*$",
    re.IGNORECASE,
)

# Value-list introducers for in / not_in / contains_any
LIST_OP_RE = re.compile(
    r"\b(?:is\s+one\s+of(?:\s+these|\s+the\s+following)?\s*:?|"
    r"is\s+none\s+of(?:\s+these|\s+the\s+following)?\s*:?|"
    r"is\s+not\s+one\s+of(?:\s+these|\s+the\s+following)?\s*:?|"
    r"contains\s+any\s+of(?:\s+these|\s+the\s+following)?(?:\s*,\s*ignoring\s+case\s*:?|\s*:))\s*$",
    re.IGNORECASE,
)

ENUM_VALUE_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"^(?:elderly(?:\s+customers?)?)\b", re.I), "ELDERLY"),
    (re.compile(r"^(?:salaried(?:\s+customers?)?)\b", re.I), "SALARIED"),
    (re.compile(r"^(?:student(?:\s+customers?)?)\b", re.I), "STUDENT"),
    (re.compile(r"^(?:business(?:\s+customers?)?)\b", re.I), "BUSINESS"),
    (re.compile(r"^(?:expat[\s_]+family(?:\s+customers?)?)\b", re.I), "EXPAT_FAMILY"),
    (re.compile(r"^(?:general(?:\s+customers?)?)\b", re.I), "GENERAL"),
    (re.compile(r"^NPSB\b", re.I), "NPSB"),
    (re.compile(r"^BEFTN\b", re.I), "BEFTN"),
    (re.compile(r"^RTGS\b", re.I), "RTGS"),
    (re.compile(r"^INTERNAL\b", re.I), "INTERNAL"),
    (re.compile(r"^ONLINE\b", re.I), "ONLINE"),
    (re.compile(r"^(?:POS|point\s+of\s+sale)\b", re.I), "POS"),
    (re.compile(r"^FRAUD\b", re.I), "FRAUD"),
    (re.compile(r"^LEGIT\b", re.I), "LEGIT"),
    (re.compile(r"^(?:18-25|26-35|36-45|46-59|60\+)\b"), ""),
]


@dataclass(frozen=True)
class ParsedRuleShell:
    condition_text: str
    decision: str
    reason: str
    freeze: bool
    stop: bool
    strings: tuple[str, ...]


def _extract_stop(masked: str) -> tuple[str, bool]:
    """Extract stop flag and return remaining text without the stop clause."""
    # Match optional sentence boundary + transition + stop phrase
    patterns: list[tuple[re.Pattern[str], bool]] = [
        (
            re.compile(
                r"(?:[.,;]\s*(?:once\s+that\s+matches\s*,?\s*|if\s+(?:it|that)\s+matches\s*,?\s*|"
                r"after\s+that\s*,?\s*|and\s+then\s+|then\s+|and\s+)?"
                r"|\s+(?:and|then)\s+)?(?:don't|do\s+not)\s+check\s+any\s+further\s+rules\.?\s*$",
                re.IGNORECASE,
            ),
            True,
        ),
        (
            re.compile(
                r"(?:[.,;]\s*(?:once\s+that\s+matches\s*,?\s*|if\s+(?:it|that)\s+matches\s*,?\s*|"
                r"after\s+that\s*,?\s*|and\s+then\s+|then\s+|and\s+)?"
                r"|\s+(?:and|then)\s+)?keep\s+checking\s+the\s+rest\.?\s*$",
                re.IGNORECASE,
            ),
            False,
        ),
    ]
    for pat, stop_val in patterns:
        m = pat.search(masked)
        if m:
            rest = masked[: m.start()].strip().rstrip(".,;").strip()
            return rest, stop_val

    # Also support stop phrase appearing earlier (e.g. outcome-first before "when")
    mid_true = re.compile(
        r"\b(?:and\s+)?(?:don't|do\s+not)\s+check\s+any\s+further\s+rules\b\s*,?\s*",
        re.IGNORECASE,
    )
    mid_false = re.compile(
        r"\b(?:and\s+)?keep\s+checking\s+the\s+rest\b\s*,?\s*",
        re.IGNORECASE,
    )
    if mid_true.search(masked):
        return mid_true.sub(" ", masked, count=1).strip(), True
    if mid_false.search(masked):
        return mid_false.sub(" ", masked, count=1).strip(), False

    raise CompilationFailedError("Missing stop clause in rule text")


def _parse_outcome(outcome_text: str) -> tuple[str, str, bool]:
    low = outcome_text.lower()

    if re.search(r"\bdecline\b", low):
        decision = "DECLINE"
    elif re.search(r"\bhold\b", low):
        decision = "HOLD"
    elif re.search(r"\bapprove\b", low):
        decision = "APPROVE"
    else:
        raise CompilationFailedError(f"Missing valid decision in outcome: {outcome_text}")

    reason = None
    for phrase, code in REASON_PHRASES:
        if phrase in low:
            reason = code
            break
    if reason is None:
        raise CompilationFailedError(f"Missing valid reason in outcome: {outcome_text}")

    freeze = bool(re.search(r"\bfreeze\s+the\s+account\b", low))
    if freeze and decision != "DECLINE":
        raise CompilationFailedError("Freeze is only allowed on DECLINE rules")

    return decision, reason, freeze


def split_rule_shell(text: str) -> ParsedRuleShell:
    """Split natural-language rule text into condition text, outcome, and stop flag."""
    mt: MaskedText = mask_quoted_strings(text)
    if not mt.masked:
        raise CompilationFailedError("Empty rule text")

    body, stop = _extract_stop(mt.masked)
    body = body.strip().rstrip(".").strip()
    low = body.lower()

    # Case 1: Condition first ("If ..." or "When ...")
    if re.match(r"^(?:if|when)\b", low):
        # Strip leading If / When
        after_kw = re.sub(r"^(?:if|when)\s+", "", body, count=1, flags=re.IGNORECASE).strip()
        # Find the outcome phrase starting with approve/hold/decline
        # Search for separator (comma / semicolon / period / "then") followed by decision verb
        matches = list(
            re.finditer(
                r"(?:[.,;]\s*(?:then\s+)?|\bthen\s+)(?=(?:approve|hold|decline)\b)",
                after_kw,
                flags=re.IGNORECASE,
            )
        )
        if not matches:
            raise CompilationFailedError("Cannot find outcome after condition")
        m = matches[-1]
        cond_text = after_kw[: m.start()].strip().rstrip(".,;").strip()
        outcome_text = after_kw[m.end() :].strip()
    # Case 2: Outcome first ("Decline it ... when ..." / "Hold it ... if ...")
    elif re.match(r"^(?:approve|hold|decline)\b", low):
        m = re.search(r"\b(?:when|if)\b", body, flags=re.IGNORECASE)
        if not m:
            raise CompilationFailedError("Cannot find 'when' or 'if' after outcome")
        outcome_text = body[: m.start()].strip().rstrip(".,;").strip()
        cond_text = body[m.end() :].strip().rstrip(".").strip()
    else:
        raise CompilationFailedError(f"Unrecognized rule sentence structure: {body}")

    if not cond_text:
        raise CompilationFailedError("Empty condition in rule text")

    decision, reason, freeze = _parse_outcome(outcome_text)
    return ParsedRuleShell(
        condition_text=cond_text,
        decision=decision,
        reason=reason,
        freeze=freeze,
        stop=stop,
        strings=mt.strings,
    )


class ConditionTextParser:
    """Recursive-descent parser for Section 1.7 boolean condition expressions."""

    def __init__(self, text: str, strings: tuple[str, ...]) -> None:
        self.text = text.strip()
        self.n = len(self.text)
        self.pos = 0
        self.strings = strings

    def _skip_ws(self) -> None:
        while self.pos < self.n and self.text[self.pos].isspace():
            self.pos += 1

    def _rest(self) -> str:
        return self.text[self.pos :]

    def _match_ci(self, pattern: str) -> re.Match[str] | None:
        self._skip_ws()
        return re.match(pattern, self.text[self.pos :], flags=re.IGNORECASE)

    def _consume_conj_filler(self) -> None:
        """Consume optional connecting phrases like 'on top of both of those'."""
        m = self._match_ci(r"on\s+top\s+of\s+(?:both|all)\s+of\s+those\s*,?\s*")
        if m:
            self.pos += m.end()
            return
        m = self._match_ci(r"on\s+top\s+of\s+(?:that|those)\s*,?\s*")
        if m:
            self.pos += m.end()

    def parse(self) -> dict[str, Any]:
        node = self._parse_and_chain()
        self._skip_ws()
        if self.pos < self.n:
            raise CompilationFailedError(
                f"Unexpected trailing condition text: {self.text[self.pos:]}"
            )
        return node

    def _parse_and_chain(self) -> dict[str, Any]:
        """Parse top-level conjunctions: unit (, and unit)*."""
        items = [self._parse_unit()]
        while True:
            self._skip_ws()
            m = self._match_ci(r"(?:,\s*(?:and\s+)?|;\s*(?:and\s+)?|\band\s+)")
            if not m:
                break
            # Check if separator is actually ',' without 'and' at top level?
            # Only consume bare ',' if inside a group list, handled there;
            # at top level, ', and ' or ' and ' or '; ' connects clauses.
            sep = m.group(0).lower().strip()
            if sep == ",":
                break
            self.pos += m.end()
            self._consume_conj_filler()
            items.append(self._parse_unit())
        if len(items) == 1:
            return items[0]
        return {"all": items}

    def _parse_unit(self) -> dict[str, Any]:
        """Parse one condition unit: empty group, not, both, either, colon-list, or leaf."""
        self._skip_ws()
        self._consume_conj_filler()
        self._skip_ws()

        # Empty groups (§1.7)
        m = self._match_ci(
            r"(?:all\s+of\s+an\s+empty\s+list\s+of\s+conditions(?:\s+are\s+met)?(?:\s*,\s*which\s+is\s+always\s+true)?)"
        )
        if m:
            self.pos += m.end()
            return {"all": []}

        m = self._match_ci(
            r"(?:(?:any(?:\s+one)?|one)\s+of\s+an\s+empty\s+list\s+of\s+conditions(?:\s+is\s+met|\s+are\s+met)?(?:\s*,\s*which\s+is\s+(?:never\s+true|always\s+false))?)"
        )
        if m:
            self.pos += m.end()
            return {"any": []}

        # Negation: "it is not the case that ..."
        m = self._match_ci(r"it\s+is\s+not\s+the\s+case\s+that\s+")
        if m:
            self.pos += m.end()
            child = self._parse_unit()
            return {"not": child}

        # "both <unit> and <unit>"
        m = self._match_ci(r"both\s+")
        if m:
            self.pos += m.end()
            items = [self._parse_unit()]
            while True:
                self._skip_ws()
                m_sep = self._match_ci(r"(?:,\s*and\s+|\band\s+)")
                if not m_sep:
                    break
                self.pos += m_sep.end()
                self._consume_conj_filler()
                items.append(self._parse_unit())
                # 'both' is normally 2 items; stop after 2 unless chained
                if len(items) >= 2:
                    break
            if len(items) < 2:
                raise CompilationFailedError("Expected 'and' inside 'both ... and ...'")
            return {"all": items}

        # "either <unit> or <unit>"
        m = self._match_ci(r"either\s+")
        if m:
            self.pos += m.end()
            items = [self._parse_unit()]
            while True:
                self._skip_ws()
                m_sep = self._match_ci(r"(?:,\s*or\s+|\bor\s+)")
                if not m_sep:
                    break
                self.pos += m_sep.end()
                items.append(self._parse_unit())
                if len(items) >= 2:
                    # Check if another 'or <unit>' follows? Standard 'either A or B' is 2.
                    break
            if len(items) < 2:
                raise CompilationFailedError("Expected 'or' inside 'either ... or ...'")
            return {"any": items}

        # Colon-list ALL: "all of these:", "three things come together:", etc.
        m = self._match_ci(
            r"(?:all\s+of\s+(?:these|the\s+following)|all\s+of|"
            r"(?:two|three|four|five|six|seven|eight|nine|ten|\d+)\s+things(?:\s+[^:]{0,40})?)\s*:\s*"
        )
        if m:
            self.pos += m.end()
            return {"all": self._parse_colon_list("and")}

        # Colon-list ANY: "any one of these:", "any of these:", "at least one of these:", etc.
        m = self._match_ci(
            r"(?:any\s+one\s+of\s+(?:these|the\s+following)|"
            r"any\s+of\s+(?:these|the\s+following)|"
            r"at\s+least\s+one\s+of\s+(?:these|the\s+following)|"
            r"either\s+of\s+(?:these|the\s+following))\s*:\s*"
        )
        if m:
            self.pos += m.end()
            return {"any": self._parse_colon_list("or")}

        # Otherwise: leaf condition
        leaf_text = self._scan_leaf()
        if not leaf_text:
            raise CompilationFailedError(f"Expected condition at: {self._rest()}")
        return {"__leaf__": leaf_text}

    def _parse_colon_list(self, final_conj: str) -> list[dict[str, Any]]:
        """Parse comma-separated items ending with ', and <last>' or ', or <last>'."""
        items: list[dict[str, Any]] = []
        while True:
            items.append(self._parse_unit())
            self._skip_ws()
            if self.pos >= self.n:
                break
            # Check for ', and ' / ', or ' / ' and ' / ' or ' / ', '
            m_final = self._match_ci(rf"(?:,\s*{final_conj}\s+|\b{final_conj}\s+)")
            if m_final:
                self.pos += m_final.end()
                self._consume_conj_filler()
                items.append(self._parse_unit())
                break
            m_comma = self._match_ci(r",\s*")
            if m_comma:
                self.pos += m_comma.end()
                continue
            break
        return items

    def _can_consume_list_value(self, start: int) -> int | None:
        """If text[start:] starts with a literal list value, return end index; else None."""
        n = self.n
        i = start
        while i < n and self.text[i].isspace():
            i += 1
        if i >= n:
            return None
        sub = self.text[i:]
        # Quoted string placeholder
        m = re.match(r"^__STR_\d+__\b", sub)
        if m:
            return i + m.end()
        # Integer
        m = re.match(r"^-?\d+\b", sub)
        if m:
            # Make sure it's not "2 or more" / "10 minutes"
            after = sub[m.end() :]
            if not re.match(r"^\s*(?:or\s+(?:more|less)|minutes|taka|days|times)\b", after, re.I):
                return i + m.end()
        # Boolean / null
        m = re.match(r"^(?:true|false|null)\b", sub, re.I)
        if m:
            return i + m.end()
        # Known enum literal
        for pat, _ in ENUM_VALUE_PATTERNS:
            m = pat.match(sub)
            if m:
                return i + m.end()
        # Quoted-less single uppercase code or event type
        for et in EVENT_TYPES:
            if sub.upper().startswith(et) and (len(sub) == len(et) or not sub[len(et)].isalnum()):
                return i + len(et)
        return None

    def _scan_leaf(self) -> str:
        """Scan forward until the end of the current atomic leaf condition."""
        start = self.pos
        paren_depth = 0
        in_value_list = False

        while self.pos < self.n:
            ch = self.text[self.pos]

            if ch == "(":
                paren_depth += 1
                self.pos += 1
                continue
            if ch == ")":
                if paren_depth > 0:
                    paren_depth -= 1
                self.pos += 1
                continue

            if paren_depth > 0:
                self.pos += 1
                continue

            # Skip __STR_i__ placeholders atomically
            if self.text.startswith("__STR_", self.pos):
                m_str = re.match(r"__STR_\d+__", self.text[self.pos :])
                if m_str:
                    self.pos += m_str.end()
                    continue

            # Check if we just finished a list-operator introducer
            if not in_value_list:
                prefix = self.text[start : self.pos]
                if LIST_OP_RE.search(prefix):
                    # Handle "is one of an empty list of values, which is never true"
                    m_empty = re.match(
                        r"an\s+empty\s+list\s+of\s+values(?:\s*,\s*which\s+is\s+(?:never\s+true|always\s+false))?",
                        self.text[self.pos :],
                        re.IGNORECASE,
                    )
                    if m_empty:
                        self.pos += m_empty.end()
                        break
                    in_value_list = True

            if in_value_list:
                # Consume one list value if aligned, or separator followed by a value
                end_val = self._can_consume_list_value(self.pos)
                if end_val is not None:
                    self.pos = end_val
                    continue
                m_sep = re.match(r"^(?:\s*,\s*(?:and|or)?\s*|\s+(?:and|or)\s+)", self.text[self.pos :], re.I)
                if m_sep:
                    next_pos = self.pos + m_sep.end()
                    if self._can_consume_list_value(next_pos) is not None:
                        self.pos = next_pos
                        continue
                    # Separator is NOT followed by a list value -> end of leaf!
                    break
                # End of value list
                in_value_list = False

            # Outside parentheses and value-list: check clause boundaries
            if ch == ";":
                break

            if ch == ",":
                # Allow ", ignoring case:" inside contains_any
                if re.match(r",\s*ignoring\s+case\s*:?", self.text[self.pos :], re.I):
                    m_ic = re.match(r",\s*ignoring\s+case\s*:?", self.text[self.pos :], re.I)
                    if m_ic:
                        self.pos += m_ic.end()
                        in_value_list = True
                        continue
                # Allow ", which is never true" / ", which is always true"
                if re.match(r",\s*which\s+is\s+(?:never|always)\s+(?:true|false)", self.text[self.pos :], re.I):
                    m_wh = re.match(r",\s*which\s+is\s+(?:never|always)\s+(?:true|false)", self.text[self.pos :], re.I)
                    if m_wh:
                        self.pos += m_wh.end()
                        continue
                break

            # Word-boundary 'and' or 'or'
            if self.pos == start or self.text[self.pos - 1].isspace():
                rem = self.text[self.pos :]
                if re.match(r"^and\b", rem, re.I):
                    break
                if re.match(r"^or\b", rem, re.I):
                    after_or = rem[2:].lstrip()
                    before_or = self.text[start : self.pos]
                    if NON_BOUNDARY_OR_NEXT_RE.match(after_or) or NON_BOUNDARY_OR_PREV_RE.search(before_or):
                        self.pos += 2
                        continue
                    break

            self.pos += 1

        return self.text[start : self.pos].strip()
