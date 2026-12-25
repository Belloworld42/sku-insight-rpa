"""Explore Patagonia beanie (#7 valid product) detail page & 款式 6 > popup."""
import json
import time
from pathlib import Path

from .collector import open_card, parse_cards, search_brand
from .core import AppDriver, OcrItem, RUNS, run_core


def main() -> None:
    run_dir = RUNS / "pat_hat_diagnose"
    run_dir.mkdir(parents=True, exist_ok=True)
    d = AppDriver(run_dir=run_dir)
    items = search_brand(d, "巴塔哥尼亚")
    cards = parse_cards(items)
    for a in range(6):
        if any("绒线帽" in (c.get("title") or "") for c in cards):
            break
        time.sleep(1.0)
        cards = parse_cards(d.see(f"nav5r{a}", retries=2))
    print("CARDS:", [(i + 1, c.get("title"), c.get("sales_label_raw")) for i, c in enumerate(cards[:12])], flush=True)
    idx = next((i for i, c in enumerate(cards) if "绒线帽" in (c.get("title") or "")), None)
    if idx is None:
        raise RuntimeError("销量榜未找到绒线帽")
    open_card(d, idx)
    detail = d.see("detail", retries=2)
    (run_dir / "detail.json").write_text(json.dumps(
        [{"text": i.text, "conf": i.conf, "x": i.x, "y": i.y, "w": i.w, "h": i.h} for i in detail],
        ensure_ascii=False, indent=2), encoding="utf-8")
    print("DETAIL bottom:", [(round(i.x), round(i.y), i.text) for i in detail if i.y > 1150], flush=True)
    entry = next((i for i in detail if i.conf >= 0.2 and "款式" in i.text and i.y > 1100), None)
    print("ENTRY:", entry, flush=True)
    if entry:
        d.click(entry.center[0], entry.center[1], pause=1.0)
    popup = d.see("popup", retries=3)
    (run_dir / "popup.json").write_text(json.dumps(
        [{"text": i.text, "conf": i.conf, "x": i.x, "y": i.y, "w": i.w, "h": i.h} for i in popup],
        ensure_ascii=False, indent=2), encoding="utf-8")
    print("POPUP:", [(round(i.x), round(i.y), i.text) for i in popup if i.y > 300], flush=True)
    # Try clicking 销量 tab if present
    tab = next((i for i in popup if i.text.strip() == "销量" and 500 <= i.y <= 760), None)
    print("SALES TAB:", tab, flush=True)
    if tab:
        d.click(tab.center[0], tab.center[1], pause=0.8)
        sales = d.see("popup_sales", retries=3)
        (run_dir / "popup_sales.json").write_text(json.dumps(
            [{"text": i.text, "conf": i.conf, "x": i.x, "y": i.y, "w": i.w, "h": i.h} for i in sales],
            ensure_ascii=False, indent=2), encoding="utf-8")
        print("POPUP SALES:", [(round(i.x), round(i.y), i.text) for i in sales if i.y > 300], flush=True)


if __name__ == "__main__":
    main()
