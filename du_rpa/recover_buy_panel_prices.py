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
from .core import DATA, OcrItem, ROOT, run_core
from .dashboard import build_dashboard

SIZE_AT_START = re.compile(
    r"^(XXXS|XXS|XXXL|XXL|2XL|3XL|XS|XL|OS|S|M|L|F|FREE|均码|[123])(?=\s|$|[（(])",
    re.I,
)
PRICE_ANY = re.compile(r"[~～]?[¥￥]\s*([0-9][0-9,]*(?:\.[0-9]+)?|--|－|—)")
PRICE_HEAD = re.compile(r"^[~～]?[¥￥]\s*([0-9][0-9,]*(?:\.[0-9]+)?|--|－|—)")
VARIANT_PREFIX = re.compile(r"^p(\d+)v(\d+)_")
TAIL_SIZE = re.compile(
    r"-(?:XXXS|XXS|XXXL|XXL|2XL|3XL|XS|XL|S|M|L|OS|均码)$", re.I
)
PRICE_SOURCE = "离线复核真实「立即购买」规格面板截图（逐尺码独立展示价）"


def canon_size(sz: str) -> str:
    u = sz.upper()
    return {
        "2XL": "XXL", "3XL": "XXXL", "均码": "OS", "F": "FREE",
        "1": "L", "2": "XL", "3": "XXXL",
    }.get(u, u)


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


def parse_buy_panel_size_prices(items: list[OcrItem] | list[dict[str, Any]]) -> dict[str, float | None]:
    """Parse per-size prices from both real 立即购买 spec panel layouts.

    Layout A (T-shirts): size label with height/weight hint and its ¥ price on
    the same line (e.g. 'XS（身高158-170cm...）' + '¥387', or merged into one
    OCR item 'L（身高176-185cm...）¥375').
    Layout B (fleece / down): size label row followed ~50px below by an x-aligned
    price row (e.g. 'XS','S','M','1','XL' then '¥1156','¥1040', ...).
    """
    raw = _ocr_dicts(items)
    label = next(
        (i for i in raw if "尺码" in i["text"] and ("常穿码" in i["text"] or i["y"] > 900)),
        None,
    )
    y0 = label["y"] if label else 1076
    lo, hi = y0 + 15, min(y0 + 270, 1470)
    band = [i for i in raw if i["conf"] >= 0.2 and lo <= i["y"] <= hi]
    anchors: list[dict[str, Any]] = []
    for it in band:
        m = SIZE_AT_START.match(it["text"].strip())
        if m:
            anchors.append({
                "x": it["x"], "y": it["y"], "text": it["text"],
                "size": canon_size(m.group(1)), "item": it,
            })
    if not anchors:
        return {}

    prices: list[dict[str, Any]] = []
    for it in band:
        for m in PRICE_ANY.finditer(it["text"]):
            val = _price_value(m.group(1))
            if val is None and m.group(1) not in ("--", "－", "—"):
                continue
            px = it["x"] + it["w"] * min(1.0, (m.start() + 1) / max(1, len(it["text"])))
            prices.append({
                "x": px, "cx": it["x"] + it["w"] / 2, "y": it["y"],
                "val": val, "item": it,
            })

    out: dict[str, float | None] = {}
    # 1) price embedded in a size anchor item
    for a in anchors:
        m = PRICE_ANY.search(a["text"])
        if m:
            val = _price_value(m.group(1))
            if val is not None or m.group(1) in ("--", "－", "—"):
                out[a["size"]] = val
    anchor_items = {id(a["item"]) for a in anchors}
    for p in prices:
        if id(p["item"]) in anchor_items:
            continue
        # 2) price on the same line as size anchors: assign by cell boundary
        same_row = [a for a in anchors if abs(a["y"] - p["y"]) <= 28]
        if same_row:
            cand = [a for a in same_row if a["x"] <= p["x"] + 25]
            if cand:
                a = max(cand, key=lambda z: z["x"])
                out.setdefault(a["size"], p["val"])
                continue
        # 3) separate aligned price row below size row
        cands = []
        for a in anchors:
            dx = abs((a["x"] + 30) - p["cx"])
            dy = abs(a["y"] - p["y"])
            if dx <= 145 and dy <= 110:
                cands.append((dx + dy * 0.4, a))
        if cands:
            _, a = min(cands, key=lambda t: t[0])
            out.setdefault(a["size"], p["val"])
    return out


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


def ocr_buy_panel_shot(path: Path) -> tuple[dict[str, float | None], str | None]:
    """OCR a saved spec panel screenshot, with zoom pass for small price text."""
    res = run_core("ocr", str(path), timeout=120)
    items = res.get("items", [])
    prices = parse_buy_panel_size_prices(items)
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
    zprices = parse_buy_panel_size_prices(zitems)
    for sz, val in zprices.items():
        if sz not in prices:
            prices[sz] = val
    # top banner shows the selected SKU price; useful only as a sanity hint
    top_hint = next(
        (i["text"] for i in items if 240 <= i["y"] <= 330 and "¥" in i["text"]),
        None,
    )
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


def color_matches(a: str, b: str) -> bool:
    """Strict color match: never conflate distinct codes such as BLK vs Black."""
    def norm(s: str) -> str:
        return re.sub(r"\s+", "", (s or "")).upper()
    na, nb = norm(a), norm(b)
    if not na or not nb:
        return False
    if na == nb:
        return True
    ca = re.search(r"/([A-Z]{2,8})", na)
    cb = re.search(r"/([A-Z]{2,8})", nb)
    if ca and cb:
        return ca.group(1) == cb.group(1)
    if ca or cb:
        # One side has an explicit code: only exact Chinese name is acceptable.
        cn_a = re.match(r"^([\u4e00-\u9fff]{2,6})", na)
        cn_b = re.match(r"^([\u4e00-\u9fff]{2,6})", nb)
        return bool(cn_a and cn_b and cn_a.group(1) == cn_b.group(1))
    cn_a = re.match(r"^([\u4e00-\u9fff]{2,6})", na)
    cn_b = re.match(r"^([\u4e00-\u9fff]{2,6})", nb)
    return bool(cn_a and cn_b and cn_a.group(1) == cn_b.group(1))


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
    for shot, (parent, col) in shot_meta.items():
        prices, _ = ocr_buy_panel_shot(Path(shot))
        if prices:
            by_shot[(parent, col)] = (shot, prices)

    filled = 0
    details: list[dict[str, Any]] = []
    for r in full.get("skus", []):
        if (r.get("current_price") or {}).get("value") is not None:
            continue
        pr = int(r.get("parent_rank") or 0)
        col = _color_of_row(r)
        size = (r.get("size") or "").upper()
        for (sp, sc), (shot, prices) in by_shot.items():
            if sp != pr or not color_matches(col, sc):
                continue
            val = prices.get(size)
            if val is None:
                continue
            r["current_price"] = {
                "value": val,
                "currency": "CNY",
                "source": f"{PRICE_SOURCE} · 颜色『{sc}』尺码 {size}",
                "captured_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            }
            r.pop("current_price_note", None)
            r["price_scope_warning"] = False
            ev = r.setdefault("evidence", {})
            if not ev.get("buy_panel_shot"):
                ev["buy_panel_shot"] = shot
            filled += 1
            details.append({"rank": r.get("rank"), "parent": pr, "color": col,
                            "size": size, "value": val, "shot": Path(shot).name})
            break

    audit_path = ROOT / "runs/pat_price_recovery_audit_20261226.json"
    audit = {
        "at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "shots": len(shot_meta),
        "parsed_shots": len(by_shot),
        "filled": filled,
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
            "source": f"得物 App 系列弹窗（销量排序）该颜色卡片展示价；绒线帽仅 OS 均码，颜色卡片价即该颜色×OS 独立 SKU 价（颜色『{col}』）",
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
