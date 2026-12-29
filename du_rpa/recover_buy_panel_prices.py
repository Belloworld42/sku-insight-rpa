"""Recover real per-size current prices from 立即购买 spec panel evidence.

Root cause of the 2026-12-26 price loss: _parse_buy_panel_size_prices only
accepted bare size tokens such as 'XS', while the real spec panel renders
either 'XS（身高158-170cm 体重50-60kg） ¥387' (inline hint + price) or a
separate size row followed by an aligned price row. Valid per-size prices
were therefore discarded even though the real screenshots contain them.

This module provides a layout-aware OCR parser, offline recovery from saved
screenshots, and bounded GUI recovery for colors that have no screenshot yet.
Every recovered value is traceable to a real screenshot; nothing is estimated.
"""
from __future__ import annotations

import argparse
import glob
import json
import re
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image, ImageEnhance, ImageOps

from .assemble import assemble
from .color_match import color_matches, parse_color  # noqa: F401 (re-exported)
from .core import DATA, OcrItem, ROOT, run_core
from .dashboard import build_dashboard
from .size_norm import (  # noqa: F401 (SIZE_AT_START re-exported)
    SIZE_AT_START, SIZE_LADDER, TAIL_SIZE, canon_size,
)

PRICE_ANY = re.compile(r"[~～]?[¥￥]\s*([0-9][0-9,]*(?:\.[0-9]+)?|--|－|—)")
PRICE_HEAD = re.compile(r"^[~～]?[¥￥]\s*([0-9][0-9,]*(?:\.[0-9]+)?|--|－|—)")
VARIANT_PREFIX = re.compile(r"^p(\d+)v(\d+)_")
PRICE_SOURCE = "离线复核真实「立即购买」规格面板截图（逐尺码独立展示价）"


def _conf(it: dict[str, Any]) -> float:
    try:
        return float(it.get("conf", 0.5))
    except (TypeError, ValueError):
        return 0.5


def _cell_width(anchors: list[dict[str, Any]]) -> float:
    xs = sorted({round(a["x"], 1) for a in anchors})
    gaps = [b - a for a, b in zip(xs, xs[1:]) if 40 <= b - a <= 600]
    if not gaps:
        return 220.0
    gaps.sort()
    return gaps[len(gaps) // 2]


def _positional_anchors(
    band: list[dict[str, Any]], anchors: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Attribute one garbled size token from its ordered row context, never by digit.

    A short unrecognized token (e.g. OCR reading 'L' as '1') is accepted as a
    size anchor only when:
      - the same row has >=4 recognized anchors strictly ascending in SIZE_LADDER;
      - the token sits between two adjacent anchors whose ladder indices differ
        by exactly 2 (one unique missing slot, e.g. M ... XL => L);
      - its x position is near the midpoint of that gap and consistent with the
        row's cell pitch.
    No digit-to-size mapping is ever used.
    """
    extra: list[dict[str, Any]] = []
    rows: list[list[dict[str, Any]]] = []
    for a in sorted(anchors, key=lambda z: z["y"]):
        if rows and abs(a["y"] - rows[-1][0]["y"]) <= 8:
            rows[-1].append(a)
        else:
            rows.append([a])
    known = {a["size"] for a in anchors}
    for row in rows:
        row.sort(key=lambda z: z["x"])
        if len(row) < 4 or any(a["size"] not in SIZE_LADDER for a in row):
            continue
        ladder = [SIZE_LADDER.index(a["size"]) for a in row]
        if not all(x < y for x, y in zip(ladder, ladder[1:])):
            continue
        pitch = _cell_width(row)
        if not (80 <= pitch <= 600):
            continue
        for it in band:
            txt = it["text"].strip()
            # Only a single-character token (shorter than any valid size label)
            # is unambiguous OCR corruption; its character value is ignored.
            if len(txt) != 1 or "¥" in txt or PRICE_ANY.search(txt) or SIZE_AT_START.match(txt):
                continue
            if not any(abs(it["y"] - a["y"]) <= 8 for a in row):
                continue
            for left, right in zip(row, row[1:]):
                if not (left["x"] + 10 < it["x"] < right["x"] - 10):
                    continue
                il, ir = SIZE_LADDER.index(left["size"]), SIZE_LADDER.index(right["size"])
                if ir - il != 2:
                    continue
                slot = SIZE_LADDER[il + 1]
                if slot in known:
                    continue
                gap = right["x"] - left["x"]
                if gap > 2.5 * pitch:
                    continue
                if abs((it["x"] - left["x"]) - (right["x"] - it["x"])) > 0.35 * gap:
                    continue
                extra.append({
                    "x": it["x"], "y": it["y"], "w": it["w"], "text": txt,
                    "size": slot, "item": it, "positional": True,
                })
                known.add(slot)
                break
    return extra


def _ocr_dicts(items: list[OcrItem] | list[dict[str, Any]]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for i in items:
        if isinstance(i, dict):
            out.append(i)
        else:
            out.append({
                "text": i.text, "conf": i.conf, "x": i.x, "y": i.y,
                "w": i.w, "h": i.h,
            })
    return out


def parse_buy_panel_size_prices_detailed(
    items: list[OcrItem] | list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Parse per-size prices with confidence and cell-boundary ownership checks.

    Layout A (T-shirts): size label with height/weight hint and its ¥ price on
    the same line (e.g. 'XS（身高158-170cm...）' + '¥387', or merged into one
    OCR item 'L（身高176-185cm...）¥375').
    Layout B (fleece / down): size label row followed ~50px below by an x-aligned
    price row (e.g. 'XS','S','M','XL' then '¥1156','¥1040', ...).

    Every ¥ must be assigned to its own size cell: embedded ¥ is bounded by the
    anchor's cell width, same-row prices require a left-anchor match, and aligned
    price rows require a unique closest anchor. Ambiguous prices are dropped.
    """
    raw = _ocr_dicts(items)
    label = next(
        (i for i in raw if "尺码" in i["text"] and ("常穿码" in i["text"] or i["y"] > 900)),
        None,
    )
    y0 = label["y"] if label else 1076
    lo, hi = y0 + 15, min(y0 + 270, 1470)
    band = [i for i in raw if _conf(i) >= 0.2 and lo <= i["y"] <= hi]
    anchors: list[dict[str, Any]] = []
    for it in band:
        m = SIZE_AT_START.match(it["text"].strip())
        if m:
            anchors.append({
                "x": it["x"], "y": it["y"], "w": it["w"], "text": it["text"],
                "size": canon_size(m.group(1)), "item": it,
            })
    if not anchors:
        return {}
    anchors = anchors + _positional_anchors(band, anchors)
    cell_w = _cell_width(anchors)

    prices: list[dict[str, Any]] = []
    for it in band:
        for m in PRICE_ANY.finditer(it["text"]):
            val = _price_value(m.group(1))
            if val is None and m.group(1) not in ("--", "－", "—"):
                continue
            px = it["x"] + it["w"] * min(1.0, (m.start() + 1) / max(1, len(it["text"])))
            prices.append({
                "x": px, "cx": it["x"] + it["w"] / 2, "y": it["y"],
                "val": val, "conf": _conf(it), "item": it,
            })

    out: dict[str, dict[str, Any]] = {}
    # 1) price embedded in a size anchor item: must fall inside this cell only
    for a in anchors:
        t = a["text"]
        hits = []
        for m in PRICE_ANY.finditer(t):
            val = _price_value(m.group(1))
            if val is None and m.group(1) not in ("--", "－", "—"):
                continue
            px = a["x"] + a["w"] * min(1.0, (m.start() + 1) / max(1, len(t)))
            if a["x"] - 10 <= px <= a["x"] + max(a["w"] + 25, cell_w * 0.8, 70):
                hits.append((px, val))
        # More than one ¥ inside one cell means adjacent cells were merged by OCR.
        if len(hits) == 1:
            px, val = hits[0]
            out.setdefault(a["size"], {
                "value": val, "conf": _conf(a["item"]), "x": px, "y": a["y"],
                "path": "embedded",
            })
    anchor_items = {id(a["item"]) for a in anchors}
    for p in prices:
        if id(p["item"]) in anchor_items:
            continue
        # 2) price on the same line as size anchors: bounded by cell boundary
        same_row = sorted(
            (a for a in anchors if abs(a["y"] - p["y"]) <= 28),
            key=lambda z: z["x"],
        )
        if same_row:
            cand = [a for a in same_row if a["x"] <= p["x"] + 25]
            if cand:
                a = max(cand, key=lambda z: z["x"])
                idx = same_row.index(a)
                # True cell boundary: the next anchor on the same row.
                right = (same_row[idx + 1]["x"] - 8 if idx + 1 < len(same_row)
                         else a["x"] + max(cell_w, 120))
                if a["x"] - 15 <= p["x"] <= right:
                    out.setdefault(a["size"], {
                        "value": p["val"], "conf": p["conf"], "x": p["x"],
                        "y": p["y"], "path": "same_row",
                    })
            continue
        # 3) separate aligned price row below size row: require unique nearest cell
        cands = []
        for a in anchors:
            dx = abs((a["x"] + 30) - p["cx"])
            dy = abs(a["y"] - p["y"])
            if dx <= min(180, cell_w * 0.75) and dy <= 110:
                cands.append((dx + dy * 0.4, dx, a))
        if cands:
            cands.sort(key=lambda t: t[0])
            if len(cands) == 1 or cands[1][1] - cands[0][1] >= 12:
                _, _, a = cands[0]
                out.setdefault(a["size"], {
                    "value": p["val"], "conf": p["conf"], "x": p["cx"],
                    "y": p["y"], "path": "aligned_row",
                })
    return out


def parse_buy_panel_size_prices(items: list[OcrItem] | list[dict[str, Any]]) -> dict[str, float | None]:
    """Backward-compatible wrapper returning size -> price."""
    return {sz: d["value"] for sz, d in parse_buy_panel_size_prices_detailed(items).items()}


def merge_price_passes(
    primary: dict[str, dict[str, Any]],
    zoom: dict[str, dict[str, Any]],
    top_hint: float | None = None,
) -> tuple[dict[str, float | None], list[dict[str, Any]]]:
    """Merge 1x and 2x OCR passes with confidence arbitration.

    An explicit ¥--/-- (out of stock) on either pass wins and forces None; it is
    never overwritten by a numeric value from the other pass. When both passes
    are numeric and disagree, prefer the higher-confidence pass (subject to the
    panel plausibility band), keeping 1x on ties.
    """
    merged: dict[str, float | None] = {}
    arb: list[dict[str, Any]] = []
    vals = [d["value"] for src in (primary, zoom) for d in src.values()
            if d.get("value") is not None]
    if top_hint is not None:
        vals.append(top_hint)
    med = sorted(vals)[len(vals) // 2] if vals else None
    for sz in sorted(set(primary) | set(zoom)):
        a, b = primary.get(sz), zoom.get(sz)
        va = a.get("value") if a else None
        vb = b.get("value") if b else None
        ca = float(a.get("conf", 0.5)) if a else 0.0
        cb = float(b.get("conf", 0.5)) if b else 0.0
        if a is None:
            merged[sz] = vb
        elif b is None:
            merged[sz] = va
        elif va is None or vb is None:
            # 任一方明确识别到 ¥--（缺货）时，结果必须为 None，不得被数值覆盖。
            merged[sz] = None
            if va != vb:
                arb.append({"size": sz, "primary": va, "zoom": vb,
                            "chosen": None, "reason": "oos_wins"})
        elif va == vb or abs(va - vb) <= 1:
            merged[sz] = vb if cb > ca else va
        else:
            plausible = med is not None and med * 0.25 <= vb <= med * 4.0
            if cb > ca and plausible:
                chosen, reason = vb, "zoom_higher_confidence"
            elif ca > cb:
                chosen, reason = va, "primary_higher_confidence"
            else:
                chosen, reason = va, "equal_conflict_keep_primary"
            merged[sz] = chosen
            arb.append({"size": sz, "primary": va, "primary_conf": ca,
                        "zoom": vb, "zoom_conf": cb, "chosen": chosen,
                        "reason": reason})
    return merged, arb


def _top_hint_value(text: str | None) -> float | None:
    m = PRICE_ANY.search(text or "")
    return _price_value(m.group(1)) if m else None


def _price_value(raw: str) -> float | None:
    if raw in ("--", "－", "—"):
        return None
    try:
        v = float(raw.replace(",", ""))
    except ValueError:
        return None
    if v < 50 or v > 99999:
        return None
    return v


def ocr_buy_panel_shot(
    path: Path, audit: dict[str, Any] | None = None,
) -> tuple[dict[str, float | None], str | None]:
    """OCR a saved spec panel screenshot, with zoom pass for small price text."""
    res = run_core("ocr", str(path), timeout=120)
    items = res.get("items", [])
    prices_det = parse_buy_panel_size_prices_detailed(items)
    label = next(
        (i for i in items if "尺码" in i["text"] and ("常穿码" in i["text"] or i["y"] > 900)),
        None,
    )
    y0 = int(label["y"]) if label else 1076
    box = (0, max(0, y0 - 40), 2048, min(y0 + 300, 1470))
    im = Image.open(path).convert("L")
    crop = ImageOps.autocontrast(im.crop(box), cutoff=1)
    crop = ImageEnhance.Contrast(crop).enhance(1.6).resize(
        ((box[2] - box[0]) * 2, (box[3] - box[1]) * 2), Image.LANCZOS
    )
    zpath = path.with_name(path.stem + "_pricezoom.png")
    crop.save(zpath)
    zres = run_core("ocr", str(zpath), timeout=120)
    zitems = [
        {
            "text": i["text"], "conf": i["conf"],
            "x": i["x"] / 2, "y": box[1] + i["y"] / 2,
            "w": i["w"] / 2, "h": i["h"] / 2,
        }
        for i in zres.get("items", [])
    ]
    zprices_det = parse_buy_panel_size_prices_detailed(zitems)
    # top banner shows the selected SKU price; useful only as a sanity hint
    top_hint = next(
        (i["text"] for i in items if 240 <= i["y"] <= 330 and "¥" in i["text"]),
        None,
    )
    prices, arb = merge_price_passes(prices_det, zprices_det,
                                     top_hint=_top_hint_value(top_hint))
    if audit is not None:
        audit["arbitration"] = arb
    return prices, top_hint


def parse_log_color_map(log_path: Path) -> dict[tuple[int, int], str]:
    """Map (parent_rank, color_index 1-based) -> color label from collector log."""
    out: dict[tuple[int, int], str] = {}
    parent = None
    for line in log_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        m = re.search(r"商品\s+(\d+):", line)
        if m:
            parent = int(m.group(1))
            continue
        m = re.search(r"颜色卡片\s+\d+\s+个，取:\s*(.+)", line)
        if m and parent is not None:
            parts = [p.strip() for p in m.group(1).split(",") if p.strip()]
            for idx, part in enumerate(parts, 1):
                label = re.sub(r"\([^)]*\)\s*$", "", part).strip()
                out[(parent, idx)] = label
    return out


def _color_of_row(r: dict[str, Any]) -> str:
    title = r.get("variant_title") or ""
    return TAIL_SIZE.sub("", title) or (r.get("color") or "")


def offline_recover(
    data_path: Path | None = None,
    shot_dirs: list[Path] | None = None,
    log_paths: list[Path] | None = None,
    rebuild: bool = True,
) -> dict[str, Any]:
    data_path = data_path or DATA / "巴塔哥尼亚_variant_data.json"
    full = json.loads(data_path.read_text(encoding="utf-8"))
    shots = shot_dirs or [
        ROOT / "runs/pat_full_sizes_20261225",
        ROOT / "runs/pat_full_sizes_v2_20261226",
    ]
    logs = log_paths or [
        ROOT / "runs/pat_full_sizes_20261225.log",
        ROOT / "runs/pat_full_sizes_v2_20261226.log",
    ]
    color_map: dict[tuple[int, int], str] = {}
    for lp in logs:
        if lp.exists():
            color_map.update(parse_log_color_map(lp))

    # shot -> (parent_rank, color_label)
    shot_meta: dict[str, tuple[int, str]] = {}
    for sd in shots:
        for f in sorted(glob.glob(str(sd / "*_bp_color_*.png"))):
            if f.endswith("_sizepzoom.png") or f.endswith("_pricezoom.png"):
                continue
            m = VARIANT_PREFIX.search(Path(f).name)
            if not m:
                continue
            parent, idx = int(m.group(1)), int(m.group(2))
            col = color_map.get((parent, idx))
            if col:
                shot_meta[str(Path(f).resolve())] = (parent, col)
    if not shot_meta:
        raise RuntimeError("未从证据截图与日志建立颜色映射")

    by_shot: dict[tuple[int, str], tuple[str, dict[str, float | None]]] = {}
    arbitrations: list[dict[str, Any]] = []
    for shot, (parent, col) in shot_meta.items():
        shot_audit: dict[str, Any] = {}
        prices, _ = ocr_buy_panel_shot(Path(shot), audit=shot_audit)
        if shot_audit.get("arbitration"):
            arbitrations.append({"shot": Path(shot).name,
                                 "color": col, "arbitration": shot_audit["arbitration"]})
        if prices:
            by_shot[(parent, col)] = (shot, prices)

    filled = 0
    details: list[dict[str, Any]] = []
    for r in full.get("skus", []):
        if (r.get("current_price") or {}).get("value") is not None:
            continue
        pr = int(r.get("parent_rank") or 0)
        col = _color_of_row(r)
        size_label = (r.get("size") or "").strip()
        size = canon_size(size_label)
        for (sp, sc), (shot, prices) in by_shot.items():
            if sp != pr or not color_matches(col, sc):
                continue
            val = prices.get(size)
            if val is None:
                continue
            r["current_price"] = {
                "value": val,
                "currency": "CNY",
                "source": f"{PRICE_SOURCE} · 颜色『{sc}』尺码 {size_label or size}",
                "captured_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            }
            r.pop("current_price_note", None)
            r["price_scope_warning"] = False
            ev = r.setdefault("evidence", {})
            if not ev.get("buy_panel_shot"):
                ev["buy_panel_shot"] = shot
            filled += 1
            details.append({"rank": r.get("rank"), "parent": pr, "color": col,
                            "size": size_label or size, "value": val, "shot": Path(shot).name})
            break

    audit_path = ROOT / "runs/pat_price_recovery_audit_20261226.json"
    audit = {
        "at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "shots": len(shot_meta),
        "parsed_shots": len(by_shot),
        "filled": filled,
        "arbitrations": arbitrations,
        "details": details,
    }
    audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    full.setdefault("meta", {})["price_recovery_at"] = audit["at"]
    full["meta"]["price_recovery_note"] = (
        f"修正规格面板双排版 OCR 解析，并从 {len(shot_meta)} 张真实「立即购买」截图离线复核，"
        f"补回 {filled} 条逐尺码独立当前价；每条均绑定原始截图，未估算。"
    )
    data_path.write_text(json.dumps(full, ensure_ascii=False, indent=2), encoding="utf-8")
    built = assemble(data_path, brand="巴塔哥尼亚", live_fallback=False, variant=True) if rebuild else {}
    dashboard = build_dashboard() if rebuild else None
    return {
        "filled": filled,
        "shots": len(shot_meta),
        "parsed_shots": len(by_shot),
        "audit": str(audit_path),
        "built": {k: str(v) for k, v in built.items()},
        "dashboard": str(dashboard) if dashboard else None,
    }


def recover_single_size_hat_prices(data_path: Path | None = None) -> int:
    """Fill OS-only beanie prices from the real sales-sorted series popup shot.

    The 再生聚酯 情侣绒线帽 has a single OS size, so its color card price in the
    series popup IS the exact color×OS SKU price. Values are read by zoom-OCR
    from the saved screenshot; ¥-- stays null.
    """
    data_path = data_path or DATA / "巴塔哥尼亚_variant_data.json"
    shot = ROOT / "runs/pat_hat_collect/popup_sales_010.png"
    if not shot.exists():
        return 0
    im = Image.open(shot).convert("L")
    box = (600, 620, 1500, 1120)
    crop = ImageEnhance.Contrast(ImageOps.autocontrast(im.crop(box))).enhance(1.5).resize(
        ((box[2] - box[0]) * 2, (box[3] - box[1]) * 2), Image.LANCZOS
    )
    zpath = ROOT / "runs/pat_hat_collect/popup_sales_010_cards_zoom.png"
    crop.save(zpath)
    items = run_core("ocr", str(zpath), timeout=120).get("items", [])
    pts = [
        {"text": i["text"], "conf": i["conf"],
         "x": box[0] + i["x"] / 2, "y": box[1] + i["y"] / 2}
        for i in items
    ]
    colors = {"黑色", "紫色", "蓝色", "灰色", "炽热蓝", "深蓝色"}
    found: dict[str, float] = {}
    for c in pts:
        name = c["text"].strip()
        if name not in colors or c["conf"] < 0.5:
            continue
        for p in pts:
            m = PRICE_HEAD.match(p["text"].strip())
            if not m:
                continue
            val = _price_value(m.group(1))
            if val is None or abs(p["x"] - c["x"]) > 45 or not (15 <= p["y"] - c["y"] <= 90):
                continue
            found[name] = val
            break
    full = json.loads(data_path.read_text(encoding="utf-8"))
    filled = 0
    for r in full["skus"]:
        if int(r.get("parent_rank") or 0) != 7 or (r.get("size") or "").upper() != "OS":
            continue
        if (r.get("current_price") or {}).get("value") is not None:
            continue
        col = _color_of_row(r).strip()
        if col not in found:
            continue
        r["current_price"] = {
            "value": found[col],
            "currency": "CNY",
            "source": f"目标电商 App 系列弹窗（销量排序）该颜色卡片展示价；绒线帽仅 OS 均码，颜色卡片价即该颜色×OS 独立 SKU 价（颜色『{col}』）",
            "captured_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        }
        r.pop("current_price_note", None)
        r["price_scope_warning"] = False
        r.setdefault("evidence", {}).setdefault("series_popup_shot", str(shot))
        filled += 1
    if filled:
        data_path.write_text(json.dumps(full, ensure_ascii=False, indent=2), encoding="utf-8")
    return filled


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", type=Path, default=DATA / "巴塔哥尼亚_variant_data.json")
    ap.add_argument("--no-rebuild", action="store_true")
    args = ap.parse_args()
    print(json.dumps(offline_recover(args.data, rebuild=not args.no_rebuild), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
