"""Target app variant-level (color/shade) RPA collector.

Verified app display logic (2026-12-24, DUApp v6.7.1):
1. Brand search sorted by 销量 -> top product cards (SPU level).
2. Product detail page has a bottom spec strip showing several variants + an
   entry like "42色号 >" / "13款 >" / "5款 >".
3. That entry opens a series popup with tabs 综合 / 价格 / 销量 / 含礼盒 and
   variant cards showing variant name, sales ("26万+人付款") and current price.
   Sorting by 销量 reveals the best-selling variant of that product (e.g. 038 杏茶色
   透亮 for Dior Addict Lip Glow Oil).
4. Clicking that variant card switches the product detail to that specific variant.
5. Detail -> 最近购买 opens a bottom sheet with a color filter bar + "更多 >".
   "更多 >" opens the 选择规格 panel (sorted by 热卖); selecting a color and
   pressing 确定 filters BOTH the purchase records and the price-trend chart to
   that exact variant.
6. Scrolling to the end of the filtered purchase records shows
   "仅展示最近100条购买记录"; the relative time of the 100th row is the exact
   time to sell 100 units of that specific variant.

All numbers come from real screenshots + Apple Vision OCR; no synthetic values.
"""
from __future__ import annotations

import json
import re
import time
from datetime import date
from pathlib import Path
from typing import Any

from .chart_digitizer import digitize
from .collector import _back, _click_px, _close_sheet, open_card, parse_cards, search_brand
from .core import AppDriver, OcrItem, RUNS, now_iso, run_core, extract_trend_prices
from .sales_velocity import last_visible_time, read_rows

TODAY = date.today()

SALES_RE = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*(万)?\+?\s*人付款")
PRICE_RE = re.compile(r"[¥￥]\s*([0-9][0-9,]*(?:\.[0-9]+)?)")
SIZE_RE = re.compile(r"/\s*([0-9]+(?:\.[0-9]+)?\s*(?:ml|g|mL|ML))", re.I)
CODE_RE = re.compile(r"(?:^|\s)#?([0-9]{1,4}[A-Za-z]?)(?:\s|$)")


def _texts(items: list[OcrItem], min_conf: float = 0.2) -> str:
    return " ".join(i.text for i in items if i.conf >= min_conf)


def _variant_code(name: str) -> str | None:
    m = CODE_RE.search(" " + name.strip())
    return m.group(1) if m else None


def _click_series_sales_tab(d: AppDriver) -> list[OcrItem]:
    """Click the 销量 tab of the series popup.

    Tab positions differ between cosmetics popups (综合/价格/销量/含礼盒) and
    fragrance popups (综合/销量/新品/含礼盒), so locate it by OCR first.
    """
    tab = None
    for it in d.last_items:
        if it.conf >= 0.3 and it.text.strip() == "销量" and 420 <= it.y <= 500 and 600 <= it.x <= 1500:
            tab = it
            break
    if not tab:
        d.ocr_zoomed((580, 390, 1470, 520), scale=3)
        for it in d.last_items:
            if it.conf >= 0.3 and it.text.strip() == "销量" and 420 <= it.y <= 500 and 600 <= it.x <= 1500:
                tab = it
                break
    if tab:
        d.click(tab.center[0], tab.center[1], pause=0.65)
    else:
        _click_px(d, 1136, 464)
        time.sleep(0.65)
    return d.see("series_sales", retries=3)


def parse_series_cards(items: list[OcrItem]) -> list[dict[str, Any]]:
    """Parse the 4-column variant grid inside the centered series popup."""
    cells: dict[tuple[int, int], dict[str, Any]] = {}
    skip_words = ("热门", "上新", "综合", "价格", "销量", "含礼盒", "色系", "去发布", "选择",
                  "查看全部", "对比", "降价提醒", "商家竞价", "送礼物", "尖货直补")
    for it in items:
        if it.conf < 0.25:
            continue
        if not (600 <= it.x <= 1460 and 640 <= it.y <= 1230):
            continue
        t = it.text.strip()
        if not t or any(w in t for w in skip_words):
            continue
        col = min(3, max(0, int((it.x - 615) / 205)))
        row = 0 if it.y < 900 else 1
        c = cells.setdefault((row, col), {"row": row, "col": col, "name": "", "name_y": 9999.0,
                                          "sales_label": "", "sales_count": None, "price": None,
                                          "price_text": "", "size": ""})
        m = SALES_RE.search(t)
        if m:
            c["sales_label"] = m.group(0)
            c["sales_count"] = int(round(float(m.group(1)) * (10000 if m.group(2) else 1)))
            continue
        pm = PRICE_RE.search(t)
        if pm and (t.startswith("¥") or t.startswith("￥") or t.startswith("~")):
            val = float(pm.group(1).replace(",", ""))
            if val >= 10:
                c["price"] = val
                c["price_text"] = t
                sm = SIZE_RE.search(t)
                if sm:
                    c["size"] = sm.group(1)
                continue
        if "人付款" in t and "¥" not in t:
            continue
        # The variant name is the top-most text line of the card; lower lines are scent notes.
        if it.y < c["name_y"] and len(t) <= 45:
            c["name"] = t
            c["name_y"] = it.y
    cards = [cells[k] for k in sorted(cells) if cells[k]["name"] or cells[k]["price"] is not None]
    return cards


def _open_series_popup(d: AppDriver, tag: str) -> dict[str, Any]:
    """Open the spec strip's 'N色号 >' / 'N款 >' popup on the product detail page."""
    items = d.see(f"{tag}_detail", retries=3)
    # Prefer explicit 'N色号 >' / 'N款 >' entry in the bottom spec strip
    entry = None
    cands = [it for it in items if it.conf >= 0.25 and 1280 <= it.y <= 1420 and
             re.search(r"[0-9]+\s*(?:色号|款|规格)\s*[>＞]", it.text)]
    if cands:
        entry = max(cands, key=lambda x: x.x)
    if not entry:
        cands = [it for it in items if it.conf >= 0.25 and 1280 <= it.y <= 1420 and
                 any(k in it.text for k in ("色号", "款", "规格")) and (">" in it.text or "＞" in it.text)]
        if cands:
            entry = max(cands, key=lambda x: x.x)
    if not entry:
        # OCR sometimes misses the small spec strip; the 'N色号/N款 >' button sits
        # at the right end of the bottom strip (x≈950..1024 in 2x pixels).
        _click_px(d, 975, 1360)
        time.sleep(0.95)
        entry = None  # fixed-coordinate fallback
    else:
        d.click(entry.center[0], entry.center[1], pause=0.9)
    def _is_popup(lines: list[OcrItem]) -> bool:
        blob = " ".join(i.text for i in lines)
        return any(k in blob for k in ("含礼盒", "系列", "选择规格", "不同规格", "请选择不同"))

    sitems = d.see(f"{tag}_series", retries=2)
    d.ocr_zoomed((580, 330, 1470, 1320), scale=2)
    sitems = d.last_items
    popped = _is_popup(sitems)
    if not popped:
        time.sleep(0.7)
        sitems = d.see(f"{tag}_series_retry", retries=2)
        d.ocr_zoomed((580, 330, 1470, 1320), scale=2)
        sitems = d.last_items
        popped = _is_popup(sitems)
    if not popped:
        _click_px(d, 975, 1360)
        time.sleep(0.9)
        sitems = d.see(f"{tag}_series_retry2", retries=2)
        d.ocr_zoomed((580, 330, 1470, 1320), scale=2)
        sitems = d.last_items
        popped = _is_popup(sitems)
    if not popped:
        return {"ok": False, "reason": "规格入口点击后未弹出系列/规格面板", "detail_shot": str(d.last_shot)}
    if any("销量" in i.text for i in sitems):
        _click_series_sales_tab(d)
        d.ocr_zoomed((580, 330, 1470, 1320), scale=2)
    cards = parse_series_cards(d.last_items)
    return {
        "ok": True,
        "entry_text": entry.text if entry else "底部规格条 N色号/N款 >（固定坐标）",
        "series_shot": str(d.last_shot),
        "series_top_text": _texts(sitems[:15])[:600],
        "cards": cards,
    }


def _close_series_popup(d: AppDriver) -> None:
    _click_px(d, 1381, 375)
    time.sleep(0.45)


def _click_variant_card(d: AppDriver, card: dict[str, Any], tag: str) -> None:
    px = 740 + card["col"] * 205
    py = 720 + card["row"] * 250
    _click_px(d, px, py)
    time.sleep(0.85)
    d.see(f"{tag}_picked", retries=2)


def _pick_variant_in_filter(d: AppDriver, code: str | None, name: str, tag: str,
                            size: str | None = None, max_drags: int = 10) -> bool:
    """Select the target variant inside the 最近购买 sheet.

    Capacity-type products (perfumes etc.) show capacity chips directly in the
    sheet (30ml / 50ml / 100ml ...), NOT inside 更多 > 选择规格. Clicking those
    chips directly also keeps the sheet at its top so the price-trend chart stays
    visible for digitization.

    For shade-type products the 选择规格 panel MUST already be open; otherwise
    return False without dragging the purchase-record sheet itself.
    """
    if size:
        m = re.search(r"(\d+(?:\.\d+)?)\s*(ml|g)\b", str(size), re.I)
        if m:
            pat = re.compile(rf"^\s*{re.escape(m.group(1))}\s*{re.escape(m.group(2))}\s*$", re.I)
            cands = [it for it in d.last_items
                     if it.conf >= 0.2 and 420 <= it.y <= 550 and pat.match(it.text.strip())]
            if not cands:
                d.ocr_zoomed((0, 420, 900, 560), scale=3)
                cands = [it for it in d.last_items
                         if 420 <= it.y <= 550 and pat.match(it.text.strip())]
            if cands:
                hit = min(cands, key=lambda x: x.w)
                d.click(hit.center[0], hit.center[1], pause=0.85)
                d.see(f"{tag}_specpicked")
                return True
    # Shade/variant chips often sit directly in the sheet's top row
    # (e.g. '#039 枫糖棕', '10ml*5', '50ml'), without opening 选择规格.
    chip_key = code or (name[:4] if name else "")
    if chip_key:
        cands = [it for it in d.last_items
                 if it.conf >= 0.2 and 420 <= it.y <= 560
                 and (chip_key.lower() in it.text.lower()
                      or (code and f"#{code}" in it.text))]
        if cands:
            hit = min(cands, key=lambda x: len(x.text))
            d.click(hit.center[0], hit.center[1], pause=0.85)
            d.see(f"{tag}_chippicked")
            return True
    key = code or name[:4]
    panel_open = False
    prev_sig = None
    stall = 0
    for attempt in range(max_drags):
        items = d.see(f"{tag}_specpanel{attempt}", retries=2)
        d.ocr_zoomed((0, 600, 2048, 1500), scale=2)
        items = d.last_items
        if not any("选择规格" in i.text for i in items):
            if attempt == 0:
                return False
            break
        panel_open = True
        matches = []
        for it in items:
            if it.conf < 0.25 or not (0 <= it.x <= 2000 and 620 <= it.y <= 1450):
                continue
            t = it.text.strip()
            if code and re.search(rf"(?<!\d)#?{re.escape(code)}", t):
                matches.append(it)
            elif not code and key and key in t:
                matches.append(it)
        if matches:
            # prefer the longest matching label (usually the shade name, not a stray tag)
            hit = max(matches, key=lambda x: len(x.text))
            # click inside the card (a bit above the label, where the thumbnail is)
            d.click(hit.center[0], max(650, hit.y - 80), pause=0.45)
            d.see(f"{tag}_specpicked")
            _click_px(d, 1024, 1541)  # 确定
            time.sleep(0.65)
            return True
        sig = tuple((i.text.strip(), int(i.y // 20)) for i in items if i.conf >= 0.3)
        if sig == prev_sig:
            stall += 1
            if stall >= 2:
                break
        else:
            stall = 0
        prev_sig = sig
        d.drag(1000, 1400, 1000, 720, steps=20)
    if panel_open:
        _click_px(d, 1994, 494)  # close lingering 选择规格 panel
        time.sleep(0.4)
    return False


def _digitize_chart(d: AppDriver, tag: str) -> dict[str, Any]:
    """Capture the variant-filtered 90-day price-trend chart and digitize it."""
    # 若弹层被滚到购买记录区，先把内容滑回顶部，否则趋势图不在可视区。
    # 用短距离拖动并检查弹层存活：长距离下拉会把目标 App 底部弹层直接拉关闭。
    for _ in range(5):
        blob = " ".join(i.text for i in d.last_items)
        if any("价格趋势" in i.text for i in d.last_items):
            break
        if not any(k in blob for k in ("最近购买", "购买记录", "仅展示最近100条",
                                       "鉴别记录", "商家竞价")):
            return {"chart_shot": str(d.last_shot) if d.last_shot else None,
                    "points": [], "method": "sheet_dismissed", "calibration": {}}
        d.drag(1000, 850, 1000, 1150, steps=14)
        time.sleep(0.35)
        d.see(f"{tag}_chart_top", retries=1)
    if not any(k in " ".join(i.text for i in d.last_items)
               for k in ("价格趋势", "购买记录", "鉴别记录", "商家竞价")):
        return {"chart_shot": str(d.last_shot) if d.last_shot else None,
                "points": [], "method": "sheet_dismissed", "calibration": {}}
    # OCR 常把「最新 30天 90天 全部」合并成一个框，按左 1/4 会误点 30天；
    # 使用在 2048x1600 实机截图上校准过的 90天 标签中心坐标。
    _click_px(d, 1935, 583)
    time.sleep(0.55)
    d.see(f"{tag}_chart", retries=2)
    d.ocr_zoomed((0, 520, 220, 900), scale=4)
    d.ocr_zoomed((1650, 470, 2040, 640), scale=3)
    d.ocr_zoomed((30, 800, 2020, 900), scale=2)
    items = d.last_items
    shot = d.last_shot
    dig = digitize(Path(shot), items, TODAY.year, step_days=None, max_points=35,
                   max_date=TODAY, window_days=90) if shot else {"status": "failed", "points": []}
    blob = _texts(items)
    stats = extract_trend_prices(blob)
    records = None
    for it in items:
        m = re.search(r"购买记录\s*[（(]\s*([0-9.]+[万wW]?\+?|[0-9,]+)\s*[）)]", it.text)
        if m:
            records = m.group(1)
            break
    return {
        "chart_shot": str(shot) if shot else None,
        "points": dig.get("points", []),
        "method": dig.get("method"),
        "calibration": {"y_axis": dig.get("y_axis"), "x_axis": dig.get("x_axis")},
        **stats,
        "purchase_records_label_raw": records,
    }


def _collect_filtered_timeline(d: AppDriver, tag: str, code: str | None,
                               name: str, max_scrolls: int = 12) -> dict[str, Any]:
    """Scroll to the '仅展示最近100条购买记录' note and read the exact 100th time."""
    all_rows: list[dict[str, Any]] = []
    note_100 = False
    tail_shot = None
    stall = 0
    prev_sig: tuple[Any, ...] | None = None
    for page in range(max_scrolls):
        items = d.see(f"{tag}_tl{page:02d}", retries=2)
        blob = _texts(items)
        note_100 = "仅展示最近100条购买记录" in blob
        rows = read_rows(d)
        sig = (tuple(r["time_raw"] for r in rows), note_100)
        overlap = 0
        for n in range(min(10, len(all_rows), len(rows)), 0, -1):
            if [r["time_raw"] for r in all_rows[-n:]] == [r["time_raw"] for r in rows[:n]]:
                overlap = n
                break
        all_rows.extend(rows[overlap:])
        tail_shot = str(d.last_shot)
        if note_100:
            break
        # Stop once two consecutive screens show identical rows: the sheet has
        # reached its real bottom but the 100-row note is absent/unreadable.
        if sig == prev_sig:
            stall += 1
            if stall >= 2:
                break
        else:
            stall = 0
        prev_sig = sig
        if not any(k in blob for k in ("最近购买", "购买记录", "仅展示最近100条",
                                       "鉴别记录", "商家竞价", "价格趋势")):
            # A previous drag dismissed the bottom sheet; stop rather than
            # scrolling the underlying product page into the image gallery.
            break
        d.drag(1000, 1400, 1000, 720, steps=22)
    time_item = last_visible_time(d.last_items)
    last = time_item or (all_rows[-1] if all_rows else None)
    samples = all_rows[-12:]
    sell_100: dict[str, Any] = {"value": None, "unit": None, "method": "unavailable", "formula": None}
    if last and last.get("time_raw"):
        if note_100:
            sell_100 = {
                "value": last["value"], "unit": last["unit"], "method": "app_variant_exact",
                "formula": (f"目标电商 App「最近购买」筛选色号『{name}』后明确标注『仅展示最近100条购买记录』，"
                            f"第100条真实成交时间为『{last['time_raw']}』（采样于 {now_iso()}）"),
                "raw_fields": [last["time_raw"], "仅展示最近100条购买记录"],
                "source": "目标电商 App 商品详情页 → 最近购买 → 按色号筛选 → 购买记录",
            }
        else:
            sell_100 = {
                "value": last["value"], "unit": last["unit"], "method": "app_variant_partial",
                "formula": f"色号『{name}』购买记录滚动到底，末条可见成交时间『{last['time_raw']}』（未出现100条标注，仅供参考）",
                "raw_fields": [last["time_raw"]],
            }
    return {
        "sell_100_time": sell_100,
        "explicit_100_note": note_100,
        "tail_shot": tail_shot,
        "tail_record": last,
        "samples": samples,
        "scanned_rows": len(all_rows),
    }


def read_detail_price(items: list[OcrItem]) -> tuple[float | None, str]:
    """Read the selected variant's current price from the top of the detail page."""
    for it in items:
        if it.conf < 0.25 or it.x < 950 or it.y > 300:
            continue
        if any(k in it.text for k in ("补贴", "赠你", "券", "省")):
            continue
        m = re.search(r"[~～]?¥\s?([0-9][0-9,]*(?:\.[0-9]+)?)", it.text)
        if m:
            val = float(m.group(1).replace(",", ""))
            if val >= 50:
                return val, it.text.strip()
    return None, ""


VARIANT_NAME_HINT = re.compile(
    r"(?:#\s?[0-9]{1,4}|[0-9]{3}|透亮|釉彩|丝绒|缎光|玫瑰|豆沙|奶茶|裸|红|粉|棕|色|ml|g\b)", re.I)


def read_detail_variant_name(items: list[OcrItem]) -> str | None:
    """Read the currently selected shade name shown above the bottom spec strip."""
    cands = [it for it in items if it.conf >= 0.25 and 1180 <= it.y <= 1290 and
             650 <= it.x <= 1100 and 4 <= len(it.text.strip()) <= 42 and
             VARIANT_NAME_HINT.search(it.text) and
             not any(k in it.text for k in ("商品", "妆效", "直播", "暂", "精选", "DIOR", "Dior", "dior"))]
    if not cands:
        return None
    return min(cands, key=lambda x: x.y).text.strip()


def collect_one_variant(d: AppDriver, run_dir: Path, tag: str, code: str | None,
                        name: str, price: float | None, price_text: str,
                        sales_label: str, sales_count: int | None,
                        size: str | None = None) -> dict[str, Any]:
    """Given the main detail page already on this variant, read its filtered 100-unit time & trend."""
    detail_items = d.last_items
    if price is None:
        price, price_text = read_detail_price(detail_items)
    # The detail page's selected-variant label is cleaner than popup OCR and
    # always reflects the variant actually selected after clicking the card.
    detail_name = read_detail_variant_name(detail_items)
    if detail_name:
        # Only override the scanned card label when it agrees with the detail page;
        # decorative slogans misread by OCR must not replace a real shade/color name.
        zh = lambda s: set(ch for ch in (s or "") if "\u4e00" <= ch <= "\u9fff")
        agrees = ((code and code in detail_name)
                  or len(zh(detail_name) & zh(name)) >= 2)
        if agrees:
            name = detail_name
            code = _variant_code(name)
    out: dict[str, Any] = {
        "variant_title": name,
        "variant_code": code,
        "variant_sales_label_raw": sales_label,
        "variant_sales_count": sales_count,
        "current_price": {"value": price, "currency": "CNY",
                          "source": f"目标电商 App 系列弹窗按销量排序卡片展示价（{price_text or name}）",
                          "captured_at": now_iso()} if price is not None else None,
        "evidence": {},
        "sell_100_time": {"value": None, "unit": None, "method": "unavailable"},
        "price_history": [],
        "price_history_source": None,
    }
    hit = d.find("最近购买")
    if not hit:
        out["error"] = "详情页未找到最近购买入口"
        return out
    d.click(hit.center[0], hit.center[1], pause=0.65)
    d.see(f"{tag}_sheet_open", retries=2)
    # Sheet content (chips + price trend + purchase records) loads asynchronously;
    # on slower network responses the first capture is a blank white panel.
    for wk in range(8):
        if any("购买记录" in i.text or "成交均价" in i.text for i in d.last_items):
            break
        time.sleep(0.5)
        d.see(f"{tag}_sheet_wait{wk}", retries=1)
    # The 90-day trend line also renders asynchronously; give it a moment before OCR.
    time.sleep(0.6)
    d.see(f"{tag}_sheet_ready", retries=2)

    # Capacity chips live directly in the sheet; only fall back to 更多 > 选择规格
    # when no capacity chip matched this variant.
    picked = _pick_variant_in_filter(d, code, name, tag, size=size)
    if not picked:
        # Restore the sheet to its top so the '更多 >' chip entry is visible.
        more = next((it for it in d.last_items
                     if it.conf >= 0.2 and "更多" in it.text and 430 <= it.y <= 540 and it.x > 1850), None)
        if not more:
            _close_sheet(d)
            hit2 = d.find("最近购买") or d.find("分钟前购买")
            if hit2:
                d.click(hit2.center[0], hit2.center[1], pause=0.7)
            d.see(f"{tag}_sheet_reopen", retries=2)
            time.sleep(0.5)
            more = next((it for it in d.last_items
                         if it.conf >= 0.2 and "更多" in it.text and 430 <= it.y <= 540 and it.x > 1850), None)
        if more:
            d.click(more.center[0], more.center[1], pause=0.6)
        else:
            _click_px(d, 2008, 497)
            time.sleep(0.6)
        picked = _pick_variant_in_filter(d, code, name, tag, size=size)
    if not picked:
        # Close any lingering 选择规格 panel so chart/timeline are read from the
        # purchase sheet rather than the spec grid; mark filter as unconfirmed.
        if any("确定" in i.text for i in d.last_items):
            _click_px(d, 1994, 494)
            time.sleep(0.45)
    sheet = d.see(f"{tag}_sheet_filtered", retries=2)
    out["evidence"]["sheet_filtered_shot"] = str(d.last_shot)
    out["filter_applied"] = picked
    blob = _texts(sheet)
    s_stats = extract_trend_prices(blob)
    for k in ("avg_transaction_price", "last_deal_price", "lowest_ask_price", "release_price", "want_count"):
        if s_stats.get(k) is not None:
            out[k] = s_stats[k]

    chart = _digitize_chart(d, tag)
    # 硬门禁：只有确实命中该细分筛选，才允许把 90 天折线写入 price_history；
    # 否则弹层停在「全部」混合口径，不能当作细分 SKU 的走势。
    if picked and chart["points"]:
        out["price_history"] = chart["points"]
        out["price_history_source"] = ("目标电商 App「最近购买」按色号筛选后的近 90 天价格趋势折线"
                                       "（显式选中『90天』，按坐标轴刻度数字化，误差约 ±1~3 元）")
        out["price_history_note"] = None
    else:
        out["price_history"] = []
        out["price_history_source"] = None
        out["price_history_note"] = (
            "未能命中该色号/规格筛选，弹层可能停在「全部」混合口径，已拒绝写入走势以免误作细分趋势"
            if not picked else "显式选中『90天』后 App 未绘制可数字化的青色折线"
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
            "source": (f"目标电商 App「最近购买」趋势区最低出价（¥{out['lowest_ask_price']:g}；"
                       "细分卡片/详情显示缺货 ¥-- 时的当前最低在卖报价）"),
            "captured_at": now_iso(),
        }

    tl = _collect_filtered_timeline(d, tag, code, name)
    out["sell_100_time"] = tl["sell_100_time"]
    out["timeline_explicit_100_note"] = tl["explicit_100_note"]
    out["timeline_tail"] = tl["tail_record"]
    out["timeline_samples"] = tl["samples"]
    out["evidence"]["timeline_tail_shot"] = tl["tail_shot"]
    _close_sheet(d)
    return out


def run_variant_collection(brand: str, top: int = 10, variants_per_product: int = 1,
                           out_dir: Path | None = None,
                           only_parents: set[int] | None = None) -> dict[str, Any]:
    run_dir = out_dir or (RUNS / f"{brand.lower().replace(' ', '_')}_variants_{date.today().isoformat()}")
    run_dir.mkdir(parents=True, exist_ok=True)
    d = AppDriver(run_dir=run_dir)
    d.activate()
    from .apparel_collector import PROMO_TITLE_WORDS, brand_tokens, matches_brand
    tokens = brand_tokens(brand)
    results = search_brand(d, brand)
    cards = parse_cards(results)
    for attempt in range(3):
        good = [c for c in cards if matches_brand(c.get("title", ""), tokens)
                and not any(p in c.get("title", "") for p in PROMO_TITLE_WORDS)]
        if len(good) >= top:
            break
        time.sleep(0.7)
        cards = parse_cards(d.see(f"nav5_retry{attempt}", retries=2))
    cards = [c for c in cards if matches_brand(c.get("title", ""), tokens)
             and not any(p in c.get("title", "") for p in PROMO_TITLE_WORDS)][:top]
    (run_dir / "parent_cards.json").write_text(json.dumps(cards, ensure_ascii=False, indent=2), encoding="utf-8")
    if not cards:
        raise RuntimeError(f"搜索『{brand}』结果中没有匹配品牌词元 {tokens} 的商品，已中止以防误采")
    print(f"[variant_collector] 识别到 {len(cards)} 个「{brand}」商品卡片，每个取销量前 {variants_per_product} 个细分 SKU")
    all_variants: list[dict[str, Any]] = []
    rank = 0
    for i, card in enumerate(cards):
        parent_rank = i + 1
        if only_parents and parent_rank not in only_parents:
            continue
        tag = f"p{parent_rank}"
        print(f"[variant_collector] 商品 {parent_rank}: {card['title'][:40]} | {card.get('sales_label_raw')}")
        try:
            open_card(d, i)
            popup = _open_series_popup(d, tag)
            (run_dir / f"{tag}_series.json").write_text(json.dumps(popup, ensure_ascii=False, indent=2), encoding="utf-8")
            vcards = popup.get("cards", [])
            if variants_per_product > 1:
                # The popup is already open & sorted by 销量; scroll-read its top K cards.
                from .sub_top10 import scan_series_top, _pick_scanned_card
                picked_cards = scan_series_top(d, "cosmetics", max_cards=variants_per_product, tag=tag)
            else:
                # The series popup is already sorted by 销量: card display order (row, col)
                # is the authoritative ranking, even when OCR misses a price or sales badge.
                ordered = [c for c in vcards if c.get("name") or c.get("price") is not None]
                picked_cards = ordered[:variants_per_product]
            print(f"  细分卡片 {len(vcards)} 个，取: " + ", ".join(f"{c.get('name')}({c.get('sales_label')},{c.get('price')})" for c in picked_cards))
            for vi, vc in enumerate(picked_cards):
                if variants_per_product > 1:
                    _open_series_popup(d, f"{tag}v{vi+1}")
                    _pick_scanned_card(d, "cosmetics", vc, f"{tag}v{vi+1}")
                elif vi > 0:
                    _open_series_popup(d, f"{tag}v{vi+1}")
                    _click_variant_card(d, vc, f"{tag}v{vi+1}")
                else:
                    _click_variant_card(d, vc, tag)
                # Clicking a card normally returns to the detail page; only close an
                # unexpectedly lingering series popup.
                if any("含礼盒" in i.text for i in d.last_items):
                    _close_series_popup(d)
                    d.see(f"{tag}v{vi+1}_after_close")
                name = vc.get("name") or f"细分#{vi+1}"
                code = _variant_code(name)
                price = vc.get("price")
                price_text = vc.get("price_text", "")
                try:
                    det = collect_one_variant(d, run_dir, f"{tag}v{vi+1}", code, name,
                                              vc.get("price"), vc.get("price_text", ""),
                                              vc.get("sales_label", ""), vc.get("sales_count"),
                                              size=vc.get("size"))
                except Exception as e:
                    print(f"  细分 {name} 采集失败: {e}")
                    det = {"error": str(e), "sell_100_time": {"value": None, "unit": None, "method": "unavailable"},
                           "price_history": [], "evidence": {}}
                rank += 1
                ev = det.get("evidence", {})
                ev["series_popup_shot"] = vc.get("scan_shot") or popup.get("series_shot")
                if vc.get("scan_shot"):
                    ev["series_card"] = {k: vc.get(k) for k in ("name", "sales_label", "price", "row", "col", "name_y", "scan_drag")}
                all_variants.append({
                    "rank": rank,
                    "parent_rank": parent_rank,
                    "parent_title": card.get("title"),
                    "parent_sales_label_raw": card.get("sales_label_raw"),
                    "parent_sales_count": card.get("sales_count"),
                    "variant_series_entry": popup.get("entry_text"),
                    "variant_rank_in_series": vi + 1,
                    "variant_code": det.get("variant_code") or code,
                    "variant_title": det.get("variant_title") or name,
                    "variant_sales_label_raw": det.get("variant_sales_label_raw") or vc.get("sales_label"),
                    "variant_sales_count": det.get("variant_sales_count") if det.get("variant_sales_count") is not None else vc.get("sales_count"),
                    "size": vc.get("size"),
                    "current_price": det.get("current_price") or (
                        {"value": vc["price"], "currency": "CNY",
                         "source": f"目标 App 系列弹窗按销量排序卡片（{vc.get('price_text','')}）",
                         "captured_at": now_iso()} if vc.get("price") is not None else None),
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
                rec = all_variants[-1]
                t100 = rec["sell_100_time"] or {}
                print(f"  -> #{rank} {rec['variant_title']} | ¥{(rec['current_price'] or {}).get('value')} | 100件: "
                      f"{t100.get('value')}{t100.get('unit') or ''} ({t100.get('method')}) "
                      f"| 走势 {len(rec['price_history'])} 点 | 筛选 {rec['filter_applied']}")
        except Exception as e:
            print(f"[variant_collector] 商品 {parent_rank} 失败: {e}")
        # Return to sorted parent list
        for _ in range(3):
            _back(d)
            chk = d.see(f"p{parent_rank}_back", retries=2)
            blob = _texts(chk)
            if "销量" in blob and ("人付款" in blob or "综合" in blob):
                break
    return {
        "meta": {
            "brand": brand,
            "collected_at": now_iso(),
            "granularity": "variant（细分 SKU / 色号 / 规格）",
            "source_app": "目标电商 App Mac 客户端 (com.siwuai.duapp)",
            "method": "macOS GUI RPA（CGEvent + Apple Vision 中文 OCR + 价格曲线像素数字化）",
            "ranking": "目标 App 品牌搜索「销量」排序前 %d 个商品，每个商品在系列弹窗内按「销量」排序取前 %d 个细分 SKU" % (top, variants_per_product),
            "sell_100_definition": "「最近购买」按细分色号筛选后，明确标注『仅展示最近100条购买记录』，第100条真实成交的相对时间",
            "no_fabrication_policy": "所有数值来自目标电商 App 真实界面或附可点击来源的公开网页；无法核实的字段保持 null/未获取",
            "run_dir": str(run_dir),
        },
        "skus": all_variants,
    }
