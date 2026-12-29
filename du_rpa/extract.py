"""Parsing helpers for OCR text coming from the target app. Never invents values."""
from __future__ import annotations

import re
from typing import Any

CN_PRICE = re.compile(r"(?:¥|￥)\s*([0-9][0-9,]*(?:\.[0-9]{1,2})?)")
SALES = re.compile(r"(?:已售|销量|成交|售出|月销|近\d+天销量|总销量)\s*[:：]?\s*([0-9][0-9,\.]*)\s*(件|单|笔|万)?")
DURATION = re.compile(
    r"([0-9]+(?:[.,][0-9]+)?)\s*(秒|分钟|分|小时|时|天|日|周|月|min|mins|hour|hours|day|days|h|d)\s*(?:内)?(?:卖出|售出|成交|卖掉|售罄|卖完|卖出100|售出100|成交100)"
    r"|(?:卖出|售出|成交)\s*(?:100|一百)\s*(?:件|单|双|只)?\s*(?:需|用时|耗时|平均|约)?\s*([0-9]+(?:[.,][0-9]+)?)\s*(秒|分钟|分|小时|时|天|日|周|月|min|mins|hour|hours|day|days|h|d)"
)
UNIT_MAP = {
    "秒": "秒", "分钟": "分钟", "分": "分钟", "小时": "小时", "时": "小时", "天": "天",
    "日": "天", "周": "周", "月": "月", "min": "分钟", "mins": "分钟",
    "hour": "小时", "hours": "小时", "h": "小时", "day": "天", "days": "天", "d": "天",
}


def parse_price(text: str) -> float | None:
    m = CN_PRICE.search(text)
    if not m:
        return None
    return float(m.group(1).replace(",", ""))


def parse_sales(text: str) -> tuple[int | None, str | None]:
    m = SALES.search(text)
    if not m:
        return None, None
    n = float(m.group(1).replace(",", ""))
    if m.group(2) == "万":
        n *= 10000
    return int(round(n)), m.group(0)


def parse_duration(text: str) -> tuple[float | None, str | None, str | None]:
    """Extract an app-displayed exact duration for selling 100 units."""
    m = DURATION.search(text)
    if not m:
        return None, None, None
    val = m.group(1) or m.group(3)
    unit = m.group(2) or m.group(4)
    if val is None or unit is None:
        return None, None, None
    return float(val.replace(",", "")), UNIT_MAP.get(unit.lower(), unit), m.group(0)


def derive_time_for_100(sales_count: int | None, sales_window_days: float | None,
                        raw_label: str | None) -> dict[str, Any]:
    """Transparent derivation from a published sales count over a known window."""
    if sales_count is None or sales_count <= 0 or not sales_window_days:
        return {"value": None, "unit": None, "method": "unavailable", "formula": None}
    days = 100.0 / sales_count * sales_window_days
    if days < 1 / 24:
        val, unit = days * 24 * 60, "分钟"
    elif days < 1:
        val, unit = days * 24, "小时"
    else:
        val, unit = days, "天"
    return {
        "value": round(val, 2),
        "unit": unit,
        "method": "derived",
        "formula": f"100 ÷ {sales_count} × {sales_window_days}天 = {days:.2f}天（基于目标 App 展示：{raw_label or ''}）",
        "raw_fields": [raw_label] if raw_label else [],
    }
