"""Merge per-color full-size apparel collection results into the official dataset.

New records carry real per-size prices read from the 立即购买 spec panel and
color×size-filtered 100-unit times / 90-day trends. Old records that were
collected with one color-card price reused for every size are flagged so they
cannot silently masquerade as verified per-size prices.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

from .assemble import assemble
from .core import DATA
from .dashboard import build_dashboard

SIZE_ORDER = ("XXXS", "XXS", "XS", "S", "M", "L", "XL", "XXL", "XXXL", "OS")
OLD_PRICE_WARNING = (
    "旧批次口径：当前价取颜色卡片/默认尺码展示价，并非该颜色×尺码独立价格"
    "（得物「立即购买」规格面板中同色不同尺码价格不同），已清空待按全尺码重采。"
)


def _color_key(rec: dict[str, Any]) -> str:
    title = rec.get("variant_title") or ""
    m = re.search(r"/\s*([A-Za-z0-9]{2,8})\s*[-—]", title)
    if m:
        return m.group(1).upper()
    code = rec.get("variant_code")
    if code:
        return str(code).upper()
    return (rec.get("color") or title).strip().lower()[:2]


def _size_key(rec: dict[str, Any]) -> str:
    return (rec.get("size") or "").strip().upper()


def _item_key(rec: dict[str, Any]) -> tuple[int, str, str]:
    return (int(rec.get("parent_rank") or 0), _color_key(rec), _size_key(rec))


def merge(full_path: Path, collected_paths: list[Path], brand: str = "巴塔哥尼亚") -> dict[str, Any]:
    full = json.loads(full_path.read_text(encoding="utf-8"))
    new_records: list[dict[str, Any]] = []
    for p in collected_paths:
        res = json.loads(p.read_text(encoding="utf-8"))
        new_records.extend(res.get("skus", []))
    if not new_records:
        raise ValueError("没有可合并的新采集记录")

    new_keys = {_item_key(r) for r in new_records}
    recolored = {(r.get("parent_rank"), _color_key(r)) for r in new_records}

    merged: list[dict[str, Any]] = []
    seen: set[tuple[int, str, str]] = set()
    for r in new_records:
        k = _item_key(r)
        if k in seen:
            continue
        seen.add(k)
        merged.append(r)

    dropped = 0
    flagged = 0
    for r in full.get("skus", []):
        k = _item_key(r)
        p_rank = int(r.get("parent_rank") or 0)
        if (p_rank, _color_key(r)) in recolored:
            # Whole color was recollected at full-size granularity; drop stale
            # single-size / OCR-duplicate entries for that color.
            dropped += 1
            continue
        if k in seen:
            continue
        if (r.get("current_price") or {}).get("value") is not None:
            r["current_price"] = None
            r["current_price_note"] = OLD_PRICE_WARNING
            r["price_scope_warning"] = True
            flagged += 1
        seen.add(k)
        merged.append(r)

    merged.sort(key=lambda r: (
        int(r.get("parent_rank") or 0),
        _color_key(r),
        SIZE_ORDER.index(_size_key(r)) if _size_key(r) in SIZE_ORDER else 99,
        int(r.get("rank") or 0),
    ))
    for i, r in enumerate(merged, 1):
        r["rank"] = i
    full["skus"] = merged
    meta = full.setdefault("meta", {})
    meta["per_size_price_merge_at"] = __import__("datetime").datetime.now().astimezone().isoformat(timespec="seconds")
    meta["per_size_price_merge_note"] = (
        f"合并 {len(new_records)} 条按颜色×尺码独立采集记录，"
        f"移除同色旧口径 {dropped} 条，清空旧颜色卡片价 {flagged} 条；"
        "价格来源为「立即购买」规格面板逐尺码独立价。"
    )
    full_path.write_text(json.dumps(full, ensure_ascii=False, indent=2), encoding="utf-8")
    built = assemble(full_path, brand=brand, live_fallback=False, variant=True)
    dashboard = build_dashboard()
    return {
        "total": len(merged),
        "new": len(new_records),
        "dropped": dropped,
        "flagged_old_price": flagged,
        "built": {k: str(v) for k, v in built.items()},
        "dashboard": str(dashboard),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=DATA / "巴塔哥尼亚_variant_data.json")
    ap.add_argument("--collected", type=Path, nargs="+", required=True)
    ap.add_argument("--brand", default="巴塔哥尼亚")
    args = ap.parse_args()
    print(json.dumps(merge(args.data, args.collected, args.brand), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
