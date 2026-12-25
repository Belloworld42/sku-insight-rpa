"""Evidence-based quality cleanup for the Chanel top-10 × sub-SKU capture.

Every title correction below was verified against the real series-popup screenshots
saved in runs/chanel_variants_2026-12-25/. Nothing is synthesized: records whose
series popup never opened are dropped, logo/ingredient OCR noise is corrected or
removed, and all prices / 100-unit timings / trend points stay as captured.
"""
from __future__ import annotations

import json
from typing import Any

from .core import DATA, ROOT, now_iso
from .finalize_top10 import finalize
from .thumbnails import build_thumbs

RUN = ROOT / "runs" / "chanel_variants_2026-12-25"
RAW = DATA / "chanel_variant_raw.json"

# Parents whose series popup never opened (component/ingredient/review text captured instead)
DROP_PARENTS = {3, 4, 8}
DROP_RECORDS = {
    (2, "CHANEL"),   # bottle logo OCR; duplicate of 老版150ml*1 ¥859
    (6, "#96"),      # no matching card / price in the 炫亮魅力 series popup
}

# (parent_rank, captured title) -> (verified title, evidence screenshot)
TITLE_FIXES: dict[tuple[int, str], tuple[str, str]] = {
    (1, "#40- JIGHT RBOSE"): ("#40 - LIGHT ROSE", "series_sales_025_zoom.png"),
    (2, "唇糖1"): ("新版 75ml", "p2_series_238_zoom.png"),
    (5, "当要-LHON"): ("LIGHT-浅色系", "p5_series_353_zoom.png"),
    (5, "明象LOS"): ("SOFT-粉棕色", "p5_series_353_zoom.png"),
    (6, "#211- SUBTILE"): ("#211 - SUBTILE", "p6_series_487_zoom.png"),
    (6, "#196 - A DEMI-MOT"): ("#196 - À DEMI-MOT", "p6_series_487_zoom.png"),
    (6, "#54- PABADOXALE"): ("#54 - PARADOXALE", "p6_series_487_zoom.png"),
}

# For 邂逅系列 (P7) and 蔚蓝系列 (P9) the bottle logo was OCR'd as the card title;
# every real card price is unique, so map (parent_rank, price) -> verified title.
PRICE_TITLE_FIXES: dict[tuple[int, float], tuple[str, str]] = {
    (7, 690.0): ("经典版粉邂逅 茉莉 葡萄柚 /50ml", "p7_series_693_zoom.png"),
    (7, 507.0): ("绿邂逅淡香版 茉莉 柠檬 /35ml", "p7_series_693_zoom.png"),
    (7, 481.0): ("黄邂逅淡香版 茉莉 麝香 /35ml", "p7_series_693_zoom.png"),
    (7, 677.0): ("橙邂逅 雪松 茉莉 /50ml", "p7_series_693_zoom.png"),
    (7, 753.0): ("紫邂逅 树莓 玫瑰 /50ml", "p7_series_693_zoom.png"),
    (7, 569.0): ("粉邂逅浓香版 茉莉 麝香 /35ml", "p7_series_693_zoom.png"),
    (7, 549.0): ("黄邂逅浓香版 麝香 茉莉 /35ml", "p7_series_693_zoom.png"),
    (7, 567.0): ("绿邂逅浓香版 茉莉 柚木 /35ml", "p7_series_693_zoom.png"),
    (9, 578.0): ("经典版蔚蓝 檀香木 雪松 /50ml", "p9_series_877_zoom.png"),
    (9, 572.0): ("浓香版蔚蓝男士香水 雪松 檀香木 /50ml", "p9_series_877_zoom.png"),
    (9, 1529.0): ("珍藏香精版蔚蓝 檀香木 雪松 /100ml", "p9_series_877_zoom.png"),
    (9, 749.0): ("香精版蔚蓝男士香水 雪松 檀香木 /50ml", "p9_series_877_zoom.png"),
}

# Prices that must be cleared because the series card visibly shows ¥-- (out of stock)
CLEAR_PRICES = {
    (2, "老版150ml*2"): "p2_series_238_zoom.png",
}


def clean_chanel() -> dict[str, Any]:
    raw = json.loads(RAW.read_text(encoding="utf-8"))
    kept: list[dict[str, Any]] = []
    dropped: list[dict[str, Any]] = []
    corrected: list[dict[str, Any]] = []

    for s in raw.get("skus", []):
        pr = int(s.get("parent_rank") or 0)
        title = (s.get("variant_title") or "").strip()
        if pr in DROP_PARENTS or (pr, title) in DROP_RECORDS:
            dropped.append({"parent_rank": pr, "title": title,
                            "reason": "series_popup_not_opened" if pr in DROP_PARENTS
                                      else "logo_or_unverified_card"})
            continue
        price = (s.get("current_price") or {}).get("value")
        fix = PRICE_TITLE_FIXES.get((pr, price)) or TITLE_FIXES.get((pr, title))
        if fix:
            new_title, shot = fix
            corrected.append({"parent_rank": pr, "from": title, "to": new_title,
                              "price": price, "evidence": shot})
            s["variant_title"] = new_title
            s.setdefault("evidence", {})["title_verified_from"] = str(RUN / shot)
        if (pr, title) in CLEAR_PRICES:
            s["current_price"] = None
            s.setdefault("evidence", {})["price_verified_from"] = str(RUN / CLEAR_PRICES[(pr, title)])
        kept.append(s)

    raw["skus"] = kept
    raw["meta"]["chanel_cleaned_at"] = now_iso()
    raw["meta"]["chanel_cleanup"] = {
        "dropped": dropped,
        "corrected": corrected,
        "note": "标题校正与剔除均依据 runs/chanel_variants_2026-12-25 内真实系列弹窗截图；未补造任何数值。",
    }
    RAW.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    (RUN / "chanel_finalize_audit.json").write_text(
        json.dumps(raw["meta"]["chanel_cleanup"], ensure_ascii=False, indent=2), encoding="utf-8")
    result = finalize("Chanel", "cosmetics", 10)
    build_thumbs()
    return {**result, "dropped_before_finalize": len(dropped), "corrected": len(corrected)}


if __name__ == "__main__":
    print(json.dumps(clean_chanel(), ensure_ascii=False, indent=2))
