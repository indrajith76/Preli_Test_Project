"""Tokenizer for masking quoted strings and normalizing rule text."""

from __future__ import annotations

import re
from dataclasses import dataclass

from nightwatch.errors import CompilationFailedError


@dataclass(frozen=True)
class MaskedText:
    """Rule text with double-quoted strings replaced by __STR_i__ placeholders."""

    masked: str
    strings: tuple[str, ...]


def mask_quoted_strings(text: str) -> MaskedText:
    """Replace all double-quoted string literals with __STR_i__ placeholders.

    Preserves exact characters (including Bangla, spaces, case, empty strings)
    inside quotes so downstream splitting never breaks on quoted words.
    """
    strings: list[str] = []
    out: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if ch == '"':
            i += 1
            buf: list[str] = []
            closed = False
            while i < n:
                c = text[i]
                if c == "\\" and i + 1 < n:
                    nxt = text[i + 1]
                    if nxt in ('"', "\\"):
                        buf.append(nxt)
                        i += 2
                        continue
                    if nxt == "n":
                        buf.append("\n")
                        i += 2
                        continue
                    if nxt == "t":
                        buf.append("\t")
                        i += 2
                        continue
                if c == '"':
                    closed = True
                    i += 1
                    break
                buf.append(c)
                i += 1
            if not closed:
                raise CompilationFailedError("Unclosed double-quoted string in rule text")
            idx = len(strings)
            strings.append("".join(buf))
            out.append(f"__STR_{idx}__")
        else:
            out.append(ch)
            i += 1

    normalized = re.sub(r"\s+", " ", "".join(out)).strip()
    return MaskedText(masked=normalized, strings=tuple(strings))


def resolve_placeholder(token: str, strings: tuple[str, ...]) -> str | None:
    """If token is __STR_i__, return the original string; else None."""
    m = re.fullmatch(r"__STR_(\d+)__", token.strip())
    if not m:
        return None
    idx = int(m.group(1))
    if 0 <= idx < len(strings):
        return strings[idx]
    return None
