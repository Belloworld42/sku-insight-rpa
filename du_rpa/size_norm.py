"""Canonical apparel size normalization shared across collectors and recovery.

Only evidence-backed aliases are mapped (2XL->XXL, 3XL->XXXL, 均码->OS, F->FREE).
Single-digit tokens '1'/'2'/'3' are deliberately NOT guessed into letter sizes:
no saved screenshot or code comment proves such a mapping (OCR read 'L' as '1').
A garbled token may only be attributed from positional context (the unique
missing slot in an ordered size-row ladder), never from its digit value.
"""
from __future__ import annotations

import re

SIZE_ALIASES = {"2XL": "XXL", "3XL": "XXXL", "均码": "OS", "F": "FREE"}
SIZE_LADDER = ("XXXS", "XXS", "XS", "S", "M", "L", "XL", "XXL", "XXXL")

# Longest tokens first so 'XXXL' wins over 'XL'/'L'.
SIZE_AT_START = re.compile(
    r"^(XXXS|XXS|XXXL|XXL|2XL|3XL|XS|XL|OS|S|M|L|F|FREE|均码)(?=\s|$|[（(])",
    re.I,
)
TAIL_SIZE = re.compile(
    r"-(?:XXXS|XXS|XXXL|XXL|2XL|3XL|XS|XL|S|M|L|OS|均码)$", re.I
)
TAIL_SIZE_GROUP = re.compile(
    r"-(XXXS|XXS|XXXL|XXL|2XL|3XL|XS|XL|S|M|L|OS|均码|\.\.)$", re.I
)
SIZE_TOKEN_RE = re.compile(
    r"^(?:XXXS|XXS|XS|S|M|L|XL|XXL|XXXL|2XL|3XL|OS|均码|F|FREE|[0-9]{2,3})$", re.I
)
SIZE_SUFFIX_RE = re.compile(
    r"(XXXS|XXS|XXXL|XXL|2XL|3XL|XL|XS|OS|L|M|S)\s*$", re.I
)


def canon_size(sz: str | None) -> str:
    u = (sz or "").strip().upper()
    return SIZE_ALIASES.get(u, u) if u else ""


def size_variants(sz: str | None) -> tuple[str, ...]:
    """Accepted raw tokens for a canonical size (e.g. XXXL -> XXXL, 3XL)."""
    c = canon_size(sz)
    if not c:
        return ()
    aliases = tuple(k for k, v in SIZE_ALIASES.items() if v == c)
    return (c,) + aliases
