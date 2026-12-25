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


def _pick_color_and_size(d: AppDriver, color_name: str, tag: str) -> dict[str, Any]:
    """Choose color in 选择规格 panel, confirm, then pick its top size chip."""
    out: dict[str, Any] = {"color": None, "size": None, "chip": None, "color_shot": None, "chip_shot": None}
    panel = d.see(f"{tag}_specpanel", retries=2)
    if not any("选择规格" in i.text for i in panel):
        _click_px(d, 1998, 482)
        time.sleep(0.7)
        panel = d.see(f"{tag}_specpanel_retry", retries=2)
    if not any("选择规格" in i.text for i in panel):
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
                chips.append({"x": it.x, "text": t, "color": m.group(1).strip(), "size": m.group(2).strip()})
    chips.sort(key=lambda c: c["x"])
    out["available_sizes"] = [c["size"] for c in chips]
    # Some apparel detail sheets list all color×size chips in alphabetical size
    # order instead of hot-selling order. Detect that case and rank by real
    # purchase-record frequency for the chosen color.
    same_color = [c for c in chips if c["color"].lower() == (color_name.split("/")[-1]).lower()]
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


def collect_one_apparel_variant(d: AppDriver, run_dir: Path, tag: str,
                                color_name: str, color_price: float | None,
                                color_price_text: str, parent_title: str) -> dict[str, Any]:
    """From the apparel detail page, drill into color × size and read its real 100-unit time & trend."""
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
                           only_parents: set[int] | None = None) -> dict[str, Any]:
    run_dir = out_dir or (RUNS / f"{brand.lower().replace(' ', '_')}_apparel_{date.today().isoformat()}")
    run_dir.mkdir(parents=True, exist_ok=True)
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
    print(f"[apparel_collector] 识别到 {len(cards)} 个「{brand}」有效商品，每个取销量前 {variants_per_product} 个颜色×尺码")
    all_skus: list[dict[str, Any]] = []
    rank = 0
    for i, card in enumerate(cards):
        parent_rank = i + 1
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
                vtag = f"{tag}v{vi+1}"
                _open_apparel_series(d, vtag)
                if variants_per_product > 1:
                    _pick_scanned_card(d, "apparel", vc, vtag)
                else:
                    _click_apparel_color_card(d, vc, vtag)
                name = vc.get("name") or f"颜色#{vi+1}"
                try:
                    det = collect_one_apparel_variant(d, run_dir, vtag, name, vc.get("price"),
                                                      vc.get("price_text", ""), parent_title)
                except Exception as e:
                    print(f"  细分 {name} 采集失败: {e}")
                    det = {"error": str(e), "sell_100_time": {"value": None, "unit": None, "method": "unavailable"},
                           "price_history": [], "evidence": {}}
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
                    "variant_code": det.get("variant_code"),
                    "variant_title": det.get("variant_title") or name,
                    "color": det.get("color"),
                    "size": det.get("size"),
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
                      f"| 走势 {len(rec['price_history'])} 点 | 筛选 {rec['filter_applied']}")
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
            "ranking": f"得物品牌搜索「销量」排序前 {top} 个商品，每个取颜色销量前 {variants_per_product} 名，再取该颜色热卖尺码第 1 名",
            "sell_100_definition": "「最近购买」按颜色×尺码筛选后，明确标注『仅展示最近100条购买记录』，第100条真实成交的相对时间",
            "no_fabrication_policy": "所有数值来自得物 App 真实界面；无法核实的字段保持 null/未获取",
            "run_dir": str(run_dir),
        },
        "skus": all_skus,
    }
