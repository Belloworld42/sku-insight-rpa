"""Verify Dior #7 sell-100 timing under both all-shades and #009-shade scopes."""
from __future__ import annotations

import json
import time

from .collector import open_card, parse_cards, search_brand
from .core import AppDriver, RUNS, run_core
from .variant_collector import _click_variant_card, _collect_filtered_timeline, _open_series_popup, _pick_variant_in_filter


def main() -> None:
    run_dir = RUNS / "dior7_timing_verify"
    d = AppDriver(run_dir=run_dir)
    items = search_brand(d, "Dior")
    for a in range(6):
        cards = parse_cards(items)[:10]
        if len(cards) >= 10:
            break
        time.sleep(1.2)
        items = d.see(f"nav5r{a}", retries=2)
    print("TOP10:", [(i + 1, c.get("title", "")[:38], c.get("sales_label_raw")) for i, c in enumerate(cards)], flush=True)
    open_card(d, 6)
    popup = _open_series_popup(d, "p7")
    print("POPUP:", popup.get("entry_text"), "cards=", [(c.get("name"), c.get("price")) for c in popup.get("cards", [])[:3]], flush=True)
    vc = next((c for c in popup["cards"] if c.get("name") or c.get("price") is not None), None)
    _click_variant_card(d, vc, "p7v1")

    # --- Scope A: all shades (unfiltered) ---
    hit = d.find("最近购买")
    if not hit:
        raise RuntimeError("未找到最近购买入口")
    d.click(hit.center[0], hit.center[1], pause=0.85)
    d.see("p7all_open", retries=2)
    res_all = _collect_filtered_timeline(d, "p7all", None, "全部色号")
    print("ALL SHADES:", json.dumps({
        "explicit_100_note": res_all["explicit_100_note"],
        "tail_record": res_all["tail_record"],
        "sell_100_time": res_all["sell_100_time"],
        "samples": [(s.get("time_raw"), s.get("variant")) for s in res_all.get("samples", [])],
    }, ensure_ascii=False), flush=True)

    # --- Scope B: #009 rose shade ---
    from .collector import _close_sheet
    _close_sheet(d)
    time.sleep(0.4)
    hit = d.find("最近购买")
    d.click(hit.center[0], hit.center[1], pause=0.85)
    d.see("p7shade_open", retries=2)
    picked = _pick_variant_in_filter(d, "009", "#009玫瑰豆沙", "p7shade")
    res_shade = _collect_filtered_timeline(d, "p7shade", "009", "#009玫瑰豆沙")
    print("SHADE #009 picked=", picked, json.dumps({
        "explicit_100_note": res_shade["explicit_100_note"],
        "tail_record": res_shade["tail_record"],
        "sell_100_time": res_shade["sell_100_time"],
        "samples": [(s.get("time_raw"), s.get("variant")) for s in res_shade.get("samples", [])],
    }, ensure_ascii=False), flush=True)

    (run_dir / "verify.json").write_text(json.dumps({
        "top10": [{"rank": i + 1, "title": c.get("title"), "sales_label_raw": c.get("sales_label_raw")}
                  for i, c in enumerate(cards)],
        "all_shades": res_all,
        "shade_009": {**res_shade, "picked": picked},
    }, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
