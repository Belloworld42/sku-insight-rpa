"""Merge variant-level RPA data for the target app with verified overseas sources and emit JSON/CSV/HTML."""
from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from .core import DATA, ROOT, now_iso
from .overseas import lookup_all, load_verified_cache, save_verified_cache
from .ui_builder import build_html

REGION_ORDER = ("JP", "KR", "HK")
VARIANT_SCOPE_NOTE = (
    "该价格为所属商品同款/同系列官方公开定价；多数彩妆色号官方同价，"
    "本项未按具体细分色号逐一核验，请以来源页色号/规格说明为准。"
)
APPAREL_SCOPE_NOTE = (
    "该价格为所属服装款式的官方公开定价（或授权零售价，见渠道说明）；"
    "未按具体颜色×尺码逐一核验，请以来源页规格说明为准。"
)


def _verified_entry(r: str, cand: dict[str, Any], scope_note: str,
                    source_type: str) -> dict[str, Any]:
    return {
        "region": r,
        "label": {"JP": "日本", "KR": "韩国", "HK": "中国香港"}[r],
        "currency": cand.get("currency") or {"JP": "JPY", "KR": "KRW", "HK": "HKD"}[r],
        "price": cand["price"],
        "price_text": cand.get("price_text"),
        "store": cand.get("store"),
        "url": cand.get("url"),
        "snippet": cand.get("snippet"),
        "status": cand.get("status", "verified"),
        "note": cand.get("note"),
        "scope_note": scope_note,
        "verified_at": cand.get("verified_at"),
        "source_type": source_type,
    }


def merge_overseas(raw: dict[str, Any], brand: str, live_fallback: bool = False) -> dict[str, Any]:
    cache = load_verified_cache(brand)
    scope_note = APPAREL_SCOPE_NOTE if raw.get("meta", {}).get("category") == "apparel" else VARIANT_SCOPE_NOTE
    live_by_canonical: dict[str, dict[str, Any]] = {}
    for s in raw.get("skus", []):
        parent_rank = str(s.get("parent_rank") or s.get("rank"))
        entry = cache.get(parent_rank, {})
        canonical = entry.get("canonical") or s.get("canonical")
        if canonical:
            s["canonical"] = canonical
        ov: dict[str, dict[str, Any]] = {}
        for r in REGION_ORDER:
            cand = entry.get(r)
            src_type = "verified_web_research"
            if not (cand and cand.get("price") is not None):
                # 已有数据中人工核验过的价格不因缓存缺失而被清空
                old = (s.get("overseas") or {}).get(r)
                if old and old.get("price") is not None and old.get("url"):
                    cand = old
                    src_type = old.get("source_type") or "verified_web_research"
            if cand and cand.get("price") is not None:
                ov[r] = _verified_entry(r, cand, scope_note, src_type)
            else:
                ov[r] = {
                    "region": r,
                    "label": {"JP": "日本", "KR": "韩国", "HK": "中国香港"}[r],
                    "currency": {"JP": "JPY", "KR": "KRW", "HK": "HKD"}[r],
                    "price": None,
                    "status": "unverified",
                    "note": (cand or {}).get("note") or "未检索到可核验的公开专柜价格（不做估算）",
                }
        # 同一母商品只联网检索一次，结果回填核验缓存供后续复用
        if live_fallback and canonical and any(o["price"] is None for o in ov.values()):
            if canonical not in live_by_canonical:
                live_by_canonical[canonical] = lookup_all(canonical)
            live = live_by_canonical[canonical]
            ce = cache.setdefault(parent_rank, {"canonical": canonical})
            ce.setdefault("canonical", canonical)
            for r in REGION_ORDER:
                if ov[r]["price"] is None and live[r].get("price") is not None:
                    ov[r] = _verified_entry(r, live[r], scope_note, "live_search")
                    ce[r] = {k: v for k, v in ov[r].items() if k not in ("scope_note", "source_type")}
        s["overseas"] = ov
    if live_by_canonical:
        save_verified_cache(brand, cache)
    raw["meta"]["assembled_at"] = now_iso()
    raw["meta"]["overseas_policy"] = (
        "日本/韩国/中国香港专柜价格均附可点击真实来源链接；按所属商品同款/同系列映射，"
        "并在 scope_note 中注明未按具体色号逐一核验；小样装不以正装价替代；"
        "无法核验的地区保持 price=null 并标注原因，绝不估算或编造。"
    )
    return raw


def _hours100(s: dict[str, Any]) -> float:
    """卖出 100 件耗时统一折算为小时；缺失排末尾。"""
    t = s.get("sell_100_time") or {}
    if t.get("value") is None:
        return float("inf")
    try:
        v = float(t["value"])
    except (TypeError, ValueError):
        return float("inf")
    u = str(t.get("unit") or "").lower()
    if "天" in u or "day" in u or u == "d":
        return v * 24
    if "分钟" in u or "min" in u:
        return v / 60
    if "秒" in u or "sec" in u:
        return v / 3600
    return v


def write_csv(data: dict[str, Any], path: Path) -> Path:
    cols = [
        "rank", "parent_rank", "parent_title", "parent_sales_label_raw",
        "variant_title", "variant_code", "variant_rank_in_series", "size",
        "variant_sales_label_raw", "variant_sales_count",
        "sell_100_value", "sell_100_unit", "sell_100_method", "sell_100_formula",
        "current_price_cny", "avg_transaction_price_cny", "want_count",
        "history_points", "history_min", "history_max",
        "JP_price", "JP_url", "KR_price", "KR_url", "HK_price", "HK_url",
        "captured_at", "series_popup_shot", "chart_shot", "timeline_tail_shot",
    ]
    with path.open("w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=cols)
        w.writeheader()
        skus = sorted(data.get("skus", []),
                      key=lambda s: (_hours100(s), int(s.get("rank") or 9999)))
        for s in skus:
            hp = s.get("price_history") or []
            t = s.get("sell_100_time") or {}
            cp = s.get("current_price") or {}
            ev = s.get("evidence") or {}
            ov = s.get("overseas") or {}
            row = {
                "rank": s.get("rank"), "parent_rank": s.get("parent_rank"),
                "parent_title": s.get("parent_title"),
                "parent_sales_label_raw": s.get("parent_sales_label_raw"),
                "variant_title": s.get("variant_title"), "variant_code": s.get("variant_code"),
                "variant_rank_in_series": s.get("variant_rank_in_series"), "size": s.get("size"),
                "variant_sales_label_raw": s.get("variant_sales_label_raw"),
                "variant_sales_count": s.get("variant_sales_count"),
                "sell_100_value": t.get("value"), "sell_100_unit": t.get("unit"),
                "sell_100_method": t.get("method"), "sell_100_formula": t.get("formula"),
                "current_price_cny": cp.get("value"),
                "avg_transaction_price_cny": s.get("avg_transaction_price"),
                "want_count": s.get("want_count"),
                "history_points": len(hp),
                "history_min": min((p["price"] for p in hp), default=None),
                "history_max": max((p["price"] for p in hp), default=None),
                "captured_at": s.get("captured_at"),
                "series_popup_shot": ev.get("series_popup_shot"),
                "chart_shot": ev.get("chart_shot"),
                "timeline_tail_shot": ev.get("timeline_tail_shot"),
            }
            for r in REGION_ORDER:
                o = ov.get(r) or {}
                row[f"{r}_price"] = o.get("price")
                row[f"{r}_url"] = o.get("url")
            w.writerow(row)
    return path


def assemble(raw_path: Path | None = None, brand: str = "Dior",
             live_fallback: bool = False, variant: bool = True) -> dict[str, Path]:
    suffix = "variant" if variant else "raw"
    raw_path = raw_path or (DATA / f"{brand.lower()}_{suffix}.json")
    raw = json.loads(raw_path.read_text(encoding="utf-8"))
    merged = merge_overseas(raw, brand, live_fallback=live_fallback)
    out_suffix = "variant_data" if variant else "data"
    json_path = DATA / f"{brand.lower()}_{out_suffix}.json"
    csv_path = DATA / f"{brand.lower()}_{out_suffix}.csv"
    html_path = ROOT / f"{brand.lower()}_{out_suffix}_report.html"
    json_path.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
    write_csv(merged, csv_path)
    build_html(merged, html_path)
    return {"json": json_path, "csv": csv_path, "html": html_path}
