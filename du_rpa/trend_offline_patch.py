"""Offline patch for 90-day price trends that are genuinely visible in already-saved
GUI screenshots but were missed by the original OCR/digitization pass.

Only manually audited SKUs whose screenshot proves:
  * the exact variant (or a single-spec product) is selected/filtered, and
  * a real teal trend line is drawn in the near-90-day window
are eligible. Unfiltered ("全部" mixed) or mismatched screenshots are NEVER used.
"""
from __future__ import annotations

import json
import re
import tempfile
from datetime import date
from pathlib import Path
from typing import Any

from PIL import Image

from .assemble import assemble
from .core import DATA, ROOT, now_iso, run_core
from .dashboard import build_dashboard

# Manually verified against the real popup screenshots (see audit notes).
WHITELIST: dict[str, dict[int, str]] = {
    "巴塔哥尼亚": {
        26: "芯片『海军蓝/NENA-S』高亮，购买记录全为海军蓝/NENA S",
        30: "芯片『骤降紫/PMTP-XL』高亮，购买记录全为骤降紫/PMTP XL",
        34: "芯片『新海军/NENA-S』高亮，购买记录全为新海军/NENA S",
        36: "芯片『灰色/FGE-XXL』高亮，购买记录全为灰色/FGE XXL",
        63: "芯片『深自然拼羽灰/DNPG』高亮，购买记录全为深自然拼羽灰/DNPG XXS",
    },
    "dior": {
        79: "单规格商品『旷野之粹50ml』，购买记录(58)全为该规格，x轴日期 10.20–12.23 在90天内",
    },
}

Y_TICK_RE = re.compile(r"^\s*¥?\s*([0-9][0-9,]{2,}(?:\.[0-9]+)?)\s*$")


def _ocr_items(path: Path, offset_x: float = 0, offset_y: float = 0) -> list[dict[str, Any]]:
    res = run_core("ocr", str(path), timeout=120)
    return [{**it, "x": float(it["x"]) + offset_x, "y": float(it["y"]) + offset_y}
            for it in res.get("items", [])]


def _augment_y_ticks(img_path: Path, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Zoom-OCR the y-axis band so faint ticks missed in the full-frame pass are recovered."""
    im = Image.open(img_path)
    scale = im.width / 2048.0  # OCR coordinates are screen points on a 2048-wide window
    # Locate the first full-frame ¥ tick to anchor the crop window.
    anchors = [it for it in items if Y_TICK_RE.match(it["text"].strip())
               and 500 <= it["y"] <= 900 and it["x"] < 220]
    y0 = int(min((a["y"] for a in anchors), default=610) / scale) - 40
    y1 = y0 + 320
    x1 = int(420 / scale)
    box = (0, max(0, y0), x1, min(im.height, y1))
    with tempfile.TemporaryDirectory() as td:
        crop_path = Path(td) / "yaxis.png"
        im.crop(box).save(crop_path)
        zoom = _ocr_items(crop_path, offset_x=0, offset_y=box[1] * scale)
    def _tick_key(it: dict[str, Any]) -> tuple[float, int] | None:
        m = Y_TICK_RE.match(it["text"].strip())
        if not m:
            return None
        return (round(float(m.group(1).replace(",", ""))), round(it["y"] / 6))

    merged = list(items)
    seen = {k for it in merged if (k := _tick_key(it)) is not None}
    for it in zoom:
        key = _tick_key(it)
        if key is None:
            continue
        if key not in seen:
            seen.add(key)
            merged.append(it)
    return merged


def patch_brand(brand: str, ranks: set[int] | None = None) -> dict[str, Any]:
    from .chart_digitizer import digitize
    from .core import OcrItem

    wl = WHITELIST.get(brand, {})
    if not wl:
        return {"brand": brand, "patched": [], "skipped": []}
    data_path = DATA / f"{brand.lower().replace(' ', '_')}_variant_data.json"
    data = json.loads(data_path.read_text(encoding="utf-8"))
    by_rank = {int(s["rank"]): s for s in data["skus"]}
    patched: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for rank, reason in wl.items():
        if ranks is not None and rank not in ranks:
            continue
        s = by_rank.get(rank)
        if not s or s.get("price_history"):
            skipped.append({"rank": rank, "reason": "already_has_history_or_missing"})
            continue
        shot_rel = (s.get("evidence") or {}).get("chart_shot")
        if not shot_rel:
            skipped.append({"rank": rank, "reason": "no_chart_shot"})
            continue
        p = Path(shot_rel)
        if not p.is_absolute():
            p = ROOT / p
        if not p.exists():
            p = ROOT / shot_rel
        if not p.exists():
            skipped.append({"rank": rank, "reason": "missing_file"})
            continue
        raw_items = _ocr_items(p)
        items = _augment_y_ticks(p, raw_items)
        ocr_items = [OcrItem(i["text"], float(i["conf"]), float(i["x"]),
                             float(i["y"]), float(i["w"]), float(i["h"])) for i in items]
        dig = digitize(p, ocr_items, 2026, max_date=date(2026, 12, 25), window_days=90)
        pts = dig.get("points") or []
        y_axis = dig.get("y_axis") or []
        lo = min((y["label"] for y in y_axis), default=None)
        hi = max((y["label"] for y in y_axis), default=None)
        prices = [q["price"] for q in pts]
        span = ((date.fromisoformat(pts[-1]["date"]) - date.fromisoformat(pts[0]["date"])).days
                if pts else None)
        ok = (len(pts) >= 8 and lo is not None and hi is not None
              and min(prices) >= lo * 0.99 and max(prices) <= hi * 1.01
              and span is not None and 30 <= span <= 90)
        rec = {
            "rank": rank, "title": s.get("variant_title"), "reason": reason,
            "shot": shot_rel, "status": dig.get("status"), "points": len(pts),
            "span_days": span, "price_range": [min(prices), max(prices)] if prices else None,
            "y_axis_range": [lo, hi], "accepted": bool(ok),
        }
        if not ok:
            rec["reject_reason"] = "calibration_out_of_range_or_short_span"
            skipped.append(rec)
            continue
        s["price_history"] = pts
        s["price_history_source"] = (
            "目标电商 App「最近购买」弹层近 90 天价格趋势折线（放大 OCR 补齐 y 轴刻度后数字化，"
            "按坐标轴刻度校准，误差约 ±1~3 元；对已保存真实截图离线补回）"
        )
        s["chart_calibration"] = {
            "y_axis": y_axis, "x_axis": dig.get("x_axis"),
            "dropped_y_ticks": dig.get("dropped_y_ticks"),
        }
        s["evidence"]["chart_shot"] = shot_rel
        s["evidence"]["trend_offline_patch_at"] = now_iso()
        s["price_history_note"] = f"离线补回：{reason}；已核对 y 轴刻度与价格范围一致。"
        patched.append(rec)
        print(f"[offline_patch] {brand} #{rank} 补回 {len(pts)} 点，"
              f"¥{min(prices):g}–¥{max(prices):g}，跨度 {span} 天")
    if patched:
        data["meta"]["trend_offline_patch_at"] = now_iso()
        data_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        assemble(data_path, brand=brand, live_fallback=False, variant=True)
        build_dashboard()
    return {"brand": brand, "patched": patched, "skipped": skipped}


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--brand", default=None)
    ap.add_argument("--ranks", default=None)
    args = ap.parse_args()
    ranks = {int(x) for x in re.split(r"[,\s]+", args.ranks or "") if x.isdigit()} or None
    brands = [args.brand] if args.brand else list(WHITELIST)
    summary = [patch_brand(b, ranks) for b in brands]
    out = ROOT / "runs" / "trend_offline_patch_audit.json"
    out.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"patched_total": sum(len(x["patched"]) for x in summary),
                      "audit": str(out)}, ensure_ascii=False))
