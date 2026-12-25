"""Clean-state verification of Dior #7 purchase-record tail under all-shades & #009."""
from __future__ import annotations

import json
import time

from .collector import _click_px, open_card, parse_cards, search_brand
from .core import AppDriver, RUNS, run_core
from .variant_collector import _click_variant_card, _open_series_popup


def read_tail(d: AppDriver, tag: str, max_scrolls: int = 30) -> dict:
    """Scroll the 最近购买 sheet to bottom, collect distinct times and bottom note."""
    seen: list[str] = []
    note = False
    last_shot = None
    for k in range(max_scrolls):
        items = d.see(f"{tag}_s{k:02d}", retries=2)
        blob = " | ".join(i.text for i in items)
        note = "仅展示最近100条" in blob or "仅展示最近 l00条" in blob
        times = [i.text.strip() for i in items
                 if i.x > 1800 and 850 < i.y < 1550
                 and any(u in i.text for u in ("天前", "小时前", "分钟前", "秒前"))]
        for t in times:
            if not seen or seen[-1] != t:
                seen.append(t)
        last_shot = str(d.last_shot)
        if note:
            break
        d.drag(1000, 1450, 1000, 650, steps=25)
    return {"note_100": note, "times_tail": seen[-12:], "times_count": len(seen), "shot": last_shot}


def main() -> None:
    run_dir = RUNS / "dior7_deep_verify"
    d = AppDriver(run_dir=run_dir)
    items = search_brand(d, "Dior")
    for a in range(6):
        cards = parse_cards(items)[:10]
        if len(cards) >= 10:
            break
        time.sleep(1.2)
        items = d.see(f"nav5r{a}", retries=2)
    open_card(d, 6)
    popup = _open_series_popup(d, "p7")
    vc = next((c for c in popup["cards"] if c.get("name") or c.get("price") is not None), None)
    _click_variant_card(d, vc, "p7v1")

    # Scope A: all shades (default 全部 selected)
    hit = d.find("最近购买")
    if not hit:
        hit = d.find("购买记录")
    d.click(hit.center[0], hit.center[1], pause=0.9)
    d.see("p7all_open", retries=2)
    res_all = read_tail(d, "p7all")
    print("ALL SHADES:", json.dumps(res_all, ensure_ascii=False), flush=True)

    # Go back to clean product page by relaunching app, then select #009 chip directly
    from .collector import restart_app
    restart_app()
    items = search_brand(d, "Dior")
    for a in range(6):
        cards = parse_cards(items)[:10]
        if len(cards) >= 10:
            break
        time.sleep(1.2)
        items = d.see(f"nav5r{a}", retries=2)
    open_card(d, 6)
    popup = _open_series_popup(d, "p7")
    vc = next((c for c in popup["cards"] if c.get("name") or c.get("price") is not None), None)
    _click_variant_card(d, vc, "p7v1b")
    hit = d.find("最近购买") or d.find("购买记录")
    d.click(hit.center[0], hit.center[1], pause=0.9)
    sheet = d.see("p7shade_open", retries=2)
    print("CHIPS:", [(round(i.x), round(i.y), i.text.strip()) for i in sheet if i.y < 600 and i.conf >= 0.2][:25], flush=True)
    chip = next((i for i in sheet if "009" in i.text and i.y < 600 and i.conf >= 0.2), None)
    if chip:
        d.click(chip.center[0], chip.center[1], pause=0.9)
    res_shade = read_tail(d, "p7shade")
    print("SHADE #009 chip=", bool(chip), json.dumps(res_shade, ensure_ascii=False), flush=True)

    (run_dir / "verify.json").write_text(json.dumps({
        "all_shades": res_all, "shade_009": {**res_shade, "chip_clicked": bool(chip)}
    }, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
