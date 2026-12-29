"""Extract exact 'time to sell 100 units' from the target app's 购买记录 (purchase timeline).

The app's product detail -> 最近购买 / 购买记录 panel lists real transactions with
relative timestamps (e.g. 47秒前, 32分钟前, 1小时前, 2天前). The timestamp of the
100th most recent transaction is a precise, verifiable measure of how long the SKU
took to sell 100 units. Nothing is extrapolated or invented.
"""
from __future__ import annotations

import re
from typing import Any

from .core import AppDriver, now_iso

TIME_RE = re.compile(r"^(\d+(?:\.\d+)?)\s*(秒|分钟|分|小时|时|天|日)前$")
UNIT_HOURS = {"秒": 1 / 3600, "分钟": 1 / 60, "分": 1 / 60, "小时": 1, "时": 1, "天": 24, "日": 24}
UNIT_CN = {"秒": "秒", "分钟": "分钟", "分": "分钟", "小时": "小时", "时": "小时", "天": "天", "日": "天"}


def parse_relative_time(text: str) -> tuple[float, str, str] | None:
    m = TIME_RE.match(text.strip())
    if not m:
        return None
    val, unit = float(m.group(1)), m.group(2)
    return val, UNIT_CN[unit], m.group(0)


def to_hours(val: float, unit: str) -> float:
    inv = {"秒": 1 / 3600, "分钟": 1 / 60, "小时": 1, "天": 24, "分钟前": 1 / 60}
    return val * inv.get(unit, 1.0)


def read_rows(d: AppDriver) -> list[dict[str, Any]]:
    """Parse visible purchase rows from the current OCR result.

    The timeline list has four columns: buyer | variant | price | relative time.
    Relative-time boxes anchor each row; variant and price are matched by y proximity.
    """
    items = d.last_items
    rows: dict[int, dict[str, Any]] = {}
    # Two passes: OCR boxes are not guaranteed to be in y order, so anchor all
    # rows by their relative-time column first, then attach variant/price by y.
    for it in items:
        if it.y < 890 or it.x <= 1800:  # purchase list starts below chart (~450 display pts = 900 px)
            continue
        rel = parse_relative_time(it.text)
        if not rel:
            continue
        key = int(round(it.y / 20) * 20)
        row = rows.setdefault(key, {"y": it.y, "time_raw": it.text, "value": rel[0], "unit": rel[1],
                                    "hours": to_hours(rel[0], rel[1]), "variant": "", "price": None})
        row["time_raw"] = it.text
        row["value"], row["unit"], row["hours"] = rel[0], rel[1], to_hours(rel[0], rel[1])
        row["y"] = it.y
    for it in items:
        if it.y < 890 or not rows:
            continue
        best = min(rows, key=lambda k: abs(rows[k]["y"] - it.y))
        if abs(rows[best]["y"] - it.y) > 30:
            continue
        row = rows[best]
        pm = re.match(r"^[¥￥]\s?([0-9][0-9,]*(?:\.[0-9]+)?)$", it.text.strip())
        if pm and 1300 <= it.x <= 1600:
            row["price"] = float(pm.group(1).replace(",", ""))
        elif 600 <= it.x < 1300 and not it.text.startswith("购买记录") and "仅展示" not in it.text:
            if not row["variant"] or len(it.text) > len(row["variant"]):
                row["variant"] = it.text
    return [rows[k] for k in sorted(rows) if "time_raw" in rows[k]]


def last_visible_time(items: list[Any]) -> dict[str, Any] | None:
    """Return the bottom-most relative-time OCR box (the 100th row when the 100-row note is shown)."""
    cands = []
    for it in items:
        if it.y < 890 or it.x < 1800:
            continue
        rel = parse_relative_time(it.text)
        if rel:
            cands.append((it.y, {"time_raw": it.text, "value": rel[0], "unit": rel[1],
                                 "hours": to_hours(rel[0], rel[1]), "y": it.y}))
    return max(cands, key=lambda x: x[0])[1] if cands else None


def collect_timeline(d: AppDriver, target: int = 100, max_scrolls: int = 12,
                     label: str = "timeline") -> dict[str, Any]:
    """Scroll the purchase list and reconstruct the first `target` transactions."""
    all_rows: list[dict[str, Any]] = []
    stall = 0
    prev_sig: tuple[Any, ...] | None = None
    for page in range(max_scrolls):
        items = d.see(f"{label}_p{page:02d}")
        page_rows = read_rows(d)
        sig = tuple(r["time_raw"] for r in page_rows)
        # overlap dedup: find longest suffix of all_rows matching prefix of page_rows
        overlap = 0
        for n in range(min(12, len(all_rows), len(page_rows)), 0, -1):
            if all_rows[-n:] == page_rows[:n]:
                overlap = n
                break
        all_rows.extend(page_rows[overlap:])
        if len(all_rows) >= target or (page_rows and page_rows[-1]["hours"] >= 24 * 30):
            break
        if sig == prev_sig:
            stall += 1
            if stall >= 2:
                break
        else:
            stall = 0
        prev_sig = sig
        d.drag(1000, 1450, 1000, 650, steps=25)
    return {
        "collected_at": now_iso(),
        "row_count": len(all_rows),
        "rows": all_rows[:target],
        "source": "目标电商 App 商品详情页 → 最近购买 → 购买记录（真实成交时间戳）",
    }
