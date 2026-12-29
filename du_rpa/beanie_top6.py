"""Targeted top-6 sub-SKU collector for the Patagonia beanie's narrow 款式 popup."""
from __future__ import annotations

import json
import time
from pathlib import Path

from .collector import _close_sheet, open_card, parse_cards, search_brand
from .core import AppDriver, RUNS, now_iso
from .hat_collector import parse_hat_cards
from .variant_collector import _collect_filtered_timeline, _digitize_chart


def _open_popup(d: AppDriver, tag: str) -> list[dict]:
    d.click(968, 1363, pause=1.0)
    items = d.see(f"{tag}_popup", retries=3)
    if not any("请选择不同款式" in i.text for i in items):
        d.click(968, 1363, pause=1.0)
        items = d.see(f"{tag}_popup_retry", retries=3)
    tab = next((i for i in items if i.conf >= 0.2 and i.text.strip() == "销量"
                and 420 <= i.y <= 740 and i.x > 1000), None)
    if tab:
        d.click(tab.center[0], tab.center[1], pause=0.85)
        items = d.see(f"{tag}_sales", retries=3)
    return parse_hat_cards(items)


def collect_beanie_top6() -> dict:
    run_dir = RUNS / "pat_beanie_top6"
    run_dir.mkdir(parents=True, exist_ok=True)
    d = AppDriver(run_dir=run_dir)
    cards = parse_cards(search_brand(d, "巴塔哥尼亚"))
    for _ in range(6):
        if any("绒线帽" in (c.get("title") or "") for c in cards):
            break
        time.sleep(0.8)
        cards = parse_cards(d.see("beanie_nav_retry", retries=2))
    idx = next((i for i, c in enumerate(cards) if "绒线帽" in (c.get("title") or "")), None)
    if idx is None:
        raise RuntimeError("销量榜未找到绒线帽")
    parent = cards[idx]
    open_card(d, idx)
    vcards = _open_popup(d, "beanie_all")
    (run_dir / "popup_cards.json").write_text(json.dumps(vcards, ensure_ascii=False, indent=2), encoding="utf-8")
    print("BEANIE CARDS:", [(c["name"], c["sales_label"], c["price"]) for c in vcards], flush=True)

    ckpt = RUNS / "巴塔哥尼亚_top10_checkpoint.json"
    raw = json.loads(ckpt.read_text(encoding="utf-8"))
    # Preserve the independently verified black-OS #1 record from the finalized dataset.
    finalized = json.loads((Path(__file__).resolve().parent.parent / "data" / "巴塔哥尼亚_variant_data.json").read_text(encoding="utf-8"))
    verified_first = next((s for s in finalized["skus"]
                           if s.get("parent_rank") == 7 and "黑色" in (s.get("variant_title") or "")), None)
    raw["skus"] = [s for s in raw["skus"] if s.get("parent_rank") != 7]
    if verified_first:
        raw["skus"].append(verified_first)
    added = 0
    for vi, vc in enumerate(vcards[:6]):
        if vi == 0:
            continue
        tag = f"beanie_v{vi+1}"
        if vi > 0:
            _open_popup(d, tag)
        cx = 615 + int(vc["col"]) * 208 + 100
        cy = 650 if int(vc["row"]) == 0 else 900
        d.click(cx, cy, pause=0.95)
        d.see(f"{tag}_picked", retries=2)
        hit = next((i for i in d.last_items if "最近购买" in i.text or "分钟前购买" in i.text), None)
        if not hit:
            print(f"  #{vi+1} {vc.get('name')} 未找到最近购买入口", flush=True)
            continue
        d.click(hit.center[0], hit.center[1], pause=0.75)
        for wk in range(8):
            if any("购买记录" in i.text or "成交均价" in i.text for i in d.last_items):
                break
            time.sleep(0.45)
            d.see(f"{tag}_sheet_wait{wk}", retries=1)
        color = (vc.get("name") or "").strip()
        d.ocr_zoomed((0, 430, 1100, 530), scale=3)
        chip = next((i for i in d.last_items if 430 <= i.y <= 530 and i.conf >= 0.2
                     and color[:2] in i.text and "OS" in i.text.upper()), None)
        if chip:
            d.click(chip.center[0], chip.center[1], pause=0.8)
        elif vi <= 4:
            # Chip row order matches the 款式 sales order: 黑色 / 紫色 / 蓝色 / 灰色 / 深蓝色.
            d.click(193 + vi * 174, 493, pause=0.8)
        d.see(f"{tag}_filtered", retries=2)
        chart = _digitize_chart(d, tag)
        tl = _collect_filtered_timeline(d, tag, None, chip.text.strip() if chip else color)
        _close_sheet(d)
        # Verify the timeline actually contains this color (otherwise sheet stayed unfiltered).
        samples = tl.get("samples") or []
        matched = any(color[:2] in (r.get("variant") or "") for r in samples)
        if not matched:
            print(f"  #{vi+1} {color} 未确认按颜色筛选，丢弃 100 件耗时（不冒充细分值）", flush=True)
            tl["sell_100_time"] = {"value": None, "unit": None, "method": "unavailable"}
            tl["explicit_100_note"] = False
        title = f"{color}-OS"
        sales_shots = sorted(run_dir.glob("beanie_all_sales_*.png"))
        ev = {
            "series_popup_shot": str(sales_shots[-1]) if sales_shots else None,
            "chart_shot": chart["chart_shot"],
            "timeline_tail_shot": tl["tail_shot"],
            "sheet_filtered_shot": str(d.last_shot),
            "series_card": {"name": vc.get("name"), "sales_label": vc.get("sales_label"),
                            "price": vc.get("price"), "row": vc.get("row"), "col": vc.get("col"),
                            "name_y": 700 if vc.get("row") == 0 else 950},
        }
        rec = {
            "rank": 0, "parent_rank": 7, "parent_title": parent.get("title"),
            "parent_sales_label_raw": parent.get("sales_label_raw"),
            "parent_sales_count": parent.get("sales_count"),
            "category": "apparel", "size": "OS", "color": color,
            "variant_series_entry": "款式弹窗销量排序",
            "variant_rank_in_series": vi + 1,
            "variant_title": title, "variant_code": None,
            "variant_sales_label_raw": vc.get("sales_label", ""),
            "variant_sales_count": vc.get("sales_count"),
            "variant_sales_note": "目标 App「请选择不同款式」弹窗按『销量』排序，细分颜色卡片直接展示『x人付款』数值。",
            "current_price": ({"value": vc["price"], "currency": "CNY",
                               "source": "目标 App 款式弹窗卡片展示价", "captured_at": now_iso()}
                              if vc.get("price") is not None else None),
            "avg_transaction_price": chart.get("avg_transaction_price"),
            "want_count": chart.get("want_count"),
            "sell_100_time": tl["sell_100_time"],
            "timeline_explicit_100_note": tl["explicit_100_note"],
            "timeline_tail": tl["tail_record"],
            "timeline_samples": tl["samples"],
            "filter_applied": matched,
            "price_history": chart["points"],
            "price_history_source": ("目标电商 App「最近购买」按颜色筛选后的价格趋势折线（按坐标轴刻度数字化）"
                                     if chart["points"] else None),
            "chart_calibration": chart["calibration"],
            "overseas": {}, "captured_at": now_iso(), "evidence": ev,
        }
        raw["skus"].append(rec)
        added += 1
        print(f"  -> P7#{vi+1} {title} | ¥{vc.get('price')} | "
              f"100件 {tl['sell_100_time'].get('value')}{tl['sell_100_time'].get('unit') or ''} "
              f"| 走势 {len(chart['points'])} 点", flush=True)
        ckpt.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"added": added, "total": len(raw["skus"])}


if __name__ == "__main__":
    print(collect_beanie_top6())
