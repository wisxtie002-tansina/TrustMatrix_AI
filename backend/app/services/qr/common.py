"""Shared helpers for the Phase 13 QR engine: indicators, safe display escaping, small string utilities.

Nothing here performs I/O. Indicators are plain dictionaries so every module produces the same shape.
"""

import unicodedata
from typing import Any

SEVERITY_POINTS = {"info": 0, "low": 10, "medium": 30, "high": 60}
SEVERITY_RANK = {"info": 0, "low": 1, "medium": 2, "high": 3}

MAX_DISPLAY_CHARS = 2048
MAX_EVIDENCE_CHARS = 300

# Bidirectional overrides/isolates and zero-width characters are used to disguise text and links.
BIDI_AND_INVISIBLE = frozenset(
    [0x200B, 0x200C, 0x200D, 0x200E, 0x200F, 0x2060, 0xFEFF, 0x061C]
    + list(range(0x202A, 0x202F))
    + list(range(0x2066, 0x206A))
)


def make_indicator(code: str, severity: str, title: str, evidence: str, explanation: str, *,
                   source: str, limitation: str | None = None) -> dict[str, Any]:
    if severity not in SEVERITY_POINTS:
        raise ValueError(f"Unknown severity {severity!r}")
    return {
        "code": code,
        "severity": severity,
        "points": SEVERITY_POINTS[severity],
        "title": title,
        "evidence": escape_for_display(evidence, limit=MAX_EVIDENCE_CHARS),
        "explanation": explanation,
        "limitation": limitation,
        "source": source,
    }


def is_hidden_char(ch: str) -> bool:
    if ord(ch) in BIDI_AND_INVISIBLE:
        return True
    return unicodedata.category(ch) in ("Cc", "Cf", "Zl", "Zp", "Co", "Cs")


def hidden_chars(text: str) -> list[str]:
    """Distinct hidden/control characters in `text`, as `U+XXXX` codes (tab/newline excluded)."""
    seen: list[str] = []
    for ch in text:
        if ch in "\t\n\r":
            continue
        if is_hidden_char(ch):
            code = f"U+{ord(ch):04X}"
            if code not in seen:
                seen.append(code)
    return seen


def escape_for_display(text: str, *, limit: int = MAX_DISPLAY_CHARS) -> str:
    """Make hidden characters visible (e.g. `⟦U+202E⟧`) and cap the length; never alters other text."""
    out: list[str] = []
    for ch in text or "":
        if ch in "\n\t":
            out.append(ch)
        elif ch == "\r":
            continue
        elif is_hidden_char(ch):
            out.append(f"⟦U+{ord(ch):04X}⟧")
        else:
            out.append(ch)
        if len(out) >= limit:
            out.append("…")
            break
    return "".join(out)


def levenshtein(a: str, b: str, *, cap: int = 3) -> int:
    """Edit distance, stopping early once it exceeds `cap` (returns cap + 1)."""
    if abs(len(a) - len(b)) > cap:
        return cap + 1
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i] + [0] * len(b)
        best = cur[0]
        for j, cb in enumerate(b, 1):
            cur[j] = min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb))
            best = min(best, cur[j])
        if best > cap:
            return cap + 1
        prev = cur
    return prev[-1]


def mask_secret(value: str | None) -> str | None:
    """Fixed-width mask: reveals neither content nor length."""
    if value is None or value == "":
        return None
    return "••••••••"


def mask_identifier(value: str | None, keep: int = 4) -> str | None:
    """Mask an account-style identifier, keeping only the last `keep` characters."""
    if not value:
        return None
    if len(value) <= keep:
        return "•" * len(value)
    return "•" * min(len(value) - keep, 8) + value[-keep:]
