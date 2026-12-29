"""Backfill real price fields (lowest ask / deal / avg / release price) from saved screenshots.

Only runs offline OCR on evidence PNGs already captured by the App RPA; never invents values.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .core import DATA, ROOT, AppDriver, extract_trend_prices, now_iso
from .variant_collector import read_detail_price

RUNS = ROOT / "runs"


def _blob(items) -> str:
    return " ".join(i.text for i in items if i.conf >= 0.2)


def backfill_prices(brand: str) -> dict[str, int]:
    raw_path = DATA / f"{brand.lower()}_variant_raw.json"
    ckpt_path = RUNS / f"{brand.lower()}_top10_checkpoint.json"
    run_dir = RUNS / "price_patch_ocr"
    run_dir.mkdir(parents=True, exist_ok=True)
    d = AppDriver(run_dir=run_dir)
    ocr_cache: dict[str, list] = {}

    def ocr_file(p: str | None) -> list:
        if not p or not Path(p).exists():
            return []
        if p not in ocr_cache:
            try:
                ocr_cache[p] = d.ocr(Path(p), retries=2)
            except Exception:
                ocr_cache[p] = []
        return ocr_cache[p]

    stats: dict[str, int] = {"lowest_ask": 0, "release": 0, "avg": 0, "last_deal": 0,
                             "current_price_from_lowest_ask": 0, "current_price_from_detail": 0}

    def patch_list(skus: list[dict[str, Any]]) -> None:
        for s in skus:
            ev = s.get("evidence") or {}
            shots = [ev.get("sheet_filtered_shot"), ev.get("chart_shot")]
            stats_merged: dict[str, Any] = {}
            src_shot = None
            for shot in shots:
                items = ocr_file(shot)
                st = extract_trend_prices(_blob(items))
                # Also restrict to the trend bar band to avoid OCR picking random ¥ in rows
                band_txt = " ".join(i.text for i in items if 590 <= i.y <= 650 and i.x >= 1500)
                bst = extract_trend_prices(band_txt)
                for k, v in bst.items():
                    if v is not None:
                        st[k] = v
                for k, v in st.items():
                    if v is not None:
                        if k == "avg_transaction_price" and stats_merged.get(k) is not None:
                            continue
                        stats_merged[k] = v
                        src_shot = shot
            if stats_merged.get("lowest_ask_price") is not None and s.get("lowest_ask_price") is None:
                s["lowest_ask_price"] = stats_merged["lowest_ask_price"]
                stats["lowest_ask"] += 1
            elif s.get("lowest_ask_price") is not None:
                stats_merged.setdefault("lowest_ask_price", s["lowest_ask_price"])
            if s.get("release_price") is None and stats_merged.get("release_price") is not None:
                s["release_price"] = stats_merged["release_price"]
                stats["release"] += 1
            if s.get("avg_transaction_price") is None and stats_merged.get("avg_transaction_price") is not None:
                s["avg_transaction_price"] = stats_merged["avg_transaction_price"]
                stats["avg"] += 1
            if s.get("last_deal_price") is None and stats_merged.get("last_deal_price") is not None:
                s["last_deal_price"] = stats_merged["last_deal_price"]
                stats["last_deal"] += 1
            if s.get("want_count") is None and stats_merged.get("want_count") is not None:
                s["want_count"] = stats_merged["want_count"]
            if src_shot:
                s["price_stats_evidence_shot"] = src_shot

            cur = s.get("current_price") or {}
            if cur.get("value") is None:
                det_price, det_text = None, ""
                pk_items = ocr_file(ev.get("series_card_picked_shot"))
                if pk_items:
                    # Only accept a detail top price when the page is not showing 缺货
                    top_blob = " ".join(i.text for i in pk_items if i.y < 260)
                    if "缺货" not in top_blob and "¥--" not in top_blob:
                        det_price, det_text = read_detail_price(pk_items)
                if det_price is not None:
                    s["current_price"] = {
                        "value": det_price, "currency": "CNY", "price_type": "detail",
                        "source": f"目标电商 App 点击细分后详情页顶部展示价（{det_text}）",
                        "captured_at": s.get("captured_at") or now_iso(),
                    }
                    stats["current_price_from_detail"] += 1
                elif stats_merged.get("lowest_ask_price") is not None:
                    ask = stats_merged["lowest_ask_price"]
                    s["current_price"] = {
                        "value": ask, "currency": "CNY", "price_type": "lowest_ask",
                        "source": f"目标电商 App「最近购买」趋势区最低出价（¥{ask:g}；细分卡片显示 ¥-- / 缺货时的当前最低在卖报价）",
                        "captured_at": s.get("captured_at") or now_iso(),
                    }
                    stats["current_price_from_lowest_ask"] += 1
            s["price_patch_at"] = now_iso()

    raw = json.loads(raw_path.read_text(encoding="utf-8"))
    patch_list(raw.get("skus", []))
    raw_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    if ckpt_path.exists():
        ck = json.loads(ckpt_path.read_text(encoding="utf-8"))
        patch_list(ck.get("skus", []))
        ckpt_path.write_text(json.dumps(ck, ensure_ascii=False, indent=2), encoding="utf-8")
    stats["unique_shots_ocrd"] = len(ocr_cache)
    return stats


if __name__ == "__main__":
    for b in ("Dior", "巴塔哥尼亚"):
        print(b, backfill_prices(b))
