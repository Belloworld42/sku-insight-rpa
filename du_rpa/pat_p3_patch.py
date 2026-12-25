"""Patch 巴塔哥尼亚 #3 (复古Logo长袖T恤) to exact color×size SKU with real evidence."""
from __future__ import annotations

import json
import re
import time
from collections import Counter
from pathlib import Path

from .apparel_collector import CHIP_SIZE_RE, _detail_matches, brand_tokens
from .collector import _click_px, open_card, parse_cards, search_brand
from .core import AppDriver, RUNS, now_iso
from .sales_velocity import read_rows
from .variant_collector import _collect_filtered_timeline, _digitize_chart, _texts


def _scroll_sheet(d: AppDriver, tag: str, max_scrolls: int = 24) -> tuple[Counter, int]:
    """Count color×size appearances in the first 100 real purchase records (overlap-deduped)."""
    all_rows: list[dict[str, Any]] = []
    for k in range(max_scrolls):
        items = d.see(f"{tag}_s{k}", retries=2)
        rows = read_rows(d)
        overlap = 0
        for n in range(min(10, len(all_rows), len(rows)), 0, -1):
            if [r["time_raw"] for r in all_rows[-n:]] == [r["time_raw"] for r in rows[:n]]:
                overlap = n
                break
        all_rows.extend(rows[overlap:])
        if any("仅展示最近100条" in i.text for i in items):
            break
        d.drag(1000, 1450, 1000, 650, steps=25)
        time.sleep(0.3)
    counts: Counter = Counter()
    for r in all_rows:
        v = (r.get("variant") or "").strip()
        if v:
            # Normalize OCR spacing: "黑色/Black XL" and "黑色/BlackXL" -> same size
            m = re.search(r"(XS|XXXL|XXL|XL|L|M|S)\s*$", v, re.I)
            if m:
                counts[f"黑色/Black-{m.group(1).upper()}"] += 1
    return counts, len(all_rows)


def main() -> None:
    run_dir = RUNS / f"巴塔哥尼亚_p3_size_patch_{time.strftime('%Y%m%d_%H%M')}"
    run_dir.mkdir(parents=True, exist_ok=True)
    d = AppDriver(run_dir=run_dir)
    brand = "巴塔哥尼亚"
    tokens = brand_tokens(brand)
    cards = parse_cards(search_brand(d, brand))
    p3 = cards[2]["title"]
    open_card(d, 2)
    detail = d.see("p3_detail", retries=2)
    assert _detail_matches(d, brand, p3, tokens), "详情页校验失败"
    detail_price = next((i.text for i in detail if i.text.startswith("¥")), "")
    hit = d.find("最近购买") or d.find("分钟前购买")
    d.click(hit.center[0], hit.center[1], pause=0.9)
    sheet = d.see("sheet_open", retries=3)
    print("detail_price", detail_price, flush=True)
    print("chips", [i.text for i in sheet if 440 <= i.y <= 520 and CHIP_SIZE_RE.match(i.text.strip())], flush=True)

    # Count hot-selling size among 黑色/Black in real purchase records
    counts, nrows = _scroll_sheet(d, "allrows", max_scrolls=22)
    (run_dir / "variant_counts.json").write_text(json.dumps({"counts": counts, "rows": nrows}, ensure_ascii=False, indent=2), encoding="utf-8")
    black_counts = {k: v for k, v in counts.items() if k.startswith("黑色/Black-")}
    print("BLACK SIZE COUNTS (first 100 records, deduped):", black_counts, "rows=", nrows, flush=True)
    best_size = max(black_counts, key=black_counts.get).split("-")[-1] if black_counts else "XL"
    print("HOTTEST SIZE:", best_size, flush=True)
    # Reopen sheet so chip row is guaranteed at the top
    from .collector import _close_sheet
    _close_sheet(d)
    time.sleep(0.4)
    d.see("detail_reopen", retries=2)
    hit = d.find("最近购买") or d.find("分钟前购买")
    d.click(hit.center[0], hit.center[1], pause=0.85)
    top = d.see("sheet_top", retries=2)
    chip = next((i for i in top if 440 <= i.y <= 520 and i.text.strip() == f"黑色/Black-{best_size}"), None)
    if not chip:
        raise RuntimeError(f"未找到芯片 黑色/Black-{best_size}；可见 chips={[i.text for i in top if 400 <= i.y <= 540]}")
    d.click(chip.center[0], chip.center[1], pause=0.8)
    filtered = d.see("chip_shot", retries=2)
    chart = _digitize_chart(d, "chart")
    print("chart:", len(chart["points"]), chart["avg_transaction_price"], chart["want_count"], flush=True)
    tl = _collect_filtered_timeline(d, "tl", None, f"黑色/Black-{best_size}")
    print("100 time:", tl["sell_100_time"], flush=True)
    (run_dir / "p3_result.json").write_text(json.dumps({
        "parent_title": p3, "counts": counts, "black_counts": black_counts,
        "size": best_size, "variant_title": f"黑色/Black-{best_size}",
        "chart": chart, "timeline": tl,
        "chip_shot": str(d.run_dir / "chip_shot_001.png"),
    }, ensure_ascii=False, indent=2, default=str), encoding="utf-8")
    print("RUN_DIR:", run_dir, flush=True)


if __name__ == "__main__":
    main()
