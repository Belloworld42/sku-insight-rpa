"""Quality-gate and finalize top-10 sub-SKU datasets (JSON / CSV / HTML / dashboard)."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .assemble import merge_overseas, write_csv
from .core import DATA, ROOT, now_iso
from .dashboard import build_dashboard
from .thumbnails import build_thumbs
from .ui_builder import build_html

RUNS = ROOT / "runs"
JUNK = re.compile(r"[。！？；，,、]|特别好闻|好闻|好看|推荐|购买|评价|香评")


def _norm_title(title: str) -> str:
    t = re.sub(r"\s+", "", title or "").lower()
    return re.sub(r"-(os|均码)$", "", t)


def sync_from_checkpoint(brand: str, max_variants: int = 10) -> int:
    """Adopt the freshest checkpoint as raw, merging complementary real fields from older raw."""
    ckpt_path = RUNS / f"{brand.lower()}_top{max_variants}_checkpoint.json"
    if not ckpt_path.exists():
        return 0
    ckpt = json.loads(ckpt_path.read_text(encoding="utf-8"))
    raw_path = DATA / f"{brand.lower()}_variant_raw.json"
    old = json.loads(raw_path.read_text(encoding="utf-8")) if raw_path.exists() else {"skus": []}
    old_map = {
        (int(s.get("parent_rank") or 0), _norm_title(s.get("variant_title") or "")): s
        for s in old.get("skus", [])
    }
    for s in ckpt.get("skus", []):
        k = (int(s.get("parent_rank") or 0), _norm_title(s.get("variant_title") or ""))
        o = old_map.get(k)
        if not o:
            continue
        if not (s.get("price_history") or []) and o.get("price_history"):
            s["price_history"] = o["price_history"]
            s["chart_calibration"] = o.get("chart_calibration")
            s["price_history_source"] = o.get("price_history_source")
            for ek in ("chart_shot", "sheet_filtered_shot", "timeline_tail_shot"):
                if o.get("evidence", {}).get(ek):
                    s.setdefault("evidence", {})[ek] = o["evidence"][ek]
        if not (s.get("sell_100_time") or {}).get("value") and (o.get("sell_100_time") or {}).get("value"):
            s["sell_100_time"] = o["sell_100_time"]
            s["timeline_explicit_100_note"] = o.get("timeline_explicit_100_note")
            s["timeline_tail"] = o.get("timeline_tail")
            s["timeline_samples"] = o.get("timeline_samples", [])
            if o.get("evidence", {}).get("timeline_tail_shot"):
                s.setdefault("evidence", {})["timeline_tail_shot"] = o["evidence"]["timeline_tail_shot"]
        if not (s.get("current_price") or {}).get("value") and (o.get("current_price") or {}).get("value"):
            s["current_price"] = o["current_price"]
        if not s.get("variant_sales_label_raw") and o.get("variant_sales_label_raw"):
            s["variant_sales_label_raw"] = o["variant_sales_label_raw"]
            s["variant_sales_count"] = o.get("variant_sales_count")
    ckpt["meta"]["synced_from_checkpoint_at"] = now_iso()
    raw_path.write_text(json.dumps(ckpt, ensure_ascii=False, indent=2), encoding="utf-8")
    return len(ckpt.get("skus", []))


def _plausible(s: str) -> bool:
    s = (s or "").strip()
    if not s or JUNK.search(s):
        return False
    if s.upper() in ("DIOR", "IOR", "四", "NONE", "NULL", "好"):
        return False
    if len(s) <= 1:
        return False
    return True


def _score(s: dict[str, Any]) -> tuple:
    t = s.get("sell_100_time") or {}
    return (
        int(t.get("value") is not None),
        int(t.get("method") == "app_variant_exact"),
        len(s.get("price_history") or []),
        int((s.get("current_price") or {}).get("value") is not None),
        bool(s.get("variant_sales_label_raw")),
    )


def finalize(brand: str, category: str, max_variants: int = 10) -> dict[str, Any]:
    raw_path = DATA / f"{brand.lower()}_variant_raw.json"
    data_path = DATA / f"{brand.lower()}_variant_data.json"
    raw = json.loads(raw_path.read_text(encoding="utf-8"))
    skus = raw.get("skus", [])
    kept: list[dict[str, Any]] = []
    by_parent: dict[int, list[dict[str, Any]]] = {}
    for s in skus:
        pr = int(s.get("parent_rank") or 0)
        if pr <= 0:
            continue
        by_parent.setdefault(pr, []).append(s)
    dropped = []
    for pr in sorted(by_parent):
        # Deduplicate by normalized variant title within a parent, keeping richest record.
        groups: dict[str, list[dict[str, Any]]] = {}
        for s in by_parent[pr]:
            title = (s.get("variant_title") or "").strip()
            key = re.sub(r"\s+", "", title).lower()
            groups.setdefault(key, []).append(s)
        chosen: list[dict[str, Any]] = []
        for key, group in groups.items():
            group.sort(key=_score, reverse=True)
            best = dict(group[0])
            # Merge complementary real fields from duplicate captures of the same SKU
            for other in group[1:]:
                if not best.get("price_history") and other.get("price_history"):
                    best["price_history"] = other["price_history"]
                    best["chart_calibration"] = other.get("chart_calibration")
                    best["price_history_source"] = other.get("price_history_source")
                    ev = best.setdefault("evidence", {})
                    for k in ("chart_shot", "sheet_filtered_shot", "timeline_tail_shot"):
                        if other.get("evidence", {}).get(k):
                            ev[k] = other["evidence"][k]
                if not (best.get("sell_100_time") or {}).get("value") and (other.get("sell_100_time") or {}).get("value"):
                    best["sell_100_time"] = other["sell_100_time"]
                    best["timeline_explicit_100_note"] = other.get("timeline_explicit_100_note")
                    best["timeline_tail"] = other.get("timeline_tail")
                    best["timeline_samples"] = other.get("timeline_samples", [])
                    if other.get("evidence", {}).get("timeline_tail_shot"):
                        best.setdefault("evidence", {})["timeline_tail_shot"] = other["evidence"]["timeline_tail_shot"]
                if not (best.get("current_price") or {}).get("value") and (other.get("current_price") or {}).get("value"):
                    best["current_price"] = other["current_price"]
                if not best.get("variant_sales_label_raw") and other.get("variant_sales_label_raw"):
                    best["variant_sales_label_raw"] = other["variant_sales_label_raw"]
                    best["variant_sales_count"] = other.get("variant_sales_count")
            if not _plausible(best.get("variant_title") or ""):
                dropped.append((pr, best.get("variant_rank_in_series"), best.get("variant_title")))
                continue
            chosen.append(best)
        chosen.sort(key=lambda x: (int(x.get("variant_rank_in_series") or 99), -_score(x)[0]))
        for vi, rec in enumerate(chosen[:max_variants]):
            rec["variant_rank_in_series"] = vi + 1
            kept.append(rec)
    kept.sort(key=lambda s: (int(s.get("parent_rank") or 99), int(s.get("variant_rank_in_series") or 99)))
    for i, s in enumerate(kept):
        s["rank"] = i + 1
    raw["skus"] = kept
    raw["meta"]["finalized_at"] = now_iso()
    raw["meta"]["ranking"] = (
        f"目标 App 品牌搜索「销量」排序前 {len(by_parent)} 个商品，每个商品在系列弹窗按「销量」排序取前 {max_variants} 个细分 SKU"
        + ("（服装精确到颜色×尺码）" if category == "apparel" else "（美妆精确到色号/规格）")
    )
    raw_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    merged = merge_overseas(json.loads(json.dumps(raw)), brand)
    data_path.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    write_csv(merged, DATA / f"{brand.lower()}_variant_data.csv")
    build_html(merged, ROOT / f"{brand.lower()}_variant_data_report.html")
    build_dashboard()
    return {"brand": brand, "skus": len(kept), "parents": len(by_parent), "dropped": dropped}


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--brand", required=True)
    ap.add_argument("--category", default="cosmetics", choices=("cosmetics", "apparel"))
    args = ap.parse_args()
    print(finalize(args.brand, args.category))
