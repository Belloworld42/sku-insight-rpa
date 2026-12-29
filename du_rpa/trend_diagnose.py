"""Targeted live diagnosis of missing price-trend charts.

Drives the real target app for specified parent ranks, captures each chart tab /
spec-filter state, and digitizes real teal trend-line pixels. Never invents data.
"""
from __future__ import annotations

import json
import re
import time
from datetime import date
from pathlib import Path
from typing import Any

from .chart_digitizer import digitize
from .collector import _back, _close_sheet, open_card, parse_cards, search_brand
from .core import AppDriver, OcrItem, RUNS, now_iso
from .variant_collector import (
    _click_px, _click_variant_card, _digitize_chart, _open_series_popup,
    _pick_variant_in_filter, parse_series_cards,
)

TODAY = date.today()


def _chart_from_shot(d: AppDriver, tag: str) -> dict[str, Any]:
    """Re-OCR current screenshot (incl. zoomed y-axis) and digitize the trend line."""
    shot = d.last_shot
    items = list(d.last_items)
    d.ocr_zoomed((0, 600, 220, 900), scale=4)
    d.ocr_zoomed((1700, 540, 2040, 640), scale=3)
    items = d.last_items
    dig = digitize(Path(shot), items, TODAY.year, step_days=None, max_points=35, max_date=TODAY)
    blob = " ".join(i.text for i in items)
    am = re.search(r"成交均价\s*[¥￥]\s?([0-9.]+)", blob)
    wm = re.search(r"想要人数\s*([0-9.]+)", blob)
    return {
        "shot": str(shot),
        "status": dig.get("status"),
        "points": dig.get("points", []),
        "y_axis": dig.get("y_axis"),
        "x_axis": dig.get("x_axis"),
        "dropped_y_ticks": dig.get("dropped_y_ticks"),
        "avg_transaction_price": float(am.group(1)) if am else None,
        "want_count": float(wm.group(1)) if wm else None,
        "ocr_y_ticks": [i.text for i in items if i.text.startswith("¥") and i.x < 130 and 550 < i.y < 900],
        "ocr_x_ticks": [i.text for i in items if re.match(r"^\d{1,2}\.\d{1,2}$", i.text.strip()) and 780 < i.y < 900],
        "header_texts": [i.text for i in items if 540 < i.y < 640][:18],
    }


def _click_chip(d: AppDriver, pattern: str, tag: str) -> bool:
    """Click a directly-visible spec chip inside the 最近购买 sheet (e.g. 30ml)."""
    cands: list[OcrItem] = []
    for it in d.last_items:
        if it.conf >= 0.2 and 430 <= it.y <= 545 and re.search(pattern, it.text):
            cands.append(it)
    if not cands:
        d.ocr_zoomed((0, 420, 900, 560), scale=3)
        for it in d.last_items:
            if 430 <= it.y <= 545 and re.search(pattern, it.text):
                cands.append(it)
    if not cands:
        print(f"  [{tag}] 未找到容量 chip: {pattern}")
        return False
    hit = min(cands, key=lambda x: x.w)
    print(f"  [{tag}] 点击容量 chip: {hit.text} @ ({hit.center[0]:.0f},{hit.center[1]:.0f})")
    d.click(hit.center[0], hit.center[1], pause=0.85)
    d.see(f"{tag}_cap", retries=2)
    return True


def _click_tab(d: AppDriver, label: str, tag: str) -> bool:
    """Click one of 最新 / 30天 / 90天 / 全部 in the chart header."""
    cands = [it for it in d.last_items if it.conf >= 0.2 and label in it.text and 540 <= it.y <= 620 and it.x > 1700]
    if not cands:
        d.ocr_zoomed((1700, 540, 2040, 640), scale=3)
        cands = [it for it in d.last_items if label in it.text and 540 <= it.y <= 620 and it.x > 1700]
    if not cands:
        return False
    hit = cands[0]
    # aim at the quarter of merged boxes like "90天|全部"
    x = hit.x + (hit.w * 0.25 if len(hit.text) > 5 else hit.w / 2)
    d.click(x, hit.center[1], pause=0.8)
    d.see(f"{tag}_tab_{label}", retries=2)
    return True


def diagnose(brand: str = "Dior", targets: dict[int, str] | None = None) -> dict[str, Any]:
    targets = targets or {5: "30ml", 7: None, 9: "60ml"}
    run_dir = RUNS / f"trend_diagnose_{date.today().isoformat()}_{int(time.time()) % 10000}"
    run_dir.mkdir(parents=True, exist_ok=True)
    d = AppDriver(run_dir=run_dir)
    results: dict[str, Any] = {"brand": brand, "at": now_iso(), "run_dir": str(run_dir), "items": {}}

    items = search_brand(d, brand)
    cards = parse_cards(items)[:12]
    for attempt in range(6):
        if len(cards) >= max(targets):
            break
        time.sleep(1.2)
        cards = parse_cards(d.see(f"nav5_retry{attempt}", retries=2))[:12]
    (run_dir / "parent_cards.json").write_text(json.dumps(cards, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"识别到 {len(cards)} 个品牌卡片")

    for parent_rank, cap_pattern in targets.items():
        if parent_rank > len(cards):
            print(f"跳过 {parent_rank}: 卡片不足")
            continue
        tag = f"p{parent_rank}"
        print(f"\n=== 商品 {parent_rank}: {cards[parent_rank - 1]['title'][:45]} ===")
        entry: dict[str, Any] = {"parent_title": cards[parent_rank - 1]["title"], "states": {}}
        try:
            open_card(d, parent_rank - 1)
            popup = _open_series_popup(d, tag)
            vcards = popup.get("cards", [])
            ordered = [c for c in vcards if c.get("name") or c.get("price") is not None]
            vc = ordered[0] if ordered else {}
            entry["variant_card"] = vc
            _click_variant_card(d, vc, f"{tag}v1")
            print(f"  细分: {vc.get('name')} | ¥{vc.get('price')}")

            hit = d.find("最近购买")
            if not hit:
                entry["error"] = "详情页未找到最近购买入口"
                results["items"][str(parent_rank)] = entry
                continue
            d.click(hit.center[0], hit.center[1], pause=0.85)
            d.see(f"{tag}_sheet_open", retries=2)
            entry["states"]["sheet_open"] = _chart_from_shot(d, f"{tag}_open")
            s = entry["states"]["sheet_open"]
            print(f"  sheet_open: status={s['status']} points={len(s['points'])} avg={s['avg_transaction_price']} y={s['ocr_y_ticks'][:6]}")

            if cap_pattern:
                ok = _click_chip(d, cap_pattern, f"{tag}_open")
                entry["states"]["capacity_filtered"] = {"chip": cap_pattern, "clicked": ok}
                if ok:
                    c = _chart_from_shot(d, f"{tag}_cap")
                    entry["states"]["capacity_filtered"].update(c)
                    print(f"  容量 {cap_pattern}: status={c['status']} points={len(c['points'])} avg={c['avg_transaction_price']} y={c['ocr_y_ticks'][:6]}")
            else:
                for tab in ("最新", "30天", "全部"):
                    if _click_tab(d, tab, tag):
                        c = _chart_from_shot(d, f"{tag}_{tab}")
                        entry["states"][f"tab_{tab}"] = c
                        print(f"  窗口 {tab}: status={c['status']} points={len(c['points'])} y={c['ocr_y_ticks'][:6]}")
            _close_sheet(d)
        except Exception as e:
            entry["error"] = str(e)
            print(f"  异常: {e}")
        results["items"][str(parent_rank)] = entry
        for _ in range(3):
            _back(d)
            chk = d.see(f"{tag}_back", retries=2)
            if "销量" in " ".join(i.text for i in chk) and ("人付款" in " ".join(i.text for i in chk) or "综合" in " ".join(i.text for i in chk)):
                break

    out = run_dir / "diagnosis.json"
    out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n写入 {out}")
    return results


if __name__ == "__main__":
    diagnose()
