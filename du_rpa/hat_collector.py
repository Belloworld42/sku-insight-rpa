"""Collect the Patagonia beanie variant (颜色-OS, one-size) via its 款式 popup."""
import json
import re
import time
from datetime import date
from pathlib import Path
from typing import Any

from .collector import _close_sheet, open_card, parse_cards, search_brand
from .core import AppDriver, OcrItem, RUNS, run_core
from .variant_collector import TODAY, _collect_filtered_timeline, _texts, digitize
from .apparel_collector import PRICE_RE


SALES_RE = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*(万)?\+?\s*人付款")


def parse_hat_cards(items: list[OcrItem]) -> list[dict[str, Any]]:
    """Parse the narrow '请选择不同款式' popup (4 cols × 2 rows, y≈680/930)."""
    cells: dict[tuple[int, int], dict[str, Any]] = {}
    skip = ("请选择不同款式", "综合", "价格", "销量", "新品", "款式", "对比", "去发布")
    for it in items:
        if it.conf < 0.25 or not (600 <= it.x <= 1480 and 620 <= it.y <= 1050):
            continue
        t = it.text.strip()
        if not t or any(w in t for w in skip):
            continue
        col = min(3, max(0, int((it.x - 615) / 208)))
        row = 0 if it.y < 820 else 1
        c = cells.setdefault((row, col), {"row": row, "col": col, "name": "",
                                          "name_y": 9999.0, "price": None, "price_text": "",
                                          "sales_label": "", "sales_count": None})
        sm = SALES_RE.search(t)
        if sm:
            c["sales_label"] = sm.group(0)
            c["sales_count"] = int(float(sm.group(1)) * (10000 if sm.group(2) else 1))
            continue
        pm = PRICE_RE.search(t)
        if pm and (t.startswith("¥") or t.startswith("￥") or t.startswith("~")):
            val = float(pm.group(1).replace(",", ""))
            if val >= 10:
                c["price"] = val
                c["price_text"] = t
                continue
        if "人想要" in t or "¥" in t:
            continue
        if it.y < c["name_y"] and len(t) <= 20:
            c["name"] = t
            c["name_y"] = it.y
    return [cells[k] for k in sorted(cells) if cells[k]["name"] or cells[k]["price"] is not None]


def _chart_from_shot(d: AppDriver, tag: str) -> dict[str, Any]:
    """Select 90天 tab and digitize the real price chart."""
    _click = next((i for i in d.last_items
                   if i.conf >= 0.2 and ("90天" in i.text or "l90天" in i.text)
                   and 540 <= i.y <= 620 and i.x > 1700), None)
    if _click:
        d.click(_click.x + _click.w * 0.45, _click.center[1], pause=0.6)
    else:
        from .collector import _click_px
        _click_px(d, 1893, 574)
    items = d.see(f"{tag}_chart", retries=2)
    d.ocr_zoomed((0, 600, 220, 900), scale=4)
    d.ocr_zoomed((1700, 540, 2040, 640), scale=3)
    items = d.last_items
    shot = d.last_shot
    dig = digitize(Path(shot), items, TODAY.year, step_days=None, max_points=35, max_date=TODAY)
    blob = _texts(items)
    avg = None
    want = None
    records = None
    am = re.search(r"成交均价\s*[¥￥]\s?([0-9.]+)", blob)
    if am:
        avg = float(am.group(1))
    wm = re.search(r"想要人数\s*([0-9.]+)", blob)
    if wm:
        want = float(wm.group(1))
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
        "avg_transaction_price": avg,
        "want_count": want,
        "purchase_records_label_raw": records,
    }


def collect_hat(run_dir: Path | None = None) -> dict[str, Any]:
    run_dir = run_dir or (RUNS / "pat_hat_collect")
    run_dir.mkdir(parents=True, exist_ok=True)
    d = AppDriver(run_dir=run_dir)
    cards: list[dict[str, Any]] = []
    for attempt in range(3):
        items = search_brand(d, "巴塔哥尼亚")
        cards = parse_cards(items)
        if any("巴塔哥尼亚" in (c.get("title") or "") for c in cards):
            break
        print(f"search retry {attempt + 1}: 未进入品牌榜", flush=True)
        time.sleep(0.8)
    for a in range(6):
        if any("绒线帽" in (c.get("title") or "") for c in cards):
            break
        time.sleep(1.0)
        cards = parse_cards(d.see(f"nav5r{a}", retries=2))
    idx = next((i for i, c in enumerate(cards) if "绒线帽" in (c.get("title") or "")), None)
    if idx is None:
        raise RuntimeError("销量榜未找到绒线帽")
    parent_title = cards[idx]["title"]
    parent_sales = cards[idx].get("sales_label_raw")
    parent_price = cards[idx].get("price")
    open_card(d, idx)
    detail = d.see("detail", retries=2)
    # 款式入口 OCR often misreads as 税式/散式; fixed verified position on beanie detail.
    d.click(968, 1363, pause=1.1)
    popup = d.see("popup", retries=3)
    if not any("请选择不同款式" in i.text for i in popup):
        raise RuntimeError("款式弹窗未弹出")
    tab = next((i for i in popup if i.text.strip() == "销量" and 420 <= i.y <= 740 and i.x > 1000), None)
    if tab:
        d.click(tab.center[0], tab.center[1], pause=0.9)
    sales = d.see("popup_sales", retries=3)
    vcards = parse_hat_cards(sales)
    (run_dir / "popup_cards.json").write_text(json.dumps(vcards, ensure_ascii=False, indent=2), encoding="utf-8")
    print("POPUP CARDS:", [(c["name"], c["price"], c["row"], c["col"]) for c in vcards], flush=True)
    if not vcards:
        raise RuntimeError("款式弹窗卡片解析为空")
    vc = vcards[0]
    # Click inside the first color card's thumbnail
    cx = 615 + vc["col"] * 208 + 100
    cy = 650 if vc["row"] == 0 else 900
    d.click(cx, cy, pause=1.0)
    d.see("picked", retries=2)
    hit = next((i for i in d.last_items if "最近购买" in i.text or "分钟前购买" in i.text), None)
    if not hit:
        raise RuntimeError("未找到最近购买入口")
    d.click(hit.center[0], hit.center[1], pause=1.0)
    sheet = d.see("sheet_open", retries=3)
    color = vc["name"]
    chip = next((i for i in sheet if 440 <= i.y <= 520 and i.conf >= 0.2
                 and color in i.text and "OS" in i.text.upper()), None)
    if not chip:
        chip = next((i for i in sheet if 440 <= i.y <= 520 and i.conf >= 0.2 and color in i.text), None)
    if chip:
        d.click(chip.center[0], chip.center[1], pause=0.85)
    d.see("sheet_filtered", retries=2)
    chart = _chart_from_shot(d, "hat_v1")
    timeline = _collect_filtered_timeline(d, "hat_v1", None, chip.text.strip() if chip else color)
    out = {
        "category": "apparel",
        "hat": True,
        "parent_title": parent_title,
        "grid_rank": idx + 1,
        "parent_sales_label_raw": parent_sales,
        "parent_price": parent_price,
        "variant_title": f"{chip.text.strip() if chip else color}-OS" if chip and "-OS" not in chip.text else (chip.text.strip() if chip else f"{color}-OS"),
        "color": color,
        "size": "OS",
        "variant_sales_label_raw": vc.get("sales_label", ""),
        "variant_sales_count": vc.get("sales_count"),
        "variant_rank_in_series": 1,
        "variant_sales_note": "目标 App「请选择不同款式」弹窗按『销量』排序后，细分颜色卡片直接展示『x人付款』数值；取排序第 1 张卡片。",
        "current_price": vc.get("price"),
        "avg_transaction_price": chart["avg_transaction_price"],
        "want_count": chart["want_count"],
        "purchase_records_label_raw": chart["purchase_records_label_raw"],
        "price_history": chart["points"],
        "chart_calibration": chart["calibration"],
        "sell_100_time": timeline["sell_100_time"],
        "timeline_explicit_100_note": timeline["explicit_100_note"],
        "timeline_tail": timeline["tail_record"],
        "timeline_samples": timeline["samples"],
        "evidence": {
            "series_popup_shot": str(run_dir / "popup_sales_*.png"),
            "chart_shot": chart["chart_shot"],
            "timeline_tail_shot": timeline["tail_shot"],
            "sheet_open_shot": str(run_dir / "sheet_open_*.png"),
        },
        "captured_at": time.strftime("%Y-%m-%dT%H:%M:%S+08:00"),
    }
    (run_dir / "hat_result.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")
    _close_sheet(d)
    return out


if __name__ == "__main__":
    import glob
    res = collect_hat()
    res["evidence"]["series_popup_shot"] = sorted(glob.glob(str(RUNS / "pat_hat_collect/popup_sales_*.png")))[-1]
    res["evidence"]["sheet_open_shot"] = sorted(glob.glob(str(RUNS / "pat_hat_collect/sheet_open_*.png")))[-1]
    (RUNS / "pat_hat_collect/hat_result.json").write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print("RESULT:", json.dumps({
        "variant": res["variant_title"], "price": res["current_price"],
        "sell_100": res["sell_100_time"], "hist_points": len(res["price_history"]),
        "avg": res["avg_transaction_price"], "want": res["want_count"],
        "records": res["purchase_records_label_raw"],
    }, ensure_ascii=False, indent=2), flush=True)
