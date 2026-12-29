"""Crop genuine variant-level product thumbnails from real target app series-popup screenshots."""
from __future__ import annotations

import base64
import io
import json
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from .core import DATA, ROOT


def _popup_bottom(im: Image.Image) -> int:
    """Detect the bottom edge of the white series popup along the center column."""
    rgb = im.convert("RGB")
    x = im.width // 2
    bottom = 0
    for y in range(280, min(im.height, 1450)):
        r, g, b = rgb.getpixel((x, y))
        if r > 240 and g > 240 and b > 240:
            bottom = y
    return bottom


def _detect_thumb_y(im: Image.Image, x0: int, x1: int, row: int) -> tuple[int, int]:
    """Find the first wide non-white pixel band in a card column (the product photo)."""
    px = im.load()
    y_lo = 495 + row * 210
    y_hi = min(im.height - 10, 960 + row * 210)
    width = max(1, x1 - x0)
    mask = []
    for y in range(y_lo, y_hi):
        cnt = sum(1 for x in range(x0, x1) if min(px[x, y]) < 225)
        mask.append(cnt / width > 0.04)
    bands: list[tuple[int, int]] = []
    start = None
    for i, v in enumerate(mask):
        if v and start is None:
            start = i + y_lo
        if not v and start is not None:
            bands.append((start, i + y_lo))
            start = None
    if start is not None:
        bands.append((start, y_hi))
    wide = [b for b in bands if b[1] - b[0] >= 55]
    if wide:
        a, b = wide[0]
        return max(0, a - 14), min(im.height, b + 14)
    return 605 + row * 210, 735 + row * 210


def crop_thumb(shot: Path, category: str, card: dict[str, Any]) -> Image.Image:
    """Crop the top variant card's genuine product photo from the series popup."""
    im = Image.open(shot).convert("RGB")
    col = int(card.get("col") or 0)
    row = int(card.get("row") or 0)
    step = 208 if category == "apparel" else 205
    x0 = 635 + col * step
    x1 = x0 + 170
    name_y = card.get("name_y")
    if isinstance(name_y, (int, float)) and 650 <= name_y <= 1360:
        # Scanned series cards record the exact OCR y of the shade/color label;
        # the product photo sits ~120..20 px above it regardless of scroll offset.
        y0, y1 = int(name_y - 128), int(name_y - 18)
    else:
        y0, y1 = _detect_thumb_y(im, x0, x1, row)

    x0 = max(0, min(x0, im.width - 10))
    x1 = max(x0 + 10, min(x1, im.width))
    y0 = max(0, min(y0, im.height - 10))
    y1 = max(y0 + 10, min(y1, im.height))
    return im.crop((int(x0), int(y0), int(x1), int(y1)))


def build_thumbs(out_dir: Path | None = None, contact_sheet: Path | None = None) -> dict[str, list[dict[str, str]]]:
    """Create thumbnail JPEGs for all datasets and return {brand: [{rank, path, src}]}."""
    out_dir = out_dir or (DATA / "thumbs")
    out_dir.mkdir(parents=True, exist_ok=True)
    result: dict[str, list[dict[str, str]]] = {}
    sheet_items: list[tuple[str, str, Image.Image]] = []

    for fp in sorted(DATA.glob("*_variant_data.json")):
        data = json.loads(fp.read_text(encoding="utf-8"))
        brand = (data.get("meta") or {}).get("brand") or fp.stem.replace("_variant_data", "")
        category = (data.get("meta") or {}).get("category") or ("apparel" if "巴塔哥尼亚" in brand else "cosmetics")
        items: list[dict[str, str]] = []
        for s in data.get("skus", []):
            ev = s.get("evidence") or {}
            shot_rel = ev.get("series_popup_shot")
            if not shot_rel:
                continue
            shot = Path(shot_rel)
            if not shot.is_absolute():
                shot = ROOT / shot
            if not shot.exists():
                continue
            card = ev.get("series_card") or {}
            if not card:
                sj = shot.parent / f"p{s.get('parent_rank')}_series.json"
                if not sj.exists():
                    continue
                sj_data = json.loads(sj.read_text(encoding="utf-8"))
                cards = sj_data.get("cards") or []
                if not cards:
                    continue
                idx = max(0, min(len(cards) - 1, int(s.get("variant_rank_in_series") or 1) - 1))
                card = cards[idx]
            crop = crop_thumb(shot, category, card)
            rel_path = out_dir / f"{brand}_{s['rank']}.jpg"
            crop.save(rel_path, format="JPEG", quality=88, optimize=True)
            buf = io.BytesIO()
            crop.save(buf, format="JPEG", quality=85, optimize=True)
            src = "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
            items.append({"rank": str(s["rank"]), "path": str(rel_path.relative_to(ROOT)),
                          "source": shot_rel, "src": src})
            sheet_items.append((f"{brand} #{s['rank']}", str(s.get("variant_title") or ""), crop))
        result[brand] = items

    if contact_sheet:
        cell_w, cell_h = 190, 225
        cols = 8
        rows = (len(sheet_items) + cols - 1) // cols
        sheet = Image.new("RGB", (cols * cell_w, rows * cell_h), "#f5f6f8")
        draw = ImageDraw.Draw(sheet)
        for i, (label, title, crop) in enumerate(sheet_items):
            x, y = (i % cols) * cell_w, (i // cols) * cell_h
            im = crop.copy()
            im.thumbnail((170, 170), Image.LANCZOS)
            sheet.paste(im, (x + 10, y + 8))
            draw.text((x + 10, y + 182), label, fill="#1b2230")
            draw.text((x + 10, y + 200), title[:20], fill="#6b7688")
        sheet.save(contact_sheet, format="JPEG", quality=88)
    return result


if __name__ == "__main__":
    r = build_thumbs(contact_sheet=ROOT / "runs" / "thumb_contact_sheet.jpg")
    for k, v in r.items():
        print(k, len(v), [x["path"] for x in v])
