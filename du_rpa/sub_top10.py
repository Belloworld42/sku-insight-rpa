"""Collect the top-10 sub-SKUs (by 销量) inside each of the brand's top-10 products.

The target app series popup shows 4 columns × ~2.5 rows of sub-SKUs at a time, sorted
by 销量 after tapping the 销量 tab. Scrolling the popup by ~240 px advances it by
~224 px (slightly less than one 276 px card row), so consecutive screens overlap
by roughly one row; deduplicating screen parses in scroll order therefore yields
the authoritative sales ranking of sub-SKUs.

For cosmetics each card carries a real "x人付款" badge. For apparel the popup only
shows color/pattern + price, so the sorted card order is the ranking (the hottest
size of each color is then selected from real purchase records, as in
apparel_collector.py).

All values come from real screenshots + Apple Vision OCR; no synthetic values.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from .apparel_collector import (
    _open_apparel_series, _open_verified_card, brand_tokens,
    collect_one_apparel_variant,
)
from .assemble import merge_overseas, write_csv
from .collector import _back, _close_sheet, parse_cards, search_brand
from .core import AppDriver, DATA, OcrItem, ROOT, RUNS, now_iso
from .ui_builder import build_html
from .variant_collector import (
    PRICE_RE, SALES_RE, SIZE_RE, _collect_filtered_timeline, _digitize_chart,
    _open_series_popup, _texts, _variant_code, collect_one_variant,
    read_detail_price,
)

POPUP_ZOOM = (580, 330, 1470, 1360)
DRAG_X = 1024
DRAG_Y1, DRAG_Y2 = 1180, 940
SKIP_WORDS = (
    "热门", "上新", "综合", "价格", "销量", "新品", "含礼盒", "色系", "去发布",
    "选择", "查看全部", "对比", "降价提醒", "商家竞价", "送礼物", "尖货直补",
    "热门系列", "尺码", "领型", "版型", "功能", "衣长", "厚度", "筛选了",
)


BAD_NAME_RE = re.compile(r"[。！？；，,、]|特别好闻|好闻|好看|推荐|购买|评价|香评")


def _popup_open(items: list[OcrItem]) -> bool:
    blob = " ".join(i.text for i in items)
    if "立即购买" in blob or "选择规格" in blob:
        return False
    tabs = any(i.conf >= 0.2 and 580 <= i.x <= 1380 and 380 <= i.y <= 560
               and "综合" in i.text and ("销量" in i.text or "价格" in i.text)
               for i in items)
    prices = sum(1 for i in items if i.conf >= 0.2 and 600 <= i.x <= 1480
                 and 640 <= i.y <= 1340 and ("¥" in i.text or "￥" in i.text))
    return prices >= 3 and (tabs or "销量" in blob or "色号" in blob or "热门" in blob)


def _popup_cards(items: list[OcrItem], category: str) -> list[dict[str, Any]]:
    """Parse all visible variant cards (up to 3 rows) with their OCR anchor positions."""
    step = 208 if category == "apparel" else 205
    y_min = 760 if category == "apparel" else 640
    y_max = 1340
    anchors: list[OcrItem] = []
    for it in items:
        t = it.text.strip()
        if (it.conf >= 0.25 and 600 <= it.x <= 1480 and y_min <= it.y <= y_max
                and t and not any(w in t for w in SKIP_WORDS) and not BAD_NAME_RE.search(t)
                and "人付款" not in t and "¥" not in t and "￥" not in t
                and len(t) <= 32 and not re.fullmatch(r"[0-9.]+", t)):
            anchors.append(it)
    # Cluster name-anchor y positions into rows (row pitch ≈ 275 px)
    anchors.sort(key=lambda a: a.y)
    rows: list[float] = []
    for a in anchors:
        if not rows or a.y - rows[-1] > 90:
            rows.append(a.y)
        else:
            rows[-1] = (rows[-1] + a.y) / 2
    cells: dict[tuple[int, int], dict[str, Any]] = {}
    for it in items:
        if it.conf < 0.25 or not (600 <= it.x <= 1480 and y_min <= it.y <= y_max):
            continue
        t = it.text.strip()
        if not t or any(w in t for w in SKIP_WORDS):
            continue
        col = min(3, max(0, int((it.x - 615) / step)))
        if not rows:
            continue
        row = min(range(len(rows)), key=lambda r: abs(it.y - rows[r]))
        c = cells.setdefault((row, col), {
            "row": row, "col": col, "name": "", "name_y": 9999.0, "name_x": 0.0,
            "sales_label": "", "sales_count": None, "price": None,
            "price_text": "", "size": "",
        })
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
        if "人付款" in t:
            continue
        if (it.y < c["name_y"] and len(t) <= 32 and not BAD_NAME_RE.search(t)
                and not re.fullmatch(r"[0-9.]+", t)):
            c["name"] = t
            c["name_y"] = it.y
            c["name_x"] = it.x
    out = [cells[k] for k in sorted(cells) if cells[k]["name"] or cells[k]["price"] is not None]
    # Drop spurious single-token OCR fragments that lack both price and sales
    return [c for c in out if c["price"] is not None or c["sales_label"] or len(c["name"]) >= 3]


def _card_key(c: dict[str, Any]) -> tuple:
    if c.get("sales_label"):
        return (c["sales_label"], c.get("price"), int(c.get("col") or 0))
    return ((c.get("name") or "")[:4], c.get("price"), int(c.get("col") or 0))


SCROLL_STEP_PX = 224  # fallback content shift for a 1180→940 drag inside the popup


def _median(vals: list[float], fallback: float) -> float:
    if not vals:
        return fallback
    s = sorted(vals)
    return s[len(s) // 2]


def _estimate_shift(prev: list[dict[str, Any]], cur: list[dict[str, Any]]) -> float:
    """Measure actual popup scroll shift by matching overlapping card y positions."""
    diffs = []
    for a in prev:
        ay = float(a.get("name_y") or 0)
        if not (400 <= ay <= 1350):
            continue
        for b in cur:
            by = float(b.get("name_y") or 0)
            if a.get("col") != b.get("col") or not (400 <= by <= 1350):
                continue
            d = ay - by
            if 120 <= d <= 360:
                diffs.append(d)
    return _median(diffs, SCROLL_STEP_PX)


def scan_series_top(d: AppDriver, category: str, max_cards: int = 10,
                    max_drags: int = 5, tag: str = "scan") -> list[dict[str, Any]]:
    """Open sorted series popup and scroll-read up to `max_cards` sub-SKU cards.

    The vertical drag shift and card-row pitch are calibrated from overlapping
    screenshots (popup geometry varies between cosmetics/apparel and gift sets),
    yielding stable absolute grid coordinates (row, col) for deduplication and
    ranking across scrolls.
    """
    d.ocr_zoomed(POPUP_ZOOM, scale=2)
    first = _popup_cards(d.last_items, category)
    ys = sorted({round(float(c.get("name_y") or 0) / 20) * 20 for c in first
                 if 400 <= float(c.get("name_y") or 0) <= 1350})
    gaps = [b - a for a, b in zip(ys, ys[1:]) if b - a >= 120]
    row_pitch = _median(gaps, 250.0 if category == "apparel" else 276.0)
    anchor0 = min((float(c.get("name_y") or 9999) for c in first), default=890.0 if category == "apparel" else 758.0)
    entries: dict[tuple[int, int], dict[str, Any]] = {}
    shift_total = 0.0
    prev_screen = first
    stall = 0
    for step in range(max_drags + 1):
        if step > 0 and not _popup_open(d.last_items):
            break
        cards = _popup_cards(d.last_items, category)
        if step > 0:
            shift_total += _estimate_shift(prev_screen, cards)
        prev_screen = cards
        added = 0
        for c in cards:
            vy = float(c.get("name_y") or 0) + shift_total
            row = int(round((vy - anchor0) / row_pitch))
            col = int(c.get("col") or 0)
            if row < 0:
                continue
            key = (row, col)
            prev = entries.get(key)
            align_err = abs(vy - (anchor0 + row * row_pitch))
            prev_align = abs(prev["vy"] - (anchor0 + row * row_pitch)) if prev else 9999
            if prev is None:
                entries[key] = {"row": row, "col": col, "vy": vy, "card": c,
                                "drag": step, "shot": str(d.last_shot)}
                added += 1
                continue
            prev_score = (int(bool(prev["card"].get("sales_label")))
                          + int(prev["card"].get("price") is not None))
            new_score = (int(bool(c.get("sales_label")))
                         + int(c.get("price") is not None))
            prev_clip = abs(float(prev["card"].get("name_y") or 0) - 920)
            new_clip = abs(float(c.get("name_y") or 0) - 920)
            if (new_score > prev_score
                    or (new_score == prev_score and new_clip < prev_clip - 80)
                    or (new_score == prev_score and abs(new_clip - prev_clip) <= 80 and align_err < prev_align - 40)):
                prev["card"] = c
                prev["vy"] = vy
                prev["drag"] = step
                prev["shot"] = str(d.last_shot)
        ordered = [entries[k]["card"] for k in sorted(entries)[:max_cards]]
        # Some series popups (e.g. gift-bag sets) show only name + price with no
        # "x人付款" badge; the sorted card order is still the sales ranking.
        complete = (len(ordered) >= max_cards and all(
            c.get("price") is not None or len(c.get("name") or "") >= 3
            for c in ordered))
        if complete:
            break
        if step >= max_drags:
            break
        if added == 0 and not complete:
            stall += 1
            if stall >= 2:
                break
        else:
            stall = 0
        d.drag(DRAG_X, DRAG_Y1, DRAG_X, DRAG_Y2, steps=20)
        d.see(f"{tag}_scan{step}", retries=2)
        d.ocr_zoomed(POPUP_ZOOM, scale=2)
    out = []
    seen_sales: set[str] = set()
    seen_names: set[tuple] = set()
    for key in sorted(entries):
        e = entries[key]
        c = dict(e["card"])
        sales = (c.get("sales_label") or "").strip()
        nkey = ((c.get("name") or "")[:6], c.get("price"))
        if sales:
            if sales in seen_sales:
                continue
            seen_sales.add(sales)
        elif nkey[0] and nkey in seen_names:
            continue
        seen_names.add(nkey)
        c["row"] = e["row"]
        c["col"] = e["col"]
        c["scan_drag"] = int(e["drag"])
        c["scan_shot"] = e.get("shot")
        out.append(c)
        if len(out) >= max_cards:
            break
    # Close the scrolled popup so the next _open_*_series starts cleanly.
    from .variant_collector import _close_series_popup
    _close_series_popup(d)
    d.see(f"{tag}_scan_closed", retries=2)
    return out


def _open_sorted_popup(d: AppDriver, category: str, tag: str) -> bool:
    if category == "apparel":
        return bool(_open_apparel_series(d, tag).get("ok"))
    return bool(_open_series_popup(d, tag).get("ok"))


def _pick_scanned_card(d: AppDriver, category: str, card: dict[str, Any], tag: str) -> str | None:
    """Re-open the sorted series popup, scroll to the card's screen, and click it."""
    target_drag = int(card.get("scan_drag") or 0)
    for step in range(target_drag):
        d.drag(DRAG_X, DRAG_Y1, DRAG_X, DRAG_Y2, steps=20)
        d.see(f"{tag}_re_scroll{step}", retries=2)
    d.ocr_zoomed(POPUP_ZOOM, scale=2)
    items = d.last_items
    name = (card.get("name") or "").strip()
    sales = (card.get("sales_label") or "").strip()
    hit = None
    # Prefer exact sales badge + column match (robust against garbled shade-name OCR).
    if sales:
        col = int(card.get("col") or 0)
        cands = [i for i in items if i.conf >= 0.2 and sales in i.text
                 and 600 <= i.x <= 1480 and 500 <= i.y <= 1350]
        if cands:
            hit = min(cands, key=lambda i: abs(i.x - (660 + col * 205)))
    if not hit and len(name) >= 3:
        cands = [i for i in items if i.conf >= 0.2 and name[:4] in i.text
                 and 600 <= i.x <= 1480 and 500 <= i.y <= 1350]
        if cands:
            hit = min(cands, key=lambda i: abs(i.y - float(card.get("name_y") or 900)))
    if hit:
        # Click inside the product image above the name/sales line.
        cx = max(660, min(1420, hit.x + 25))
        cy = max(600, min(1250, hit.y - 65))
        d.click(cx, cy, pause=0.9)
    else:
        # Fallback to the grid coordinate recorded at scan time.
        col = int(card.get("col") or 0)
        row = int(card.get("row") or 0)
        px = (715 if category == "apparel" else 740) + col * (208 if category == "apparel" else 205)
        py = (845 if category == "apparel" else 700) + row * 276
        d.click(px, py, pause=0.9)
    d.see(f"{tag}_clicked", retries=2)
    return str(d.last_shot) if d.last_shot else None


def _parent_cards(d: AppDriver, brand: str, category: str,
                  top: int) -> list[dict[str, Any]]:
    from .apparel_collector import PROMO_TITLE_WORDS, matches_brand
    tokens = brand_tokens(brand)
    results = search_brand(d, brand)
    cards = parse_cards(results)
    for _ in range(3):
        good = [c for c in cards if matches_brand(c.get("title", ""), tokens)
                and not any(p in c.get("title", "") for p in PROMO_TITLE_WORDS)]
        if len(good) >= top:
            break
        time.sleep(0.7)
        cards = parse_cards(d.see("nav5_retry_top10", retries=2))
    cards = [c for c in cards if matches_brand(c.get("title", ""), tokens)
             and not any(p in c.get("title", "") for p in PROMO_TITLE_WORDS)]
    if not cards:
        raise RuntimeError(f"搜索『{brand}』结果中没有匹配品牌词元 {tokens} 的商品，已中止以防误采")
    return cards[:top]


def _open_cosmetics_verified_card(d: AppDriver, brand: str, idx: int,
                                 parent_title: str, tag: str) -> bool:
    """Ensure the opened cosmetics detail actually matches the target parent card."""
    from .collector import open_card, parse_cards, search_brand
    title = re.sub(r"[A-Za-z0-9]+", " ", parent_title or "")
    bigrams = {title[k:k + 2] for k in range(len(title) - 1)
               if re.fullmatch(r"[\u4e00-\u9fff]{2}", title[k:k + 2])}
    for attempt in range(4):
        grid = parse_cards(d.last_items)
        pos = next((i for i, c in enumerate(grid) if c.get("title") == parent_title), None)
        if pos is None:
            search_brand(d, brand)
            grid = parse_cards(d.see(f"{tag}_resync", retries=2))
            pos = next((i for i, c in enumerate(grid) if c.get("title") == parent_title), None)
        if pos is None:
            continue
        open_card(d, pos)
        items = d.see(f"{tag}_detail_verify", retries=2)
        blob = _texts(items)
        hits = sum(1 for g in bigrams if g in blob)
        if not bigrams or hits >= max(1, int(len(bigrams) * 0.3)):
            d.last_items = items
            return True
        print(f"  [guard] {tag} 详情页与『{(parent_title or '')[:28]}』不符，重新定位", flush=True)
        for _ in range(3):
            _back(d)
            d.see(f"{tag}_guard_back", retries=1)
    return False


def _existing_keys(data: dict[str, Any]) -> dict[tuple[int, int], dict[str, Any]]:
    out: dict[tuple[int, int], dict[str, Any]] = {}
    for s in data.get("skus", []):
        key = (int(s.get("parent_rank") or 0), int(s.get("variant_rank_in_series") or 0))
        if key[1] > 0:
            out[key] = s
    return out


def _make_record(parent_rank: int, parent: dict[str, Any], vi: int,
                 card: dict[str, Any], det: dict[str, Any], category: str,
                 series_shot: str | None, picked_shot: str | None) -> dict[str, Any]:
    ev = dict(det.get("evidence") or {})
    if series_shot:
        ev["series_popup_shot"] = series_shot
    if picked_shot:
        ev["series_card_picked_shot"] = picked_shot
    ev["series_card"] = {
        "name": card.get("name"), "sales_label": card.get("sales_label"),
        "price": card.get("price"), "col": card.get("col"), "row": card.get("row"),
        "name_y": card.get("name_y"), "scan_drag": card.get("scan_drag"),
    }
    base = {
        "rank": 0,
        "parent_rank": parent_rank,
        "parent_title": parent.get("title"),
        "parent_sales_label_raw": parent.get("sales_label_raw"),
        "parent_sales_count": parent.get("sales_count"),
        "variant_series_entry": "系列弹窗销量排序",
        "variant_rank_in_series": vi + 1,
        "variant_code": det.get("variant_code") or (_variant_code(card.get("name") or "") if category != "apparel" else None),
        "variant_title": det.get("variant_title") or card.get("name") or f"细分#{vi+1}",
        "variant_sales_label_raw": det.get("variant_sales_label_raw") or card.get("sales_label") or "",
        "variant_sales_count": det.get("variant_sales_count") if det.get("variant_sales_count") is not None else card.get("sales_count"),
        "current_price": det.get("current_price"),
        "avg_transaction_price": det.get("avg_transaction_price"),
        "lowest_ask_price": det.get("lowest_ask_price"),
        "last_deal_price": det.get("last_deal_price"),
        "release_price": det.get("release_price"),
        "want_count": det.get("want_count"),
        "sell_100_time": det.get("sell_100_time") or {"value": None, "unit": None, "method": "unavailable"},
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
    }
    if category == "apparel":
        base.update({
            "category": "apparel",
            "gender": det.get("gender"),
            "color": det.get("color"),
            "size": det.get("size"),
            "available_sizes": det.get("available_sizes", []),
            "variant_sales_note": ("目标 App 服装系列弹窗细分卡片仅展示颜色/花样与价格，不显示『x人付款』数值；"
                                   "按『销量』排序后的卡片序号即为该系列细分销量排名（不估算销量数字）。"),
            "size_selection_note": det.get("size_selection_note"),
        })
    else:
        base["size"] = card.get("size")
    if base["current_price"] is None and card.get("price") is not None:
        base["current_price"] = {
            "value": card["price"], "currency": "CNY",
            "source": f"目标 App 系列弹窗按销量排序卡片（{card.get('price_text','')}）",
            "captured_at": now_iso(),
        }
    return base


def augment_brand(brand: str, category: str, max_variants: int = 10, top: int = 10,
                  only_parents: set[int] | None = None,
                  checkpoint_path: Path | None = None) -> dict[str, Any]:
    """Append sub-SKU ranks 2..max_variants to existing dataset, with checkpointing."""
    raw_path = DATA / f"{brand.lower()}_variant_raw.json"
    data_path = DATA / f"{brand.lower()}_variant_data.json"
    ckpt = checkpoint_path or (RUNS / f"{brand.lower()}_top{max_variants}_checkpoint.json")
    if ckpt.exists():
        raw = json.loads(ckpt.read_text(encoding="utf-8"))
        print(f"[sub_top10] 从断点恢复：已有 {len(raw.get('skus', []))} 条", flush=True)
    elif raw_path.exists():
        raw = json.loads(raw_path.read_text(encoding="utf-8"))
    elif data_path.exists():
        raw = json.loads(data_path.read_text(encoding="utf-8"))
    else:
        raise SystemExit(f"未找到 {brand} 的已有采集数据，请先执行完整采集")
    existing = _existing_keys(raw)
    title_to_rank = {s.get("parent_title"): int(s.get("parent_rank") or 0)
                     for s in raw.get("skus", []) if s.get("parent_title") and s.get("parent_rank")}
    rank_to_title = {int(s["parent_rank"]): s.get("parent_title")
                     for s in raw.get("skus", []) if s.get("parent_rank") and s.get("parent_title")}
    next_rank = max([int(s.get("parent_rank") or 0) for s in raw.get("skus", [])] or [0]) + 1
    run_dir = RUNS / f"{brand.lower()}_top{max_variants}_{now_iso()[:10].replace('-', '')}"
    run_dir.mkdir(parents=True, exist_ok=True)
    d = AppDriver(run_dir=run_dir)
    d.activate()
    parents = _parent_cards(d, brand, category, top)
    print(f"[sub_top10] {brand} ({category}) 识别到 {len(parents)} 个商品，目标细分前 {max_variants}", flush=True)
    tokens = brand_tokens(brand) if category == "apparel" else ()
    added = 0
    for pi, parent in enumerate(parents):
        title = parent.get("title") or ""
        parent_rank = title_to_rank.get(title)
        if parent_rank is None:
            parent_rank = next_rank
            next_rank += 1
            title_to_rank[title] = parent_rank
            rank_to_title[parent_rank] = title
        parent_rec = dict(parent)
        parent_rec["title"] = rank_to_title.get(parent_rank, title)
        if only_parents and parent_rank not in only_parents:
            continue
        ptag = f"grid{pi+1}_p{parent_rank}"
        print(f"[sub_top10] 商品 P{parent_rank}（当前榜位 {pi+1}）: {title[:42]}", flush=True)
        try:
            if category == "apparel":
                if not _open_verified_card(d, brand, pi, parent.get("title") or "", tokens, ptag):
                    print(f"  商品 P{parent_rank} 定位校验失败，跳过", flush=True)
                    continue
            else:
                if not _open_cosmetics_verified_card(d, brand, pi, parent_rec.get("title") or "", ptag):
                    print(f"  商品 P{parent_rank} 定位校验失败，跳过", flush=True)
                    continue
            if not _open_sorted_popup(d, category, ptag):
                print(f"  商品 P{parent_rank} 系列弹窗未打开，跳过", flush=True)
                continue
            cards = scan_series_top(d, category, max_cards=max_variants, tag=ptag)
            (run_dir / f"{ptag}_top10_cards.json").write_text(
                json.dumps(cards, ensure_ascii=False, indent=2), encoding="utf-8")
            print(f"  扫描到 {len(cards)} 个细分卡片: " +
                  ", ".join(f"#{j+1} {c.get('name','')[:14]}({c.get('sales_label','')})" for j, c in enumerate(cards)),
                  flush=True)
            for vi, card in enumerate(cards):
                if (parent_rank, vi + 1) in existing:
                    continue
                vtag = f"{ptag}v{vi+1}"
                try:
                    if not _open_sorted_popup(d, category, vtag):
                        # Recover from a lingering sheet/modal by re-opening the parent card.
                        _close_sheet(d)
                        from .core import run_core
                        run_core("key", "escape")
                        if category == "apparel":
                            _open_verified_card(d, brand, pi, parent_rec.get("title") or "",
                                                tokens, f"{vtag}_recover")
                        else:
                            _open_cosmetics_verified_card(d, brand, pi, parent_rec.get("title") or "", f"{vtag}_recover")
                        if not _open_sorted_popup(d, category, f"{vtag}_retry"):
                            raise RuntimeError("系列弹窗未打开")
                    picked_shot = _pick_scanned_card(d, category, card, vtag)
                    if any("含礼盒" in i.text for i in d.last_items):
                        from .variant_collector import _close_series_popup
                        _close_series_popup(d)
                        d.see(f"{vtag}_after_close")
                    if category == "apparel":
                        det = collect_one_apparel_variant(d, run_dir, vtag, card.get("name") or "",
                                                          card.get("price"), card.get("price_text", ""),
                                                          parent.get("title") or "")
                    else:
                        det = collect_one_variant(d, run_dir, vtag,
                                                  _variant_code(card.get("name") or ""),
                                                  card.get("name") or "", card.get("price"),
                                                  card.get("price_text", ""),
                                                  card.get("sales_label", ""), card.get("sales_count"),
                                                  size=card.get("size"))
                except Exception as e:
                    print(f"  细分 #{vi+1} {card.get('name')} 采集失败: {e}", flush=True)
                    det = {"error": str(e), "sell_100_time": {"value": None, "unit": None, "method": "unavailable"},
                           "price_history": [], "evidence": {}}
                rec = _make_record(parent_rank, parent_rec, vi, card, det, category,
                                   card.get("scan_shot") or picked_shot, picked_shot)
                raw["skus"].append(rec)
                existing[(parent_rank, vi + 1)] = rec
                added += 1
                t100 = rec["sell_100_time"] or {}
                print(f"  -> P{parent_rank}#{vi+1} {rec['variant_title']} | ¥{(rec['current_price'] or {}).get('value')} | "
                      f"100件 {t100.get('value')}{t100.get('unit') or ''} ({t100.get('method')}) | "
                      f"走势 {len(rec['price_history'])} 点", flush=True)
                ckpt.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
            # Return to sorted brand result grid
            for attempt in range(4):
                chk = d.see(f"{ptag}_top10_back{attempt}", retries=2)
                if category == "apparel":
                    from .apparel_collector import _find_grid_index
                    if (_find_grid_index(d, parent.get("title") or "") is not None
                            and "最近购买" not in _texts(chk) and "立即购买" not in _texts(chk)):
                        break
                else:
                    if "销量" in _texts(chk) and ("人付款" in _texts(chk) or "综合" in _texts(chk)):
                        break
                _back(d)
            else:
                search_brand(d, brand)
        except Exception as e:
            print(f"[sub_top10] 商品 P{parent_rank} 异常: {e}", flush=True)
    # Renumber deterministically: by parent_rank then variant_rank_in_series
    raw["skus"].sort(key=lambda s: (int(s.get("parent_rank") or 99),
                                    int(s.get("variant_rank_in_series") or 99),
                                    float((s.get("variant_sales_count") or 0)) * -1))
    for i, s in enumerate(raw["skus"]):
        s["rank"] = i + 1
    raw["meta"]["ranking"] = (
        f"目标 App 品牌搜索「销量」排序前 {top} 个商品，每个商品在系列弹窗内按「销量」排序取前 {max_variants} 个细分 SKU"
        + ("（服装精确到颜色×尺码）" if category == "apparel" else "（美妆精确到色号/规格）")
    )
    raw["meta"]["sub_top10_collected_at"] = now_iso()
    raw_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    ckpt.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    merged = merge_overseas(json.loads(json.dumps(raw)), brand)
    data_path.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    write_csv(merged, DATA / f"{brand.lower()}_variant_data.csv")
    build_html(merged, ROOT / f"{brand.lower()}_variant_data_report.html")
    print(f"[sub_top10] 完成：新增 {added} 条，总计 {len(raw['skus'])} 条", flush=True)
    return {"added": added, "total": len(raw["skus"])}
