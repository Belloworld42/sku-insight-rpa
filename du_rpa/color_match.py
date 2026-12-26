"""Strict color-code / color-name matching shared by collectors and offline recovery.

AGENTS.md §4 requires that two labels carrying different `/色号` codes must never
be conflated even when their Chinese prefixes are identical (e.g. 黑色/BLK vs
黑色/Black). When neither side has a code, require the full Chinese name to match.
"""
from __future__ import annotations

import re

_CODE_RE = re.compile(r"/\s*([A-Za-z0-9]{2,8})(?=$|[^A-Za-z0-9])")
_CN_RE = re.compile(r"^([\u4e00-\u9fff]{2,16})")


def _norm(s: str | None) -> str:
    return re.sub(r"\s+", "", (s or "")).upper()


def parse_color(s: str | None) -> tuple[str, str]:
    """Return (full Chinese color name, uppercase color code) from a color label."""
    t = _norm(s)
    cn = _CN_RE.match(t)
    cm = _CODE_RE.search(t)
    return (cn.group(1) if cn else ""), (cm.group(1).upper() if cm else "")


def color_matches(a: str | None, b: str | None) -> bool:
    """Strict color match; extracted from recover_buy_panel_prices for shared use."""
    na, nb = _norm(a), _norm(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    cna, ca = parse_color(a)
    cnb, cb = parse_color(b)
    if ca and cb:
        return ca == cb
    if ca or cb:
        code = ca or cb
        other = nb if ca else na
        # OCR sometimes drops the slash but keeps the code token.
        if re.search(rf"(?:^|[^A-Z0-9]){re.escape(code)}(?:$|[^A-Z0-9])", other):
            return True
    return bool(cna and cnb and cna == cnb)


def color_identity(s: str | None) -> str:
    """Canonical merge key: color code if present, else the full Chinese name."""
    cn, code = parse_color(s)
    if code:
        return f"CODE:{code}"
    if cn:
        return f"CN:{cn}"
    return _norm(s)
