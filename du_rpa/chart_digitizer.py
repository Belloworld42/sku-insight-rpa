"""Digitize the price-history line plotted in the target app's 价格趋势 chart.

Calibrates y (price) and x (date) from OCR'd axis tick labels, then samples the
actual teal trend line pixels from the screenshot. The output is real app data
with a documented ±1~3 CNY digitization precision; no values are invented.
"""
from __future__ import annotations

import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from PIL import Image

from .core import OcrItem

Y_TICK = re.compile(r"^¥\s?([0-9][0-9,]*)$")
X_TICK = re.compile(r"^([0-9]{1,2})\.([0-9]{1,2})$")


def _linear_fit(pairs: list[tuple[float, float]]) -> tuple[float, float]:
    n = len(pairs)
    sx = sum(x for x, _ in pairs)
    sy = sum(y for _, y in pairs)
    sxx = sum(x * x for x, _ in pairs)
    sxy = sum(x * y for x, y in pairs)
    m = (n * sxy - sx * sy) / (n * sxx - sx * sx)
    b = (sy - m * sx) / n
    return m, b


def _drop_y_outliers(y_ticks: list[tuple[float, float]]) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    """Remove OCR-garbled y-axis tick labels using linear consistency.

    The target app's y-axis ticks are evenly spaced in price; a misread digit (e.g. 268 -> 2268)
    would otherwise skew the linear fit by hundreds of CNY. Keep dropping the single
    worst residual only while it clearly exceeds the median tick step.
    """
    ticks = sorted(y_ticks)
    dropped: list[tuple[float, float]] = []
    while len(ticks) >= 4:
        steps = [abs(ticks[i + 1][1] - ticks[i][1]) for i in range(len(ticks) - 1)]
        med_step = sorted(steps)[len(steps) // 2]
        tol = max(8.0, 0.25 * med_step)
        m, b = _linear_fit([(y, p) for y, p in ticks])
        residuals = [abs(p - (m * y + b)) for y, p in ticks]
        worst = max(range(len(ticks)), key=lambda i: residuals[i])
        if residuals[worst] > tol:
            dropped.append(ticks.pop(worst))
        else:
            break
    return ticks, dropped


def digitize(img_path: Path, items: list[OcrItem], ref_year: int,
             step_days: int | None = None, max_points: int = 40,
             max_date: date | None = None,
             window_days: int | None = None) -> dict[str, Any]:
    im = Image.open(img_path).convert("RGB")
    y_ticks: list[tuple[float, float]] = []
    x_ticks: list[tuple[float, float]] = []
    for it in items:
        m = Y_TICK.match(it.text.strip())
        if m and it.x < 130 and 550 < it.y < 900:
            y_ticks.append((it.y + it.h / 2, float(m.group(1).replace(",", ""))))
            continue
        d = X_TICK.match(it.text.strip())
        if d and 780 < it.y < 900 and it.x > 60:
            mo, dy = int(d.group(1)), int(d.group(2))
            try:
                x_ticks.append((it.x + it.w / 2, date(ref_year, mo, dy).toordinal()))
            except ValueError:
                pass
    if len(y_ticks) < 2:
        return {"points": [], "status": "axis_not_found", "method": None}
    x_from_window = False
    if len(x_ticks) < 2:
        # 部分窗口只渲染价格刻度而不显示日期刻度；仅当界面明确选中「90天」
        # 且传入 window_days 时，才按窗口首尾日期线性映射真实折线像素。
        if not (window_days and max_date):
            return {"points": [], "status": "axis_not_found", "method": None}
        x_from_window = True

    y_ticks, dropped_y = _drop_y_outliers(y_ticks)
    # 同一刻度位可能被 OCR 重复识别，去重避免线性拟合被近邻重复点拉偏
    x_ticks.sort()
    x_dedup: list[tuple[float, float]] = []
    for x, o in x_ticks:
        if x_dedup and abs(x - x_dedup[-1][0]) < 25:
            continue
        x_dedup.append((x, o))
    x_ticks = x_dedup

    # price = my * y + by ; ordinal = mx * x + bx
    my, by = _linear_fit([(y, p) for y, p in y_ticks])
    y_min = min(y for y, _ in y_ticks)
    y_max = max(y for y, _ in y_ticks)
    if x_from_window:
        x_min, x_max = 20.0, float(im.width - 20)
        mx = (window_days - 1) / (x_max - x_min)
        bx = max_date.toordinal() - (window_days - 1) - mx * x_min
    else:
        mx, bx = _linear_fit([(x, o) for x, o in x_ticks])
        x_min = min(x for x, _ in x_ticks)
        x_max = max(x for x, _ in x_ticks)

    # Collect teal trend-line pixels inside the plot rectangle
    col_y: dict[int, list[int]] = {}
    for x in range(int(x_min) + 30, int(x_max) + 20):
        for y in range(int(y_min) - 30, int(y_max) + 20):
            r, g, b = im.getpixel((x, y))
            if g > 130 and b > 125 and r < 150 and g > r + 25 and abs(g - b) < 50:
                col_y.setdefault(x, []).append(y)
    means = {x: sum(vs) / len(vs) for x, vs in col_y.items()}
    if len(means) < 20:
        return {"points": [], "status": "line_not_found", "method": None}

    xs = sorted(means)
    lo_ord, hi_ord = mx * xs[0] + bx, mx * xs[-1] + bx
    if max_date is not None:
        hi_ord = min(hi_ord, max_date.toordinal())
    if step_days is None:
        span = hi_ord - lo_ord
        step_days = max(1, round(span / 30))
    points: list[dict[str, Any]] = []
    n_steps = int((hi_ord - lo_ord) / step_days)
    n_steps = max(1, min(n_steps, max_points - 1))
    for i in range(n_steps + 1):
        ord_val = lo_ord + (hi_ord - lo_ord) * i / n_steps
        x_target = (ord_val - bx) / mx
        near = [k for k in xs if abs(k - x_target) <= 14]
        if not near:
            continue
        x_pick = min(near, key=lambda k: abs(k - x_target))
        price = round(my * means[x_pick] + by)
        points.append({"date": date.fromordinal(round(ord_val)).isoformat(), "price": price})
    return {
        "points": points,
        "status": "digitized",
        "method": ("从目标电商 App「价格趋势」折线图真实像素数字化提取，按真实 y 轴刻度与"
                   + ("90 天窗口首尾" if x_from_window else "x 轴日期刻度")
                   + "线性校准（误差约 ±1~3 元）"),
        "y_axis": [{"label": p, "py": y} for y, p in y_ticks],
        "dropped_y_ticks": [{"label": p, "py": y} for y, p in dropped_y],
        "x_axis": ([{"label": date.fromordinal(o).isoformat(), "px": x} for x, o in x_ticks]
                   if not x_from_window else [
                       {"label": (max_date - timedelta(days=window_days - 1)).isoformat(), "px": x_min},
                       {"label": max_date.isoformat(), "px": x_max}]),
    }
