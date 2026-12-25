"""Dewu apparel (color/pattern × size) variant-level RPA collector.

Verified app display logic on 巴塔哥尼亚 / Patagonia (2026-12-24, DUApp v6.7.1):
1. Brand search sorted by 销量 -> product cards (SPU level), same as cosmetics.
2. Apparel detail page has a color-swatch strip at the bottom-left of the image
   pane with an entry like "107款 >" (fixed window coord ~940,1366).
3. That opens a series popup with a filter row (尺码/领型/版型/功能/衣长/厚度)
   and sort tabs 综合 | 价格 | 销量 | 新品 at y≈681 (different from cosmetics y≈464).
   Cards are 4 columns of 颜色/花样 + 价格, with NO sales badge; the card order
   after clicking 销量 is the authoritative sales ranking.
4. Detail -> 最近购买 opens a bottom sheet whose top chip row lists
   "颜色/色号-尺码" combinations (e.g. 石洗灰/STH-XS, ...-M) + "更多 >" at x≈1998.
5. "更多 >" opens a 选择规格 panel with a single 颜色 grid; selecting the target
   color and pressing 确定 rewrites the chip row to that color's size variants.
6. Clicking one "颜色-尺码" chip filters BOTH the purchase records and the
   price-trend chart. Scrolling to the end shows "仅展示最近100条购买记录";
   the 100th row's relative time is the exact time to sell 100 units of that
   exact color×size SKU.

All values come from real screenshots + Apple Vision OCR; no synthetic values.
"""
from __future__ import annotations

import json
import re
import time
from datetime import date
from pathlib import Path
from typing import Any

from .collector import _back, _click_px, _close_sheet, open_card, parse_cards, search_brand
from .core import AppDriver, OcrItem, RUNS, now_iso, extract_trend_prices
from .sales_velocity import read_rows
from .variant_collector import (
    PRICE_RE, _collect_filtered_timeline, _digitize_chart, _open_series_popup,
    _texts, read_detail_price,
)

TODAY = date.today()
GENDER_RE = re.compile(r"(男款|女款|情侣|中性|儿童|大童|男士|女士|男女同款)")
CHIP_SIZE_RE = re.compile(r"^(.+?)\s*-\s*([A-Za-z0-9.]+)$")
BRAND_ALIASES = {
    "巴塔哥尼亚": ("巴塔哥尼亚", "patagonia"),
    "耐克": ("耐克", "nike"),
    "阿迪达斯": ("阿迪达斯", "adidas"),
    "新百伦": ("新百伦", "new balance"),
    "拉夫劳伦": ("拉夫劳伦", "ralph lauren", "polo ralph"),
    "chanel": ("chanel", "香奈儿"),
    "香奈儿": ("chanel", "香奈儿"),
    "dior": ("dior", "迪奥"),
    "迪奥": ("dior", "迪奥"),
    "lv": ("louis vuitton", "路易威登", "lv"),
    "路易威登": ("louis vuitton", "路易威登", "lv"),
}
PROMO_TITLE_WORDS = ("多款可选", "送礼物", "好评榜", "热卖榜")
SALES_NOTE = (
    "得物服装系列弹窗细分卡片仅展示颜色/花样与价格，不显示『x人付款』数值；"
    "按『销量』排序后的第 1 张卡片即为该系列细分销量第 1 名（不估算销量数字）。"
)


def brand_tokens(brand: str) -> tuple[str, ...]:
    key = brand.strip().lower()
    return BRAND_ALIASES.get(key, (brand.strip().lower(),))


def matches_brand(text: str, tokens: tuple[str, ...]) -> bool:
    low = text.lower()
    return any(tok in low for tok in tokens)


def detect_gender(text: str | None) -> str | None:
    if not text:
        return None
    m = GENDER_RE.search(text)
    return m.group(1) if m else None


def parse_apparel_series_cards(items: list[OcrItem]) -> list[dict[str, Any]]:
    """Parse the 4-column color/pattern grid inside the apparel series popup."""
    cells: dict[tuple[int, int], dict[str, Any]] = {}
    skip = ("热门系列", "综合", "价格", "销量", "新品", "尺码", "领型", "版型",
            "功能", "衣长", "厚度", "去发布", "对比", "降价提醒", "商家竞价")
    for it in items:
        if it.conf < 0.25 or not (600 <= it.x <= 1480 and 780 <= it.y <= 1260):
            continue
        t = it.text.strip()
        if not t or any(w in t for w in skip):
            continue
        col = min(3, max(0, int((it.x - 615) / 208)))
        row = 0 if it.y < 1030 else 1
        c = cells.setdefault((row, col), {"row": row, "col": col, "name": "",
                                          "name_y": 9999.0, "price": None, "price_text": "",
                                          "sales_label": "", "sales_count": None, "size": ""})
        pm = PRICE_RE.search(t)
        if pm and (t.startswith("¥") or t.startswith("￥") or t.startswith("~")):
            val = float(pm.group(1).replace(",", ""))
            if val >= 10:
                c["price"] = val
                c["price_text"] = t
                continue
        if "人付款" in t and "¥" not in t:
            continue
        if it.y < c["name_y"] and len(t) <= 45:
            c["name"] = t
            c["name_y"] = it.y
    return [cells[k] for k in sorted(cells) if cells[k]["name"] or cells[k]["price"] is not None]


def _open_apparel_series(d: AppDriver, tag: str) -> dict[str, Any]:
    """Open apparel series popup from detail page, sort by 销量, return cards."""
    items = d.see(f"{tag}_detail", retries=2)
    entry = None
    for it in items:
        if it.conf >= 0.2 and 1280 <= it.y <= 1420 and re.search(r"(?:[0-9]+\s*(?:款|颜色|色号)|款式)\s*[>＞]", it.text):
            entry = it
            break
    if not entry:
        # The tiny 'N款 >' pill is often missed by full-screen OCR; zoom its strip.
        d.ocr_zoomed((0, 1250, 1100, 1450), scale=3)
        for it in d.last_items:
            if it.conf >= 0.2 and 1280 <= it.y <= 1420 and re.search(r"[0-9]+\s*(?:款|颜色|色号)\s*[>＞]", it.text):
                entry = it
                break
    if entry:
        d.click(entry.center[0], entry.center[1], pause=0.9)
    else:
        _click_px(d, 955, 1342)
        time.sleep(0.9)
    def _is_series_popup(items: list[OcrItem]) -> bool:
        blob = " ".join(i.text for i in items)
        if any(k in blob for k in ("热门系列", "尺码", "筛选了", "请选择不同款式")):
            return True
        # Compact apparel color popups merge the sort row into one OCR box
        # ("综合｜价格 销量 新品") and show >= 3 price tags in the card grid.
        tab_row = any(i.conf >= 0.2 and 580 <= i.x <= 1250 and 380 <= i.y <= 740
                      and "综合" in i.text and ("销量" in i.text or "价格" in i.text)
                      for i in items)
        prices = sum(1 for i in items if i.conf >= 0.2 and 600 <= i.x <= 1480
                     and 640 <= i.y <= 1300 and "¥" in i.text)
        return tab_row and prices >= 3

    sitems = d.see(f"{tag}_series", retries=3)
    popped = _is_series_popup(sitems)
    if not popped:
        _click_px(d, 985, 1345)
        time.sleep(0.9)
        sitems = d.see(f"{tag}_series_retry", retries=3)
        popped = _is_series_popup(sitems)
    if not popped:
        return {"ok": False, "reason": "未弹出服装系列弹窗", "shot": str(d.last_shot), "cards": []}
    # Sort-bar height differs by popup type: wide jacket popups have 销量 at y≈681,
    # narrow T-shirt popups at y≈600, beanie 款式 popup at y≈452 (x≈1128).
    tab = None
    for it in sitems:
        if it.conf >= 0.2 and it.text.strip() == "销量" and 380 <= it.y <= 740 and 580 <= it.x <= 1250:
            tab = it
            break
    compact = not any(k in " ".join(i.text for i in sitems)
                      for k in ("热门系列", "尺码", "筛选了"))
    if compact:
        # Compact color popups open already sorted by 销量; tapping the small
        # 销量 tab often misses and dismisses the popup instead.
        sales_items = sitems
    else:
        if tab:
            d.click(tab.center[0], tab.center[1], pause=0.7)
        elif any("筛选了" in i.text for i in sitems):
            _click_px(d, 790, 600)
            time.sleep(0.7)
        else:
            _click_px(d, 800, 681)
            time.sleep(0.7)
        sales_items = d.see(f"{tag}_series_sales", retries=3)
        if not _is_series_popup(sales_items):
            # A mistimed tab tap dismissed the popup; reopen without re-tapping.
            if entry:
                d.click(entry.center[0], entry.center[1], pause=0.9)
            else:
                _click_px(d, 955, 1342)
                time.sleep(0.9)
            sales_items = d.see(f"{tag}_series_reopen", retries=3)
    if not _is_series_popup(sales_items):
        return {"ok": False, "reason": "未弹出服装系列弹窗", "shot": str(d.last_shot), "cards": []}
    cards = parse_apparel_series_cards(sales_items)
    return {
        "ok": True,
        "entry_text": entry.text if entry else "N款 >",
        "series_shot": str(d.last_shot),
        "cards": cards,
    }


def _click_apparel_color_card(d: AppDriver, card: dict[str, Any], tag: str) -> None:
    x = 615 + card["col"] * 208 + 100
    y = 890 if card["row"] == 0 else 1140
    _click_px(d, x, y)
    time.sleep(0.8)
    d.see(f"{tag}_color_picked", retries=2)


ALPHA_SIZE_ORDER = ("XS", "S", "M", "L", "XL", "XXL", "XXXL")


def _hot_size_by_records(d: AppDriver, color_key: str, tag: str) -> tuple[str | None, dict[str, int]]:
    """Find the hottest size by counting real purchases in the first 100 records.

    Some apparel items (e.g. 复古Logo长袖T恤) show size chips in alphabetical
    order rather than hot-selling order. Counting variants in the purchase list
    gives an objective, non-fabricated ranking of sizes for that color.
    """
    all_rows: list[dict[str, Any]] = []
    stall = 0
    prev_sig: tuple[Any, ...] | None = None
    for page in range(12):
        items = d.see(f"{tag}_hot{page:02d}", retries=2)
        rows = read_rows(d)
        sig = tuple(r["time_raw"] for r in rows)
        overlap = 0
        for n in range(min(10, len(all_rows), len(rows)), 0, -1):
            if [r["time_raw"] for r in all_rows[-n:]] == [r["time_raw"] for r in rows[:n]]:
                overlap = n
                break
        all_rows.extend(rows[overlap:])
        if any("仅展示最近100条" in i.text for i in items):
            break
        if sig == prev_sig:
            stall += 1
            if stall >= 2:
                break
        else:
            stall = 0
        prev_sig = sig
        d.drag(1000, 1450, 1000, 650, steps=25)
        time.sleep(0.3)
    counts: dict[str, int] = {}
    for r in all_rows:
        v = (r.get("variant") or "").strip()
        if color_key and color_key.lower() not in v.lower():
            continue
        m = re.search(r"(XXXL|XXL|XL|XS|L|M|S)\s*$", v, re.I)
        if m:
            sz = m.group(1).upper()
            counts[sz] = counts.get(sz, 0) + 1
    best = max(counts, key=counts.get) if counts else None
    return best, counts


def _sheet_chips(items: list[OcrItem]) -> list[dict[str, str]]:
    """Parse the horizontal '颜色-尺码' / '颜色-OS' chip row of the 最近购买 sheet."""
    chips = []
    for it in items:
        if it.conf >= 0.2 and 440 <= it.y <= 520:
            t = it.text.strip()
            m = CHIP_SIZE_RE.match(t)
            if m:
                chips.append({"x": it.x, "cx": it.center[0], "cy": it.center[1],
                              "text": t, "color": m.group(1).strip(), "size": m.group(2).strip()})
    return sorted(chips, key=lambda c: c["x"])


def _sheet_chips_zoom(d: AppDriver, tag: str) -> list[dict[str, str]]:
    """Zoom-OCR the chip row to recover truncated color×size chip labels."""
    if not d.last_shot:
        return []
    from PIL import Image, ImageEnhance, ImageOps
    from .core import run_core
    p = Path(d.last_shot)
    im = Image.open(p).convert("L")
    box = (0, 425, 2048, 540)
    crop = ImageOps.autocontrast(im.crop(box), cutoff=1)
    crop = ImageEnhance.Contrast(crop).enhance(1.8).resize(
        ((box[2] - box[0]) * 2, (box[3] - box[1]) * 2), Image.LANCZOS)
    zpath = p.with_name(p.stem + "_chipzoom.png")
    crop.save(zpath)
    res = run_core("ocr", str(zpath), timeout=120)
    scale = 2.0
    items = [OcrItem(str(i["text"]), float(i["conf"]),
                     box[0] + float(i["x"]) / scale, box[1] + float(i["y"]) / scale,
                     float(i["w"]) / scale, float(i["h"]) / scale)
             for i in res.get("items", [])]
    return _sheet_chips(items)


def _sheet_open_ok(items: list[OcrItem]) -> bool:
    """Only the bottom sheet shows the trend title / 100-note / purchase rows.

    Do NOT require the horizontal chip row to be visible: after scrolling down
    through purchase records the chip row leaves the screen, but the sheet is
    still open and its horizontal scroll position must be preserved.
    """
    blob = " ".join(i.text for i in items)
    if any(k in blob for k in ("得物价格趋势", "仅展示最近100条", "鉴别记录", "购买记录")):
        return True
    return (any("最近购买" in i.text and i.y < 430 for i in items)
            and any("商家竞价" in i.text or i.text.strip() == "全部" for i in items))


def _ensure_sheet_open(d: AppDriver, tag: str) -> bool:
    """Reopen the 最近购买 bottom sheet if a sideways swipe dismissed it."""
    if _sheet_open_ok(d.last_items):
        return True
    hit = d.find("最近购买") or d.find("分钟前购买")
    if not hit:
        return False
    d.click(hit.center[0], hit.center[1], pause=0.75)
    items = d.see(f"{tag}_sheet_reopen", retries=2)
    return _sheet_open_ok(items)


def _chip_belongs_to_color(chip_color: str, color_name: str) -> bool:
    """Match a '颜色/色号' chip to a series color card by Chinese prefix or code."""
    parts = re.split(r"[/（(]", color_name.lower())
    cn = parts[0].strip()
    code = parts[1].strip() if len(parts) > 1 else ""
    cc = chip_color.lower()
    if code and re.search(rf"(?:^|[^a-z0-9]){re.escape(code)}(?:$|[^a-z0-9])", cc):
        return True
    return bool(cn) and cn[:2] in cc


def _pick_color_and_size(d: AppDriver, color_name: str, tag: str,
                         select_size: bool = True) -> dict[str, Any]:
    """Choose color in 选择规格 panel, confirm, and enumerate its size chips.

    With `select_size=False` no size chip is clicked: the caller iterates every
    size chip for that color. Narrow '款式' popups (e.g. beanies, color-OS) have
    no 选择规格 panel; their chip row directly lists all color-size variants and
    is returned as `direct_chips`.
    """
    out: dict[str, Any] = {"color": None, "size": None, "chip": None, "color_shot": None,
                           "chip_shot": None, "chips": [], "direct_chips": []}
    initial = d.last_items or []
    direct = _sheet_chips(initial)
    panel = d.see(f"{tag}_specpanel", retries=2)
    if not any("选择规格" in i.text for i in panel):
        _click_px(d, 1998, 482)
        time.sleep(0.7)
        panel = d.see(f"{tag}_specpanel_retry", retries=2)
    if not any("选择规格" in i.text for i in panel):
        if len(direct) >= 2:
            out["direct_chips"] = direct
            out["available_sizes"] = [c["size"] for c in direct]
            out["color_shot"] = str(d.last_shot)
            return out
        out["error"] = "未打开服装选择规格面板"
        return out
    color_key = re.sub(r"^.*?[:：]", "", re.sub(r"/.*$", "", color_name)).strip()
    code_m = re.search(r"/([A-Za-z0-9]{2,6})", color_name)
    code = code_m.group(1) if code_m else ""
    matches = []
    for it in panel:
        if it.conf >= 0.2 and 780 <= it.y <= 1400:
            t = it.text.strip()
            if "¥" in t or len(t) > 45:
                continue
            if (color_key and color_key in t) or (code and code in t) or (color_key and t.startswith(color_key[:2]) and len(color_key) >= 2):
                matches.append(it)
    if not matches:
        out["error"] = f"选择规格面板未找到颜色『{color_name}』"
        return out
    matches.sort(key=lambda x: (0 if color_key and color_key in x.text else 1, x.y))
    hit = matches[0]
    d.click(hit.center[0], hit.center[1], pause=0.45)
    out["color"] = hit.text.strip()
    d.see(f"{tag}_color_selected", retries=2)
    _click_px(d, 1024, 1529)  # 确定
    time.sleep(0.8)
    chips_items = d.see(f"{tag}_size_chips", retries=2)
    out["color_shot"] = str(d.last_shot)
    chips = []
    for it in chips_items:
        if it.conf >= 0.2 and 450 <= it.y <= 515:
            t = it.text.strip()
            m = CHIP_SIZE_RE.match(t)
            if m:
                chips.append({"x": it.x, "cx": it.center[0], "cy": it.center[1],
                              "text": t, "color": m.group(1).strip(), "size": m.group(2).strip()})
    chips.sort(key=lambda c: c["x"])
    out["available_sizes"] = [c["size"] for c in chips]
    # Some apparel detail sheets list all color×size chips in alphabetical size
    # order instead of hot-selling order. Detect that case and rank by real
    # purchase-record frequency for the chosen color.
    same_color = [c for c in chips if _chip_belongs_to_color(c["color"], color_name)]
    sizes_seq = [c["size"].upper() for c in same_color]
    alpha_idx = [ALPHA_SIZE_ORDER.index(s) for s in sizes_seq if s in ALPHA_SIZE_ORDER]
    is_alpha = (len(same_color) >= 5 and len(alpha_idx) >= 5
                and alpha_idx == sorted(alpha_idx))
    if is_alpha:
        color_key = re.sub(r"/.*$", "", color_name).strip()
        hot_size, counts = _hot_size_by_records(d, color_key, tag)
        print(f"  [size-rank] {color_name} chips 按字母序，按真实成交统计: {counts} -> {hot_size}", flush=True)
        out["size_selection_note"] = (
            f"该商品购买记录 chips 按尺码字母序展示，按最近100条真实成交统计 "
            f"{color_name} 各尺码频次 {counts}，选定热卖尺码 {hot_size}。"
        )
        if hot_size:
            same_color.sort(key=lambda c: 0 if c["size"].upper() == hot_size.upper() else 1)
            chips = same_color + [c for c in chips if c not in same_color]
        # Statistics scrolled the sheet; reopen it so the chart is visible again.
        _close_sheet(d)
        time.sleep(0.35)
        items_detail = d.see(f"{tag}_reopen", retries=2)
        hit = next((i for i in items_detail if "最近购买" in i.text or "分钟前购买" in i.text), None)
        if hit:
            d.click(hit.center[0], hit.center[1], pause=0.75)
            chips_items = d.see(f"{tag}_size_chips_reopen", retries=2)
            out["color_shot"] = str(d.last_shot)
    # All size chips for the selected color (deduplicated by size, kept in UI order)
    seen_sizes: set[str] = set()
    size_chips: list[dict[str, str]] = []
    for c in same_color:
        key = c["size"].upper()
        if key not in seen_sizes:
            seen_sizes.add(key)
            size_chips.append(c)
    out["chips"] = size_chips
    out["all_chips"] = chips
    if not select_size:
        out["chip_shot"] = str(d.last_shot)
        return out
    # Dewu lists size chips in hot-selling order; skip cold/out-of-stock sizes
    # that have no recent transactions before locking onto the target SKU.
    for idx, pick in enumerate(chips[:4]):
        d.click(pick["x"] + 60, 482, pause=0.65)
        cur = d.see(f"{tag}_sku_filtered" if idx == 0 else f"{tag}_sku_filtered{idx}", retries=2)
        if read_rows(d) or any("仅展示最近100条" in i.text for i in cur):
            out["size"] = pick["size"]
            out["chip"] = pick["text"]
            out["size_order_in_color"] = idx + 1
            break
    out["chip_shot"] = str(d.last_shot)
    return out


def _scroll_sheet_top(d: AppDriver, tag: str) -> list[dict[str, str]]:
    """Keep the 最近购买 chip row visible without pulling the sheet into dismissal."""
    for _ in range(6):
        if not _ensure_sheet_open(d, f"{tag}_chk"):
            return []
        items = d.last_items or []
        chips = _sheet_chips(items)
        if chips and any(k in " ".join(i.text for i in items)
                         for k in ("得物价格趋势", "购买记录", "仅展示最近100条")):
            return chips
        # Short drag: a long downward pull dismisses the bottom sheet on Dewu.
        d.drag(1000, 850, 1000, 1150, steps=14)
        time.sleep(0.25)
        d.see(f"{tag}_scrolltop", retries=1)
        if not _sheet_open_ok(d.last_items):
            _ensure_sheet_open(d, f"{tag}_reopen")
    return _sheet_chips(d.last_items)


def _samples_match_chip(samples: list[dict[str, Any]], chip: dict[str, str]) -> bool:
    """Reject mixed-scope ('全部') data: purchase rows must match the clicked chip."""
    if not samples:
        return False
    size = (chip.get("size") or "").upper()
    color = (chip.get("color") or "").lower()
    parts = re.split(r"[/（(]", color)
    color_key = parts[0].strip()[:2]
    color_code = parts[1].strip() if len(parts) > 1 else ""
    hits = 0
    for r in samples:
        v = (r.get("variant") or "").lower()
        size_ok = (bool(re.search(rf"(?:^|[^a-z0-9]){re.escape(size.lower())}(?:$|[^a-z0-9])", v))
                   if size and size != "OS" else ("os" in v))
        color_ok = (not color_key) or (color_key in v) or (bool(color_code) and color_code in v)
        if size_ok and color_ok:
            hits += 1
    return hits >= max(1, int(len(samples) * 0.75))


def _zoom_variant_texts(shot_path: str | None) -> list[str]:
    """Zoom-OCR the purchase-record variant column (faint mixed CJK/code text)."""
    if not shot_path:
        return []
    from PIL import Image, ImageEnhance, ImageOps
    from .core import run_core
    p = Path(shot_path)
    if not p.exists():
        return []
    im = Image.open(p).convert("L")
    box = (550, 900, 1300, 1500)
    crop = ImageOps.autocontrast(im.crop(box), cutoff=1)
    crop = ImageEnhance.Contrast(crop).enhance(2.0).resize(
        ((box[2] - box[0]) * 3, (box[3] - box[1]) * 3), Image.LANCZOS)
    zpath = p.with_name(p.stem + "_varzoom.png")
    crop.save(zpath)
    res = run_core("ocr", str(zpath), timeout=120)
    return [str(i["text"]).strip() for i in res.get("items", [])
            if float(i.get("conf", 0)) >= 0.25 and re.search(r"(XL|XXL|XS|OS|L|M|S)\s*$", str(i["text"]).strip(), re.I)]


def _texts_match_chip(texts: list[str], chip: dict[str, str]) -> bool:
    """Verify zoomed purchase-row variant texts all belong to the clicked color×size chip."""
    if not texts:
        return False
    size = (chip.get("size") or "").upper()
    parts = re.split(r"[/（(]", (chip.get("color") or "").lower())
    color_key = parts[0].strip()[:2]
    color_code = parts[1].strip() if len(parts) > 1 else ""
    hits = 0
    for v in texts:
        v = v.lower()
        size_ok = (bool(re.search(rf"(?:^|[^a-z0-9]){re.escape(size.lower())}(?:$|[^a-z0-9])", v))
                   if size and size != "OS" else ("os" in v))
        color_ok = (not color_key) or (color_key in v) or (bool(color_code) and color_code in v)
        if size_ok and color_ok:
            hits += 1
    return hits >= max(1, int(len(texts) * 0.75))


def _infer_size_from_texts(texts: list[str]) -> str | None:
    counts: dict[str, int] = {}
    for v in texts:
        m = re.search(r"(XXXL|XXL|XL|XS|OS|L|M|S)\s*$", v.strip(), re.I)
        if m:
            sz = m.group(1).upper()
            counts[sz] = counts.get(sz, 0) + 1
    return max(counts, key=counts.get) if counts else None


def _infer_size_from_samples(samples: list[dict[str, Any]]) -> str | None:
    """Read the real size token from purchase-record variant strings (OCR-safe)."""
    counts: dict[str, int] = {}
    for r in samples:
        v = (r.get("variant") or "").strip()
        m = re.search(r"(XXXL|XXL|XL|XS|OS|L|M|S)\s*$", v, re.I)
        if m:
            sz = m.group(1).upper()
            counts[sz] = counts.get(sz, 0) + 1
    return max(counts, key=counts.get) if counts else None


def _collect_one_filtered_chip(d: AppDriver, tag: str, chip: dict[str, str],
                               base: dict[str, Any], variant_title: str,
                               size_override: str | None = None,
                               size_note: str | None = None,
                               click_xy: tuple[float, float] | None = None,
                               infer_size: bool = False,
                               size_price: float | None = None,
                               size_price_note: str | None = None) -> dict[str, Any]:
    """Click a single color×size chip and collect its genuine 100-unit time and 90-day trend."""
    out = {**base}
    out["current_price"] = None  # never inherit the color-card price across sizes
    out["size"] = size_override or chip.get("size")
    out["variant_title"] = variant_title
    out["spec_color"] = chip.get("color")
    if size_note:
        out["size_selection_note"] = size_note
    out["sell_100_time"] = {"value": None, "unit": None, "method": "unavailable"}
    out["price_history"] = []
    out["price_history_source"] = None
    out["filter_applied"] = False
    if not _ensure_sheet_open(d, f"{tag}_ensure"):
        raise RuntimeError("最近购买弹层已关闭且无法重开")
    _scroll_sheet_top(d, f"{tag}_s{out['size'] or 'x'}")
    if click_xy:
        cx, cy = click_xy
    else:
        chips = _sheet_chips(d.last_items)
        target = next((c for c in chips if c["text"] == chip["text"]), None) or chip
        cx = target.get("cx", target["x"] + 60)
        cy = target.get("cy", 482)
    if not (80 <= cx <= 1950 and 455 <= cy <= 525):
        raise RuntimeError(f"芯片点击坐标越界，拒绝误触关闭按钮: ({cx:.0f},{cy:.0f})")
    d.click(cx, cy, pause=0.65)
    if not _ensure_sheet_open(d, f"{tag}_afterclick"):
        raise RuntimeError("点击芯片后弹层关闭，视为采集失败")
    after = d.see(f"{tag}_s{out['size'] or 'x'}_picked", retries=2)
    blob = _texts(after)
    s_stats = extract_trend_prices(blob)
    for k in ("avg_transaction_price", "last_deal_price", "lowest_ask_price", "release_price", "want_count"):
        if s_stats.get(k) is not None:
            out[k] = s_stats[k]
    chart = _digitize_chart(d, f"{tag}_s{out['size'] or 'x'}")
    for k in ("avg_transaction_price", "last_deal_price", "lowest_ask_price", "release_price", "want_count"):
        if chart.get(k) is not None:
            out[k] = chart[k]
    out["chart_calibration"] = chart["calibration"]
    out["evidence"]["chart_shot"] = chart["chart_shot"]
    out["purchase_records_label_raw"] = chart.get("purchase_records_label_raw")
    live_price, live_price_text = read_detail_price(after)
    if size_price is not None:
        out["current_price"] = {
            "value": size_price, "currency": "CNY",
            "source": size_price_note or "得物 App「立即购买」规格面板该颜色×尺码展示价",
            "captured_at": now_iso(),
        }
        out["detail_selected_price"] = live_price
    elif size_price_note and "¥--" in size_price_note:
        out["current_price"] = None
        out["current_price_note"] = size_price_note
        out["detail_selected_price"] = live_price
    elif live_price is not None:
        out["current_price"] = {
            "value": live_price, "currency": "CNY",
            "source": f"得物 App「最近购买」选中该颜色×尺码后详情顶部展示价（{live_price_text}）",
            "captured_at": now_iso(),
        }
    elif out.get("lowest_ask_price") is not None:
        out["current_price"] = {
            "value": out["lowest_ask_price"], "currency": "CNY", "price_type": "lowest_ask",
            "source": (f"得物 App「最近购买」趋势区最低出价（¥{out['lowest_ask_price']:g}；"
                       "细分卡片/详情显示缺货 ¥-- 时的当前最低在卖报价）"),
            "captured_at": now_iso(),
        }
    tl = _collect_filtered_timeline(d, f"{tag}_s{out['size'] or 'x'}_tl", None, variant_title)
    out["timeline_explicit_100_note"] = tl["explicit_100_note"]
    out["timeline_tail"] = tl["tail_record"]
    out["timeline_samples"] = tl["samples"]
    out["evidence"]["timeline_tail_shot"] = tl["tail_shot"]
    vtxts = _zoom_variant_texts(tl["tail_shot"])
    real_size = (_infer_size_from_texts(vtxts) or _infer_size_from_samples(tl["samples"])) if infer_size else None
    check_chip = {**chip, "size": real_size or chip.get("size", "")}
    price_match = (size_price is not None and live_price is not None
                   and abs(live_price - size_price) <= 5)
    if vtxts:
        consistent = _texts_match_chip(vtxts, check_chip) or (price_match and len(vtxts) <= 2)
    elif tl["samples"]:
        consistent = _samples_match_chip(tl["samples"], check_chip)
    else:
        # Faint purchase-row spec column can defeat OCR; the per-size price from
        # the 立即购买 grid appearing as the selected detail price is a strong
        # independent confirmation that the exact color×size chip was hit.
        consistent = price_match
    if consistent and real_size and real_size != out["size"]:
        out["size"] = real_size
        cm_base = re.search(r"/\s*([A-Za-z0-9]{2,8})", base.get("variant_title") or "")
        code = cm_base.group(1) if cm_base else ""
        label = base.get("color") or re.sub(r"/.*$", "", base.get("variant_title") or "").strip()
        out["variant_title"] = f"{label}/{code}-{real_size}" if code else f"{label}-{real_size}"
    if not consistent:
        out["filter_applied"] = False
        out["evidence_scope_warning"] = True
        msg = (f"点击芯片『{chip['text']}』后购买记录规格与所选细分不一致（疑似停在『全部』混合口径），"
               "已拒绝写入该细分的 100 件耗时与 90 天走势，不做估算。")
        out["price_history_note"] = msg
        out["timeline_scope_note"] = msg
        out["sell_100_time"] = {"value": None, "unit": None, "method": "unavailable", "formula": msg}
        out["timeline_samples"] = []
        return out
    out["filter_applied"] = True
    if price_match and not vtxts and not tl["samples"]:
        out["timeline_scope_note"] = (
            f"购买记录规格列字迹过浅未能 OCR；点击芯片后详情顶部价 ¥{live_price:g} "
            f"与「立即购买」规格面板中该颜色×尺码独立价一致，交叉印证筛选已命中。")
    out["sell_100_time"] = tl["sell_100_time"]
    if chart["points"]:
        out["price_history"] = chart["points"]
        out["price_history_source"] = (
            "得物 App「最近购买」按颜色×尺码筛选后的近 90 天价格趋势折线"
            "（显式选中『90天』，按坐标轴刻度数字化，误差约 ±1~3 元）")
        out["price_history_note"] = None
    else:
        out["price_history_note"] = "已命中颜色×尺码筛选，但 App 未绘制可数字化的青色折线，保持空值不估算"
    return out


def collect_sizes_for_color(d: AppDriver, run_dir: Path, tag: str,
                            color_name: str, color_price: float | None,
                            color_price_text: str, parent_title: str,
                            all_sizes: bool = True,
                            only_size: str | None = None) -> list[dict[str, Any]]:
    """Collect every size of one apparel color (or the exact color-OS beanie chip)."""
    detail_items = d.last_items
    price, price_text = read_detail_price(detail_items)
    if price is None:
        price, price_text = color_price, color_price_text
    cm = re.search(r"/\s*([A-Za-z0-9]{2,8})", color_name)
    color_code = cm.group(1) if cm else ""
    color_label = re.sub(r"/.*$", "", color_name).strip()
    detail_title = next((i.text for i in detail_items
                         if "patagonia" in i.text.lower() or "巴塔哥尼亚" in i.text), "")
    base: dict[str, Any] = {
        "category": "apparel",
        "gender": detect_gender(detail_title) or detect_gender(parent_title),
        "color": color_label,
        "variant_title": color_name,
        "variant_code": None,
        "variant_sales_label_raw": "",
        "variant_sales_count": None,
        "current_price": {"value": price, "currency": "CNY",
                          "source": f"得物 App 服装颜色卡片/详情页展示价（{price_text or color_price_text or color_name}；同色各尺码通常同价）",
                          "captured_at": now_iso()} if price is not None else None,
        "evidence": {},
        "available_sizes": [],
        "timeline_samples": [],
    }
    hit = d.find("最近购买") or d.find("分钟前购买")
    if not hit:
        return [{**base, "error": "详情页未找到最近购买入口",
                 "sell_100_time": {"value": None, "unit": None, "method": "unavailable"},
                 "price_history": []}]
    d.click(hit.center[0], hit.center[1], pause=0.7)
    d.see(f"{tag}_sheet_open", retries=2)
    for wk in range(8):
        if any("购买记录" in i.text or "成交均价" in i.text for i in d.last_items):
            break
        time.sleep(0.5)
        d.see(f"{tag}_sheet_wait{wk}", retries=1)
    picked = _pick_color_and_size(d, color_name, tag, select_size=not all_sizes)
    if picked.get("error"):
        return [{**base, "error": picked["error"],
                 "sell_100_time": {"value": None, "unit": None, "method": "unavailable"},
                 "price_history": []}]
    for k in ("color_shot", "chip_shot"):
        if picked.get(k):
            base["evidence"][k] = picked[k]
    base["available_sizes"] = picked.get("available_sizes", [])
    if picked.get("size_selection_note"):
        base["size_selection_note"] = picked["size_selection_note"]
    chips = picked.get("chips") or []
    if picked.get("direct_chips"):
        # Narrow '款式' popup (color-OS): each series card maps to exactly one chip.
        want = re.split(r"[-/\s]", color_name)[0].strip().lower()
        matched = [c for c in picked["direct_chips"] if c["color"].lower().startswith(want[:2])]
        chips = matched[:1] or picked["direct_chips"][:1]
    if not chips and picked.get("chip"):
        chips = [{"x": 0.0, "cx": 0.0, "cy": 482, "text": picked["chip"],
                  "color": color_label, "size": picked["size"] or ""}]
    if not chips:
        return [{**base, "error": "未识别出颜色×尺码芯片",
                 "sell_100_time": {"value": None, "unit": None, "method": "unavailable"},
                 "price_history": []}]
    if only_size:
        chips = [c for c in chips if (c.get("size") or "").upper() == only_size.upper()]
    elif not all_sizes:
        chips = chips[:1]
    out: list[dict[str, Any]] = []
    for idx, chip in enumerate(chips):
        size = chip.get("size") or ""
        title = (f"{color_label}/{color_code}-{size}" if color_code and size
                 else (chip.get("text") or color_name))
        note = base.get("size_selection_note")
        if all_sizes and len(chips) > 1:
            note = ((note + "；" if note else "")
                    + f"逐一遍历该颜色全部 {len(chips)} 个尺码芯片（第 {idx+1}/{len(chips)} 个：{size}），按该尺码筛选后的真实购买记录与走势采集。")
        try:
            rec = _collect_one_filtered_chip(d, f"{tag}v{idx+1}", chip, base, title,
                                             size_override=size, size_note=note)
            rec["size_order_in_color"] = idx + 1
            rec["size_count_in_color"] = len(chips)
        except Exception as e:
            rec = {**base, "variant_title": title, "size": size, "error": str(e),
                   "filter_applied": False,
                   "sell_100_time": {"value": None, "unit": None, "method": "unavailable"},
                   "price_history": [], "timeline_samples": []}
        out.append(rec)
    _close_sheet(d)
    return out


def _chip_key(chip: dict[str, str]) -> tuple[str, str]:
    """Stable identity for a color×size chip across OCR passes."""
    color = re.split(r"[/（(]", (chip.get("color") or "").lower())[0].strip()[:2]
    return (color, (chip.get("size") or "").upper())


def _enumerate_chips(d: AppDriver, tag: str, max_swipes: int = 30) -> tuple[list[dict[str, str]], list[list[dict[str, str]]]]:
    """Horizontally scroll the 最近购买 chip row and enumerate every color×size chip."""
    for _ in range(4):
        d.drag(450, 482, 1800, 482, steps=18)
        time.sleep(0.15)
        d.see(f"{tag}_chome", retries=1)
    ordered: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    pages: list[list[dict[str, str]]] = []
    last_new = 0
    for p in range(max_swipes):
        cur = _sheet_chips(d.last_items)
        pages.append(cur)
        new = 0
        for c in cur:
            k = _chip_key(c)
            if k not in seen:
                seen.add(k)
                ordered.append(c)
                new += 1
        if new:
            last_new = p
        if p >= last_new + 3:
            break
        d.drag(1800, 482, 450, 482, steps=18)
        time.sleep(0.15)
        d.see(f"{tag}_chp{p+1:02d}", retries=1)
    return ordered, pages


def _goto_chip_page(d: AppDriver, tag: str, chip: dict[str, str],
                    pages: list[list[dict[str, str]]], cur_page: int) -> tuple[dict[str, str] | None, int]:
    """Scroll the chip row to the page containing `chip` and return the live OCR box."""
    key = _chip_key(chip)
    target_page = next((i for i, pg in enumerate(pages)
                        if any(_chip_key(c) == key for c in pg)), cur_page)
    page = cur_page
    for _ in range(abs(target_page - page) + 2):
        cur = _sheet_chips(d.last_items)
        hit = next((c for c in cur if _chip_key(c) == key), None)
        if hit:
            return hit, page
        if page < target_page:
            d.drag(1800, 482, 450, 482, steps=18)
            page += 1
        elif page > target_page:
            d.drag(450, 482, 1800, 482, steps=18)
            page -= 1
        else:
            # OCR may have missed it on this page; probe adjacent pages once
            d.drag(1800, 482, 450, 482, steps=18)
            page += 1
        time.sleep(0.15)
        d.see(f"{tag}_chgo{page:02d}", retries=1)
    cur = _sheet_chips(d.last_items)
    hit = next((c for c in cur if _chip_key(c) == key), None)
    return hit, page


def _find_next_color_chip(d: AppDriver, tag: str, color_name: str,
                          seen: set[tuple[str, str]]) -> dict[str, str] | None:
    """Reset the chip row to its leftmost position and find the next unseen chip of `color_name`."""
    if not _ensure_sheet_open(d, f"{tag}_open"):
        return None
    _scroll_sheet_top(d, tag)
    for _ in range(3):
        d.drag(700, 482, 1700, 482, steps=20)
        time.sleep(0.15)
        d.see(f"{tag}_home", retries=1)
        _ensure_sheet_open(d, f"{tag}_homechk")
    all_chips: list[dict[str, str]] = []
    for p in range(24):
        cur = _sheet_chips(d.last_items)
        zoom = _sheet_chips_zoom(d, f"{tag}_z{p:02d}")
        merged = {c["text"]: c for c in cur}
        for c in zoom:
            merged.setdefault(c["text"], c)
        for c in merged.values():
            key = _chip_key(c)
            if key not in {_chip_key(x) for x in all_chips}:
                all_chips.append(c)
            if _chip_belongs_to_color(c["color"], color_name) and key not in seen:
                if 80 <= c["cx"] <= 1950 and 455 <= c["cy"] <= 525:
                    return c
        d.drag(1700, 482, 700, 482, steps=20)
        time.sleep(0.15)
        d.see(f"{tag}_pg{p:02d}", retries=1)
        if not _ensure_sheet_open(d, f"{tag}_pgchk{p:02d}"):
            break
    return None


SIZE_TOKEN_RE = re.compile(r"^(?:XS|XXS|S|M|L|XL|XXL|XXXL|OS|均码|F|FREE|[0-9]{2,3})$", re.I)
BUY_PRICE_RE = re.compile(r"^[~～]?[¥￥]\s*([0-9][0-9,]*(?:\.[0-9]+)?|--|－|—)")


def _parse_buy_panel_size_prices(items: list[OcrItem]) -> dict[str, float | None]:
    """Read the per-size price grid shown in the 立即购买 spec panel.

    The grid shifts vertically when the color list is expanded, so anchor on the
    '尺码' header rather than fixed y coordinates.
    """
    label = next((i for i in items if "尺码" in i.text and ("常穿码" in i.text or i.y > 900)), None)
    y0 = label.y if label else 1076
    lo, hi = y0 + 20, min(y0 + 540, 1470)
    sizes = [it for it in items if it.conf >= 0.2 and lo <= it.y <= hi
             and SIZE_TOKEN_RE.match(it.text.strip())]
    if not sizes:
        return {}
    med_s = sorted(it.y for it in sizes)[len(sizes) // 2]
    prices = []
    for it in items:
        if it.conf < 0.2 or not (lo <= it.y <= hi):
            continue
        if not (med_s - 20 <= it.y <= med_s + 140):
            continue
        m = BUY_PRICE_RE.match(it.text.strip())
        if not m:
            continue
        raw = m.group(1)
        if raw in ("--", "－", "—"):
            val = None
        else:
            try:
                val = float(raw.replace(",", ""))
            except ValueError:
                continue
            if val < 50:
                continue  # OCR misread such as '¥1I', do not treat as a real price
        prices.append((it.center[0], val, it.text.strip()))
    out: dict[str, float | None] = {}
    for s in sizes:
        sz = s.text.strip().upper()
        sx = s.center[0]
        near = [p for p in prices if abs(p[0] - sx) <= 145]
        if near:
            best = min(near, key=lambda p: abs(p[0] - sx))
            out[sz] = best[1]
    return out


def _read_buy_panel_prices(d: AppDriver, tag: str, color_name: str) -> dict[str, Any]:
    """Open 立即购买 spec panel, pick the color and read its real price for EVERY size.

    Verified on 巴塔哥尼亚 Better Sweater (2026-12-25): the spec panel shows a
    color grid and a per-size price grid below 尺码; prices differ by both color
    and size (e.g. 石洗灰/STH XS ¥1205 vs XL ¥889; 煤橙色/CLOR S ¥1512).
    """
    out: dict[str, Any] = {"prices": {}, "shot": None, "selected_color": None, "error": None}
    items = d.see(f"{tag}_bp0", retries=1)
    if not any("全部版本" in i.text or "尺码" in i.text and "建议选择常穿码" in i.text for i in items):
        buy = next((i for i in items if "立即购买" in i.text and i.y > 1300), None)
        if not buy:
            out["error"] = "详情页未找到「立即购买」入口"
            return out
        d.click(buy.center[0], buy.center[1], pause=1.0)
        items = d.see(f"{tag}_bp_open", retries=2)
    # Guard against accidentally landing on the 送礼下单 tab (different prices).
    if any("送礼下单" in i.text for i in items):
        _click_px(d, 120, 458)
        items = d.see(f"{tag}_bp_self", retries=2)
    def _find_color(itms: list[OcrItem]) -> OcrItem | None:
        cands = [i for i in itms if i.conf >= 0.2 and 550 <= i.y <= 1100
                 and _chip_belongs_to_color(i.text, color_name)
                 and len(i.text.strip()) <= 45]
        cands.sort(key=lambda i: (0 if color_name in i.text else 1, i.y))
        return cands[0] if cands else None
    hit = _find_color(items)
    if not hit:
        exp = next((i for i in items if "展开全部" in i.text), None)
        if exp:
            d.click(exp.center[0], exp.center[1], pause=0.7)
            items = d.see(f"{tag}_bp_expand", retries=2)
            hit = _find_color(items)
    if not hit:
        out["error"] = f"购买规格面板未找到颜色『{color_name}』"
        _click_px(d, 600, 330)
        d.see(f"{tag}_bp_close0", retries=1)
        return out
    d.click(hit.center[0], hit.center[1], pause=0.65)
    items = d.see(f"{tag}_bp_color", retries=2)
    out["selected_color"] = hit.text.strip()
    out["shot"] = str(d.last_shot)
    prices = _parse_buy_panel_size_prices(items)
    if not prices:
        # Zoom-OCR the size band when normal OCR misses small price labels.
        from PIL import Image, ImageEnhance, ImageOps
        from .core import run_core
        label = next((i for i in items if "尺码" in i.text and ("常穿码" in i.text or i.y > 900)), None)
        y0 = int(label.y) if label else 1076
        box = (0, y0 + 30, 2048, min(y0 + 460, 1460))
        im = Image.open(Path(d.last_shot)).convert("L")
        crop = ImageOps.autocontrast(im.crop(box), cutoff=1)
        crop = ImageEnhance.Contrast(crop).enhance(1.8).resize(
            ((box[2] - box[0]) * 2, (box[3] - box[1]) * 2), Image.LANCZOS)
        zpath = Path(d.last_shot).with_name(Path(d.last_shot).stem + "_sizepzoom.png")
        crop.save(zpath)
        res = run_core("ocr", str(zpath), timeout=120)
        zitems = [OcrItem(str(i["text"]), float(i["conf"]),
                          float(i["x"]) / 2, box[1] + float(i["y"]) / 2,
                          float(i["w"]) / 2, float(i["h"]) / 2)
                  for i in res.get("items", [])]
        prices = _parse_buy_panel_size_prices(zitems)
    out["prices"] = prices
    _dismiss_buy_panel(d, tag)
    return out


def _dismiss_buy_panel(d: AppDriver, tag: str) -> None:
    """Return from the 立即购买 spec sheet to the product detail page."""
    from .core import run_core
    for attempt in range(4):
        items = d.see(f"{tag}_bp_close{attempt}", retries=1)
        blob = " ".join(i.text for i in items)
        if "全部版本" not in blob and "尺码助手" not in blob and "建议选择常穿码" not in blob:
            return
        if "尺码助手" in blob:
            run_core("key", "escape", timeout=20)
        elif "建议选择常穿码" in blob:
            # Close button at top-right of the expanded spec sheet; its y moves
            # with the panel height, so tap the dark backdrop above the sheet.
            top = min((i.y for i in items if "正品险" in i.text or "地址配送" in i.text), default=458)
            _click_px(d, 600, max(60, top - 45))
        else:
            _click_px(d, 600, 330)
        time.sleep(0.35)


def _jump_chip_row_to_color(d: AppDriver, tag: str, color_name: str) -> bool:
    """Use 更多 > 选择规格 to jump the flat chip row to this color's group."""
    if not _ensure_sheet_open(d, f"{tag}_jopen"):
        return False
    _scroll_sheet_top(d, f"{tag}_jtop")
    _click_px(d, 1980, 482)
    panel = d.see(f"{tag}_jgrid", retries=2)
    cands = [i for i in panel if i.conf >= 0.2 and 780 <= i.y <= 1400
             and _chip_belongs_to_color(i.text, color_name) and len(i.text.strip()) <= 45]
    if not cands:
        _click_px(d, 1998, 482)  # dismiss the unmatched color grid
        d.see(f"{tag}_jgridclose", retries=1)
        return False
    cands.sort(key=lambda i: (0 if color_name in i.text else 1, i.y))
    d.click(cands[0].center[0], cands[0].center[1], pause=0.45)
    d.see(f"{tag}_jsel", retries=1)
    _click_px(d, 1024, 1529)  # 确定
    d.see(f"{tag}_jchips", retries=2)
    return _ensure_sheet_open(d, f"{tag}_jchk")


def _enumerate_color_group_chips(d: AppDriver, tag: str, color_name: str,
                                 max_pages: int = 6) -> list[list[dict[str, str]]]:
    """Enumerate the horizontal pages starting at the selected color's chip group."""
    pages: list[list[dict[str, str]]] = []
    for p in range(max_pages):
        cur = _sheet_chips(d.last_items)
        zoom = _sheet_chips_zoom(d, f"{tag}_gp{p}")
        merged = {c["text"]: c for c in cur}
        for c in zoom:
            merged.setdefault(c["text"], c)
        pages.append(sorted(merged.values(), key=lambda c: c["x"]))
        d.drag(1800, 482, 450, 482, steps=18)
        time.sleep(0.15)
        d.see(f"{tag}_gpgo{p}", retries=1)
        if not _ensure_sheet_open(d, f"{tag}_gpchk{p}"):
            break
        if p >= 2 and not any(_chip_belongs_to_color(c["color"], color_name)
                              for c in pages[-1]):
            break
    return pages


def _reset_chip_row_home(d: AppDriver, tag: str) -> bool:
    """Scroll the flat chip row back to its leftmost position ('全部' visible)."""
    for _ in range(10):
        all_it = next((i for i in (d.last_items or [])
                       if i.conf >= 0.3 and i.text.strip() == "全部" and 440 <= i.y <= 520), None)
        if all_it and all_it.x <= 80:
            return True
        d.drag(450, 482, 1800, 482, steps=18)
        time.sleep(0.15)
        d.see(f"{tag}_home", retries=1)
        if not _ensure_sheet_open(d, f"{tag}_homecheck"):
            return False
    return False


def collect_all_sizes_by_chip_scan(d: AppDriver, tag: str,
                                   color_name: str, color_price: float | None,
                                   color_price_text: str, parent_title: str,
                                   size_prices: dict[str, float | None] | None = None) -> list[dict[str, Any]]:
    """Collect EVERY size of one color with its own real price, 100-unit time and 90-day trend.

    Price source: 立即购买 spec panel price grid (different for each color × size).
    Sales/trend source: 最近购买 flat chip row filtered by the exact color × size.
    """
    detail_items = d.last_items
    cm = re.search(r"/\s*([A-Za-z0-9]{2,8})", color_name)
    color_code = cm.group(1) if cm else ""
    color_label = re.sub(r"/.*$", "", color_name).strip()
    detail_title = next((i.text for i in detail_items
                         if "patagonia" in i.text.lower() or "巴塔哥尼亚" in i.text), "")
    bp_shot = None
    if not size_prices:
        bp = _read_buy_panel_prices(d, tag, color_name)
        size_prices = bp.get("prices") or {}
        bp_shot = bp.get("shot")
        if bp.get("selected_color"):
            # Color-card OCR can misread a character (石洗灰 -> 石洗友); use the
            # cleaner label from the 立即购买 spec panel for titles & matching.
            color_name = bp["selected_color"]
            color_code_m = re.search(r"/\s*([A-Za-z0-9]{2,8})", color_name)
            color_code = color_code_m.group(1) if color_code_m else ""
            color_label = re.sub(r"/.*$", "", color_name).strip()
        detail_items = d.last_items
    def _price_note(sz: str) -> str:
        tail = "（规格面板显示 ¥--，该尺码暂缺货）" if size_prices.get(sz) is None else ""
        return (f"得物 App「立即购买」规格面板 颜色『{color_name}』尺码 {sz} 独立展示价{tail}")
    base: dict[str, Any] = {
        "category": "apparel",
        "gender": detect_gender(detail_title) or detect_gender(parent_title),
        "color": color_label,
        "variant_title": color_name,
        "variant_code": None,
        "variant_sales_label_raw": "",
        "variant_sales_count": None,
        "current_price": None,  # must be filled per size, never inherited from color card
        "color_card_price": color_price,
        "buy_panel_shot": bp_shot,
        "evidence": {"buy_panel_shot": bp_shot} if bp_shot else {},
        "timeline_samples": [],
    }
    hit = d.find("最近购买") or d.find("分钟前购买")
    if not hit:
        return [{**base, "error": "详情页未找到最近购买入口",
                 "sell_100_time": {"value": None, "unit": None, "method": "unavailable"},
                 "price_history": []}]
    d.click(hit.center[0], hit.center[1], pause=0.7)
    d.see(f"{tag}_sheet_open", retries=2)
    for wk in range(8):
        if any("购买记录" in i.text or "成交均价" in i.text for i in d.last_items):
            break
        time.sleep(0.5)
        d.see(f"{tag}_sheet_wait{wk}", retries=1)
    target_sizes = [s.upper() for s in size_prices.keys()]
    def _title_for(sz: str) -> str:
        return f"{color_label}/{color_code}-{sz}" if color_code else f"{color_name}-{sz}"
    def _price_rec(sz: str) -> dict[str, Any] | None:
        if sz in size_prices and size_prices[sz] is not None:
            return {"value": size_prices[sz], "currency": "CNY",
                    "source": _price_note(sz), "captured_at": now_iso()}
        return None
    def _page_chips(pg_tag: str) -> list[dict[str, str]]:
        cur = _sheet_chips(d.last_items)
        zoom = _sheet_chips_zoom(d, pg_tag)
        merged = {c["text"]: c for c in cur}
        for c in zoom:
            merged.setdefault(c["text"], c)
        return sorted(merged.values(), key=lambda c: c["x"])

    # 阶段 A：从最左建立「尺码 -> 横向页码/芯片」索引。
    # 平铺芯片行按颜色×尺码横向铺开，同色尺码可能跨相邻两页（如 XS/S/M/L 与 XL/XXL/XXXL），
    # 不能只在「选择规格」跳转后的单页附近找，也不能见别的颜色就提前退出。
    _reset_chip_row_home(d, f"{tag}_home")
    index: dict[str, tuple[int, dict[str, str]]] = {}
    last_page = -1
    stale_pages = 0
    for pg in range(36):
        if not _ensure_sheet_open(d, f"{tag}_ia{pg}"):
            break
        _scroll_sheet_top(d, f"{tag}_it{pg}")
        chips = _page_chips(f"{tag}_iz{pg:02d}")
        before = len(index)
        for c in chips:
            sz = c["size"].upper()
            if sz not in index and _chip_belongs_to_color(c["color"], color_name):
                index[sz] = (pg, c)
        last_page = pg
        # 规格面板有尺码价时：找齐全部尺码即停；
        # 规格面板未读到价时：同色尺码连续 1~2 页，连续 2 页无新尺码即停，不能第一页就退出。
        if size_prices and set(size_prices.keys()) <= set(index):
            break
        if not size_prices and index:
            stale_pages = stale_pages + 1 if len(index) == before else 0
            if stale_pages >= 2:
                break
        d.drag(1800, 482, 450, 482, steps=18)
        time.sleep(0.15)
        d.see(f"{tag}_inext{pg:02d}", retries=1)
    target_sizes = list(dict.fromkeys(list(size_prices.keys()) + sorted(index.keys())))
    pending = set(target_sizes) - set(index)
    print(f"  [chip-index] {color_name}: 扫描 {last_page+1} 页，定位 {len(index)}/{len(target_sizes)} 个尺码 "
          f"({','.join(sorted(index))})", flush=True)

    # 阶段 B：从阶段 A 停下的位置逐页向左扫，现场 OCR 识别本页目标芯片并逐个点击；
    # 不依赖滑动次数的绝对页码（横向列表有惯性，累计误差会导致页码偏移）。
    out: list[dict[str, Any]] = []
    for step in range(last_page + 4):
        if not pending:
            break
        if not _ensure_sheet_open(d, f"{tag}_bopen{step}"):
            break
        _scroll_sheet_top(d, f"{tag}_bt{step}")
        chips = _page_chips(f"{tag}_bz{step:02d}")
        todo = [c for c in chips
                if c["size"].upper() in pending
                and _chip_belongs_to_color(c["color"], color_name)
                and 80 <= c["cx"] <= 1950 and 455 <= c["cy"] <= 525]
        todo.sort(key=lambda c: -c["x"])
        for live in todo:
            sz = live["size"].upper()
            if sz not in pending:
                continue
            pending.discard(sz)
            variant_title = _title_for(sz)
            try:
                if not _sheet_open_ok(d.last_items):
                    raise RuntimeError("弹层已关闭，芯片横向位置丢失")
                _scroll_sheet_top(d, f"{tag}_bs{len(out)+1}_{sz}")
                rec = _collect_one_filtered_chip(
                    d, f"{tag}_s{len(out)+1}_{sz}", live, base, variant_title,
                    size_override=sz, click_xy=(live["cx"], live["cy"]), infer_size=False,
                    size_price=size_prices.get(sz), size_price_note=_price_note(sz),
                    size_note=f"购买规格面板列出该颜色全部 {len(target_sizes)} 个尺码；"
                              f"最近购买平铺芯片行按横向页码扫描并点击『{live['text']}』。")
                rec["size_order_in_color"] = len(out) + 1
                rec["size_count_in_color"] = len(target_sizes)
                if not rec.get("filter_applied"):
                    rec["error"] = "点击芯片后规格一致性校验未通过，已拒绝写入耗时/走势"
            except Exception as e:
                rec = {**base, "variant_title": variant_title, "size": sz, "error": str(e),
                       "current_price": _price_rec(sz),
                       "current_price_note": _price_note(sz) if size_prices.get(sz) is None else None,
                       "filter_applied": False,
                       "sell_100_time": {"value": None, "unit": None, "method": "unavailable"},
                       "price_history": [], "timeline_samples": [],
                       "price_history_note": "芯片点击或采集失败，未写入未核实数值"}
            out.append(rec)
            print(f"    {variant_title} | ¥{(rec.get('current_price') or {}).get('value')} | "
                  f"100件 {(rec.get('sell_100_time') or {}).get('value')}"
                  f"{(rec.get('sell_100_time') or {}).get('unit') or ''}"
                  f" | 走势 {len(rec.get('price_history') or [])} 点 | 筛选 {rec.get('filter_applied')}", flush=True)
        if pending:
            d.drag(450, 482, 1800, 482, steps=18)
            time.sleep(0.15)
            d.see(f"{tag}_bnext{step:02d}", retries=1)
    for sz in sorted(pending):
        out.append({**base, "variant_title": _title_for(sz), "size": sz,
                    "current_price": _price_rec(sz),
                    "current_price_note": _price_note(sz) if size_prices.get(sz) is None else None,
                    "error": f"芯片行未定位到颜色『{color_name}』尺码 {sz}（未写入耗时/走势）",
                    "filter_applied": False,
                    "sell_100_time": {"value": None, "unit": None, "method": "unavailable"},
                    "price_history": [], "timeline_samples": [],
                    "price_history_note": "芯片行未定位到该尺码，未写入走势"})
    base["available_sizes"] = target_sizes
    _close_sheet(d)
    return out


def collect_one_apparel_variant(d: AppDriver, run_dir: Path, tag: str,
                                color_name: str, color_price: float | None,
                                color_price_text: str, parent_title: str,
                                target_size: str | None = None) -> dict[str, Any]:
    """From the apparel detail page, drill into color × size and read its real 100-unit time & trend."""
    if target_size:
        res = collect_sizes_for_color(d, run_dir, tag, color_name, color_price,
                                      color_price_text, parent_title,
                                      all_sizes=True, only_size=target_size)
        return res[0] if res else {"error": f"未找到尺码 {target_size}",
                                   "sell_100_time": {"value": None, "unit": None, "method": "unavailable"},
                                   "price_history": [], "evidence": {}, "filter_applied": False}
    detail_items = d.last_items
    price, price_text = read_detail_price(detail_items)
    if price is None:
        price, price_text = color_price, color_price_text
    cm = re.search(r"/\s*([A-Za-z0-9]{2,8})", color_name)
    color_code = cm.group(1) if cm else ""
    color_label = re.sub(r"/.*$", "", color_name).strip()
    detail_title = next((i.text for i in detail_items if "patagonia" in i.text.lower() or "巴塔哥尼亚" in i.text), "")
    out: dict[str, Any] = {
        "category": "apparel",
        "gender": detect_gender(detail_title) or detect_gender(parent_title),
        "color": color_label,
        "size": None,
        "variant_title": color_name,
        "variant_code": None,
        "variant_sales_label_raw": "",
        "variant_sales_count": None,
        "current_price": {"value": price, "currency": "CNY",
                          "source": f"得物 App 服装颜色卡片/详情页展示价（{price_text or color_price_text or color_name}；同色各尺码通常同价）",
                          "captured_at": now_iso()} if price is not None else None,
        "evidence": {},
        "sell_100_time": {"value": None, "unit": None, "method": "unavailable"},
        "price_history": [],
        "price_history_source": None,
    }
    hit = d.find("最近购买") or d.find("分钟前购买")
    if not hit:
        out["error"] = "详情页未找到最近购买入口"
        return out
    d.click(hit.center[0], hit.center[1], pause=0.7)
    d.see(f"{tag}_sheet_open", retries=2)
    for wk in range(8):
        if any("购买记录" in i.text or "成交均价" in i.text for i in d.last_items):
            break
        time.sleep(0.5)
        d.see(f"{tag}_sheet_wait{wk}", retries=1)
    picked = _pick_color_and_size(d, color_name, tag)
    out["filter_applied"] = bool(picked.get("chip"))
    out["size"] = picked.get("size")
    # Reconstruct the exact color×size label from the series card's cleaner OCR name
    # (the chip row often truncates the first Chinese character of the color).
    out["variant_title"] = (f"{color_label}/{color_code}-{picked['size']}"
                            if color_code and picked.get("size") else (picked.get("chip") or color_name))
    out["available_sizes"] = picked.get("available_sizes", [])
    out["spec_color"] = picked.get("color")
    if picked.get("size_selection_note"):
        out["size_selection_note"] = picked["size_selection_note"]
    if picked.get("error"):
        out["error"] = picked["error"]
    for k in ("color_shot", "chip_shot"):
        if picked.get(k):
            out["evidence"][k] = picked[k]
    sheet = d.see(f"{tag}_sheet_filtered", retries=2)
    blob = _texts(sheet)
    s_stats = extract_trend_prices(blob)
    for k in ("avg_transaction_price", "last_deal_price", "lowest_ask_price", "release_price", "want_count"):
        if s_stats.get(k) is not None:
            out[k] = s_stats[k]
    chart = _digitize_chart(d, tag)
    picked_chip = bool(out.get("filter_applied"))
    # 硬门禁：未命中颜色/尺码筛选时禁止写入走势，避免「全部」混合口径冒充细分 SKU 趋势。
    if picked_chip and chart["points"]:
        out["price_history"] = chart["points"]
        out["price_history_source"] = (
            "得物 App「最近购买」按颜色×尺码筛选后的近 90 天价格趋势折线"
            "（显式选中『90天』，按坐标轴刻度数字化，误差约 ±1~3 元）")
        out["price_history_note"] = None
    else:
        out["price_history"] = []
        out["price_history_source"] = None
        out["price_history_note"] = (
            "未能命中颜色×尺码筛选，弹层可能停在「全部」混合口径，已拒绝写入走势以免误作细分趋势"
            if not picked_chip else "显式选中『90天』后 App 未绘制可数字化的青色折线"
        )
    out["chart_calibration"] = chart["calibration"]
    out["evidence"]["chart_shot"] = chart["chart_shot"]
    out["purchase_records_label_raw"] = chart.get("purchase_records_label_raw")
    for k in ("avg_transaction_price", "last_deal_price", "lowest_ask_price", "release_price", "want_count"):
        if chart.get(k) is not None:
            out[k] = chart[k]
    if not out.get("current_price") and out.get("lowest_ask_price") is not None:
        out["current_price"] = {
            "value": out["lowest_ask_price"], "currency": "CNY", "price_type": "lowest_ask",
            "source": (f"得物 App「最近购买」趋势区最低出价（¥{out['lowest_ask_price']:g}；"
                       "细分卡片/详情显示缺货 ¥-- 时的当前最低在卖报价）"),
            "captured_at": now_iso(),
        }
    tl = _collect_filtered_timeline(d, tag, None, out["variant_title"])
    out["sell_100_time"] = tl["sell_100_time"]
    out["timeline_explicit_100_note"] = tl["explicit_100_note"]
    out["timeline_tail"] = tl["tail_record"]
    out["timeline_samples"] = tl["samples"]
    out["evidence"]["timeline_tail_shot"] = tl["tail_shot"]
    _close_sheet(d)
    return out


def _detail_matches(d: AppDriver, brand: str, parent_title: str,
                    tokens: tuple[str, ...]) -> bool:
    """Guard against navigation drift into another brand's recommendation cards.

    The brand token is mandatory (list card titles and detail titles are abbreviated
    differently by OCR, so require Chinese bigram overlap as a soft second signal).
    """
    blob = _texts(d.last_items)
    if not matches_brand(blob, tokens):
        return False
    title = re.sub(r"[A-Za-z0-9]+", " ", parent_title)
    bigrams = [title[k:k + 2] for k in range(len(title) - 1)
               if re.fullmatch(r"[\u4e00-\u9fff]{2}", title[k:k + 2])
               and not matches_brand(title[k:k + 2], tokens)]
    if not bigrams:
        return True
    hits = sum(1 for g in set(bigrams) if g in blob)
    return hits >= max(1, int(len(set(bigrams)) * 0.25))


def _find_grid_index(d: AppDriver, parent_title: str) -> int | None:
    """Locate the exact card in the *full* sorted grid (promo cards included)."""
    for idx, c in enumerate(parse_cards(d.last_items)):
        if c.get("title") == parent_title:
            return idx
    return None


def _open_verified_card(d: AppDriver, brand: str, i: int, parent_title: str,
                        tokens: tuple[str, ...], tag: str) -> bool:
    """Ensure we are on the brand's sorted list, then open the exact card and verify its detail."""
    for attempt in range(4):
        grid_idx = _find_grid_index(d, parent_title)
        if grid_idx is None:
            search_brand(d, brand)
            d.see(f"{tag}_resync", retries=2)
            grid_idx = _find_grid_index(d, parent_title)
        if grid_idx is None:
            continue
        open_card(d, grid_idx)
        items = d.see(f"{tag}_detail_verify", retries=2)
        if _detail_matches(d, brand, parent_title, tokens):
            d.last_items = items
            return True
        print(f"  [guard] {tag} 详情页与『{parent_title[:30]}』不符，重新定位（第 {attempt+1} 次）")
        for _ in range(3):
            _back(d)
            d.see(f"{tag}_guard_back", retries=1)
    return False


def run_apparel_collection(brand: str, top: int = 10, variants_per_product: int = 1,
                           out_dir: Path | None = None,
                           only_parents: set[int] | None = None,
                           all_sizes: bool = True,
                           max_minutes: float | None = None) -> dict[str, Any]:
    run_dir = out_dir or (RUNS / f"{brand.lower().replace(' ', '_')}_apparel_{date.today().isoformat()}")
    run_dir.mkdir(parents=True, exist_ok=True)
    started_at = time.monotonic()
    budget_exceeded = False
    def _save_incremental() -> None:
        (run_dir / "result.json").write_text(json.dumps({
            "meta": {"brand": brand, "collected_at": now_iso(),
                     "budget_exceeded": budget_exceeded},
            "skus": all_skus,
        }, ensure_ascii=False, indent=2), encoding="utf-8")
    d = AppDriver(run_dir=run_dir)
    d.activate()
    tokens = brand_tokens(brand)
    results = search_brand(d, brand)
    cards = parse_cards(results)
    for attempt in range(3):
        brand_cards = [c for c in cards
                       if matches_brand(c.get("title", ""), tokens)
                       and not any(p in c.get("title", "") for p in PROMO_TITLE_WORDS)]
        if len(brand_cards) >= top:
            break
        time.sleep(0.7)
        cards = parse_cards(d.see(f"nav5_retry{attempt}", retries=2))
    cards = [c for c in cards
             if matches_brand(c.get("title", ""), tokens)
             and not any(p in c.get("title", "") for p in PROMO_TITLE_WORDS)][:top]
    (run_dir / "parent_cards.json").write_text(json.dumps(cards, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[apparel_collector] 识别到 {len(cards)} 个「{brand}」有效商品，每个取销量前 {variants_per_product} 个颜色，"
          + ("每个颜色遍历全部尺码" if all_sizes else "每色仅取 1 个尺码"))
    all_skus: list[dict[str, Any]] = []
    rank = 0
    for i, card in enumerate(cards):
        parent_rank = i + 1
        if max_minutes and (time.monotonic() - started_at) / 60 >= max_minutes:
            budget_exceeded = True
            print(f"[apparel_collector] 时间预算 {max_minutes} 分钟用尽，停止采集", flush=True)
            break
        if only_parents is not None and parent_rank not in only_parents:
            continue
        tag = f"p{parent_rank}"
        parent_title = card.get("title") or ""
        print(f"[apparel_collector] 商品 {parent_rank}: {parent_title[:45]} | {card.get('sales_label_raw')}")
        try:
            if not _open_verified_card(d, brand, i, parent_title, tokens, tag):
                print(f"  商品 {parent_rank} 定位校验失败，跳过（不采集未知商品）")
                continue
            popup = _open_apparel_series(d, tag)
            (run_dir / f"{tag}_series.json").write_text(json.dumps(popup, ensure_ascii=False, indent=2), encoding="utf-8")
            if variants_per_product > 1:
                from .sub_top10 import scan_series_top, _pick_scanned_card
                vcards = scan_series_top(d, "apparel", max_cards=variants_per_product, tag=tag)
            else:
                vcards = [c for c in popup.get("cards", []) if c.get("name") or c.get("price") is not None][:variants_per_product]
            print(f"  颜色卡片 {len(popup.get('cards', []))} 个，取: " +
                  ", ".join(f"{c.get('name')}({c.get('price')})" for c in vcards))
            for vi, vc in enumerate(vcards):
                if max_minutes and (time.monotonic() - started_at) / 60 >= max_minutes:
                    budget_exceeded = True
                    print(f"[apparel_collector] 时间预算 {max_minutes} 分钟用尽，停止采集", flush=True)
                    break
                vtag = f"{tag}v{vi+1}"
                _open_apparel_series(d, vtag)
                if variants_per_product > 1:
                    _pick_scanned_card(d, "apparel", vc, vtag)
                else:
                    _click_apparel_color_card(d, vc, vtag)
                name = vc.get("name") or f"颜色#{vi+1}"
                try:
                    if all_sizes:
                        dets = collect_all_sizes_by_chip_scan(d, vtag, name, vc.get("price"),
                                                              vc.get("price_text", ""), parent_title)
                    else:
                        dets = collect_sizes_for_color(d, run_dir, vtag, name, vc.get("price"),
                                                       vc.get("price_text", ""), parent_title,
                                                       all_sizes=False)
                except Exception as e:
                    print(f"  细分 {name} 采集失败: {e}")
                    dets = [{"error": str(e), "sell_100_time": {"value": None, "unit": None, "method": "unavailable"},
                             "price_history": [], "evidence": {}}]
                for det in dets:
                    rank += 1
                    ev = det.get("evidence", {})
                    ev["series_popup_shot"] = vc.get("scan_shot") or popup.get("series_shot")
                    if vc.get("scan_shot"):
                        ev["series_card"] = {k: vc.get(k) for k in ("name", "sales_label", "price", "row", "col", "name_y", "scan_drag")}
                    all_skus.append({
                        "rank": rank,
                        "parent_rank": parent_rank,
                        "parent_title": parent_title,
                        "parent_sales_label_raw": card.get("sales_label_raw"),
                        "parent_sales_count": card.get("sales_count"),
                        "gender": det.get("gender") or detect_gender(parent_title),
                        "category": "apparel",
                        "variant_series_entry": popup.get("entry_text"),
                        "variant_rank_in_series": vi + 1,
                        "size_rank_in_color": det.get("size_order_in_color"),
                        "size_count_in_color": det.get("size_count_in_color"),
                        "variant_code": det.get("variant_code"),
                        "variant_title": det.get("variant_title") or name,
                        "color": det.get("color"),
                        "size": det.get("size"),
                        "spec_color": det.get("spec_color"),
                        "available_sizes": det.get("available_sizes", []),
                        "variant_sales_label_raw": "",
                        "variant_sales_count": None,
                        "variant_sales_note": SALES_NOTE,
                        "size_selection_note": det.get("size_selection_note"),
                        "current_price": det.get("current_price"),
                        "avg_transaction_price": det.get("avg_transaction_price"),
                        "lowest_ask_price": det.get("lowest_ask_price"),
                        "last_deal_price": det.get("last_deal_price"),
                        "release_price": det.get("release_price"),
                        "want_count": det.get("want_count"),
                        "sell_100_time": det.get("sell_100_time"),
                        "timeline_explicit_100_note": det.get("timeline_explicit_100_note"),
                        "timeline_tail": det.get("timeline_tail"),
                        "timeline_samples": det.get("timeline_samples", []),
                        "filter_applied": det.get("filter_applied"),
                        "price_history": det.get("price_history", []),
                        "price_history_source": det.get("price_history_source"),
                        "price_history_note": det.get("price_history_note"),
                        "timeline_scope_note": det.get("timeline_scope_note"),
                        "evidence_scope_warning": det.get("evidence_scope_warning"),
                        "chart_calibration": det.get("chart_calibration"),
                        "overseas": {},
                        "captured_at": now_iso(),
                        "evidence": ev,
                        "error": det.get("error"),
                    })
                    rec = all_skus[-1]
                    t100 = rec["sell_100_time"] or {}
                    print(f"  -> #{rank} {rec['variant_title']} | ¥{(rec['current_price'] or {}).get('value')} | "
                          f"100件 {t100.get('value')}{t100.get('unit') or ''} ({t100.get('method')}) "
                          f"| 走势 {len(rec['price_history'])} 点 | 筛选 {rec['filter_applied']}", flush=True)
                _save_incremental()
        except Exception as e:
            print(f"[apparel_collector] 商品 {parent_rank} 失败: {e}")
        # Return deterministically to the sorted brand result list; verify target card is present.
        for attempt in range(4):
            chk = d.see(f"p{parent_rank}_back{attempt}", retries=2)
            if (_find_grid_index(d, parent_title) is not None
                    and "最近购买" not in _texts(chk) and "立即购买" not in _texts(chk)):
                break
            _back(d)
        else:
            search_brand(d, brand)
    return {
        "meta": {
            "brand": brand,
            "category": "apparel",
            "collected_at": now_iso(),
            "granularity": "颜色/花样 × 尺码（服装细分 SKU）",
            "source_app": "得物 Mac 版 /Applications/DUApp.app (com.siwuai.duapp v6.7.1)",
            "method": "macOS GUI RPA（CGEvent + Apple Vision 中文 OCR + 价格曲线像素数字化）",
            "ranking": (f"得物品牌搜索「销量」排序前 {top} 个商品，每个取系列销量前 {variants_per_product} 个颜色/花样，"
                        + ("逐个遍历该颜色全部尺码芯片（颜色×尺码每条独立采集）" if all_sizes
                           else "每色仅取热卖尺码第 1 名")),
            "sell_100_definition": "「最近购买」按颜色×尺码筛选后，明确标注『仅展示最近100条购买记录』，第100条真实成交的相对时间",
            "no_fabrication_policy": "所有数值来自得物 App 真实界面；无法核实的字段保持 null/未获取",
            "run_dir": str(run_dir),
            "max_minutes": max_minutes,
            "budget_exceeded": budget_exceeded,
        },
        "skus": all_skus,
    }
