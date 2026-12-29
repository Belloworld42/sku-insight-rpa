"""Merge per-color full-size apparel collection results into the official dataset.

New records carry real per-size prices read from the 立即购买 spec panel and
color×size-filtered 100-unit times / 90-day trends. Old records that were
collected with one color-card price reused for every size are flagged so they
cannot silently masquerade as verified per-size prices.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from .assemble import assemble
from .color_match import color_identity, parse_color
from .core import DATA
from .dashboard import build_dashboard
from .size_norm import canon_size

SIZE_ORDER = ("XXXS", "XXS", "XS", "S", "M", "L", "XL", "XXL", "XXXL", "OS")
OLD_PRICE_WARNING = (
    "旧批次口径：当前价取颜色卡片/默认尺码展示价，并非该颜色×尺码独立价格"
    "（目标 App「立即购买」规格面板中同色不同尺码价格不同），已清空待按全尺码重采。"
)


def _color_key(rec: dict[str, Any]) -> str:
    title = rec.get("variant_title") or ""
    _, code = parse_color(title)
    if code:
        return f"CODE:{code}"
    code = rec.get("variant_code")
    if code:
        return f"CODE:{str(code).strip().upper()}"
    # No /色号: require full Chinese name, never a 2-char prefix.
    return color_identity(rec.get("color") or title)


def _size_key(rec: dict[str, Any]) -> str:
    return canon_size(rec.get("size"))


def _item_key(rec: dict[str, Any]) -> tuple[int, str, str]:
    return (int(rec.get("parent_rank") or 0), _color_key(rec), _size_key(rec))


VERIFIED_FIELDS = (
    "filter_applied", "sell_100_time", "timeline_tail", "timeline_samples",
    "price_history", "price_history_source", "chart_calibration",
    "timeline_explicit_100_note", "timeline_scope_note", "price_history_note",
    "purchase_records_label_raw", "size_selection_note",
    "timeline_explicit_100_evidence_shot", "price_stats_evidence_shot",
)
EVIDENCE_FIELDS = ("chart_shot", "timeline_tail_shot", "sheet_filtered_shot",
                   "price_stats_evidence_shot", "buy_panel_shot")


def _has_verified(rec: dict[str, Any]) -> bool:
    return bool(rec.get("filter_applied")) and bool(
        (rec.get("sell_100_time") or {}).get("value") is not None
        or rec.get("price_history")
    )


def _per_size_price(rec: dict[str, Any]) -> bool:
    src = (rec.get("current_price") or {}).get("source") or ""
    return "独立展示价" in src or "独立价" in src


def _complement(target: dict[str, Any], donor: dict[str, Any]) -> None:
    """Only fill genuinely missing verified fields; never overwrite a real value."""
    if (target.get("current_price") or {}).get("value") is None and _per_size_price(donor):
        target["current_price"] = donor["current_price"]
        target.pop("current_price_note", None)
        target["price_scope_warning"] = False
    if _has_verified(donor) and not _has_verified(target):
        for k in VERIFIED_FIELDS:
            if donor.get(k) not in (None, [], False, ""):
                target[k] = donor[k]
        ev = target.setdefault("evidence", {})
        for k in EVIDENCE_FIELDS:
            if (donor.get("evidence") or {}).get(k) and not ev.get(k):
                ev[k] = donor["evidence"][k]
        target["merged_from_earlier_batch"] = True
        if donor.get("error"):
            target["earlier_batch_error"] = donor["error"]


def merge(full_path: Path, collected_paths: list[Path], brand: str = "巴塔哥尼亚") -> dict[str, Any]:
    full = json.loads(full_path.read_text(encoding="utf-8"))
    raw_new: list[dict[str, Any]] = []
    for p in collected_paths:
        res = json.loads(p.read_text(encoding="utf-8"))
        raw_new.extend(res.get("skus", []))
    # 丢弃「详情页未找到最近购买入口」等无尺码占位条目，避免污染按色号整组替换
    raw_new = [r for r in raw_new if _size_key(r) and r.get("filter_applied") is not None]
    if not raw_new:
        raise ValueError("没有可合并的新采集记录")

    # 先按 (父商品, 色号, 尺码) 合并多批次新采集，真筛选字段互补不覆写
    by_key: dict[tuple[int, str, str], dict[str, Any]] = {}
    for r in raw_new:
        k = _item_key(r)
        if k in by_key:
            _complement(by_key[k], r)
            _complement(r, by_key[k])
            if not _has_verified(by_key[k]) and _has_verified(r):
                by_key[k] = r
        else:
            by_key[k] = r
    new_records = list(by_key.values())
    recolored = {(r.get("parent_rank"), _color_key(r)) for r in new_records}

    merged: list[dict[str, Any]] = []
    seen: set[tuple[int, str, str]] = set()
    for r in new_records:
        k = _item_key(r)
        seen.add(k)
        merged.append(r)

    old_by_key = {_item_key(r): r for r in full.get("skus", [])}
    dropped = 0
    flagged = 0
    reused = 0
    combined_old_keys = set(old_by_key) & seen
    for k, r in old_by_key.items():
        p_rank = int(r.get("parent_rank") or 0)
        if (p_rank, _color_key(r)) in recolored:
            if k in combined_old_keys:
                # 同尺码旧批次可能有已通过校验的 100 件耗时与走势，互补保留
                target = by_key[k]
                before = _has_verified(target)
                _complement(target, r)
                if not before and _has_verified(target):
                    reused += 1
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
        f"合并 {len(raw_new)} 条多批次按颜色×尺码独立采集记录（去重后 {len(new_records)} 条），"
        f"移除同色旧口径 {dropped} 条（互补复用旧批次真实筛选字段 {reused} 条），"
        f"清空未重采旧颜色卡片价 {flagged} 条；"
        "价格来源为「立即购买」规格面板逐尺码独立价。"
    )
    full_path.write_text(json.dumps(full, ensure_ascii=False, indent=2), encoding="utf-8")
    built = assemble(full_path, brand=brand, live_fallback=False, variant=True)
    dashboard = build_dashboard()
    return {
        "total": len(merged),
        "new": len(new_records),
        "dropped": dropped,
        "reused_old_verified": reused,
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
