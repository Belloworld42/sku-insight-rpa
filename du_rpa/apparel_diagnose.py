"""Live diagnosis of #3 apparel size chips and 更多 > spec panel sales labels."""
from __future__ import annotations

import json
import time

from .apparel_collector import CHIP_SIZE_RE, _detail_matches, brand_tokens
from .collector import _click_px, open_card, parse_cards, search_brand
from .core import AppDriver, RUNS
from .sales_velocity import read_rows
from .variant_collector import _digitize_chart


def main() -> None:
    run_dir = RUNS / f"apparel_diag3_{time.strftime('%Y%m%d_%H%M')}"
    run_dir.mkdir(parents=True, exist_ok=True)
    d = AppDriver(run_dir=run_dir)
    brand = "巴塔哥尼亚"
    tokens = brand_tokens(brand)
    cards = parse_cards(search_brand(d, brand))
    (run_dir / "parent_cards.json").write_text(json.dumps(cards, ensure_ascii=False, indent=2), encoding="utf-8")
    p3 = cards[2]["title"]
    open_card(d, 2)
    detail = d.see("p3_detail", retries=2)
    print("P3 detail match:", _detail_matches(d, brand, p3, tokens), p3[:50], flush=True)
    hit = d.find("最近购买") or d.find("分钟前购买")
    if not hit:
        print("NO 最近购买", flush=True)
        return
    d.click(hit.center[0], hit.center[1], pause=0.9)
    sheet = d.see("sheet_open", retries=3)
    chips = []
    for it in sheet:
        if it.conf >= 0.2 and 440 <= it.y <= 520:
            t = it.text.strip()
            if CHIP_SIZE_RE.match(t) or "更多" in t or t == "全部":
                chips.append({"x": it.x, "y": it.y, "text": t})
    chips.sort(key=lambda c: c["x"])
    (run_dir / "p3_chips.json").write_text(json.dumps(chips, ensure_ascii=False, indent=2), encoding="utf-8")
    print("P3 chips:", [c["text"] for c in chips], flush=True)
    print("P3 sheet sales-like:", [i.text for i in sheet if any(k in i.text for k in ("人付款", "已售", "销量", "仅展示"))], flush=True)

    black = [c for c in chips if c["text"].startswith("黑色/Black-")]
    out = {"parent_title": p3, "chips": chips, "tests": []}
    for idx, c in enumerate(black[:7]):
        d.click(c["x"] + 60, c["y"], pause=0.75)
        shot = d.see(f"chip{idx}", retries=2)
        rows = read_rows(d)
        chart = _digitize_chart(d, f"chart{idx}")
        rec = {
            "chip": c["text"], "rows": len(rows),
            "first_row": rows[0] if rows else None,
            "chart_points": len(chart["points"]),
            "minmax": (min(p["price"] for p in chart["points"]),
                       max(p["price"] for p in chart["points"])) if chart["points"] else None,
            "avg": chart["avg_transaction_price"], "want": chart["want_count"],
            "header": [i.text for i in shot if any(k in i.text for k in ("成交均价", "想要人数", "仅展示"))],
        }
        out["tests"].append(rec)
        print("TEST", rec, flush=True)
    (run_dir / "p3_size_tests.json").write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding="utf-8")

    more = next((c for c in chips if "更多" in c["text"]), None)
    if more:
        d.click(more["x"] + 20, more["y"], pause=0.85)
        panel = d.see("specpanel", retries=2)
        print("SPECPANEL:", [i.text for i in panel if i.y > 400][:50], flush=True)


if __name__ == "__main__":
    main()
