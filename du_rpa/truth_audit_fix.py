"""Apply the evidence-backed data truth audit to the converged SKU JSON files.

Every change below is tied to a saved real screenshot / note produced by qa's
row-by-row audit (2026-12-26). Only fields with explicit evidence are changed;
unverifiable values remain null and get an explanatory note.
"""
from __future__ import annotations

import argparse
import json
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
RUNS = ROOT / "runs"

# Chanel 22–30: sheet stayed on "全部" (mixed color codes); 7-day reference
# sell_100_time is also mixed and must be cleared.
CHANEL_CODES = {22: "#211", 23: "#209", 24: "#196", 25: "#212",
                26: "#206", 27: "#176", 28: "#99", 29: "#152", 30: "#54"}


def _note(rank: int, code: str) -> str:
    return (f"弹层停在『全部』，全色号混合口径，未命中{code}细分，"
            "已清空近90天走势与7天参考耗时")


CHANEL_CLEAR = {k: _note(k, v) for k, v in CHANEL_CODES.items()}

# Dior: evidence-backed discrimination between mixed-scope timings,
# mis-paired screenshots and genuinely filtered 90-day charts.
DIOR_CLEAR_HISTORY = {
    40: "复采截图错配至花漾甜心正装，非20ml滚珠细分，走势已清空",
    44: "复采截图错配至VERSACE商品，非漫舞花漾甜心细分，走势已清空",
    59: "复采截图错配至花漾甜心，非#880唇蜜细分，走势已清空",
    82: "复采截图错配至花漾甜心礼盒，非旷野小样CxIWOL细分，走势已清空",
    83: "复采截图错配至花漾甜心礼盒，非10ml*5细分，走势已清空",
    85: "弹层停在『全部』且记录全为10ml单支，非10ml*8，混合口径走势已清空",
}
DIOR_CLEAR_TIME_KEEP_HISTORY = {
    39: "复采显式90天且30ml细分命中，走势保留；原10小时为全容量混合口径已清空",
    74: "复采显式90天且60ml细分命中，走势保留；原14小时为全容量混合口径已清空",
}
DIOR_KEEP_HISTORY = {
    41: "复采显式90天且50ml高亮、购买记录全为50ml，确为细分筛选，保留",
    79: "单规格商品旷野之粹50ml，购买记录全为50ml，等价细分筛选，保留",
}

# Patagonia beanie: charts hit the exact color×OS chip but the x-axis is a
# 30-day window (11.28–12.25), so the 90-day hard gate rejects them.
PAT_CLEAR_HISTORY = {
    120: "细分命中但截图为30天窗口且filter_applied未同步，按90天硬门禁清空，待复采",
    121: "细分命中但截图为30天窗口且filter_applied未同步，按90天硬门禁清空，待复采",
}
PAT_XXS_NOTE = ("走势实为深自然拼羽灰/DNPG XXS 细分（芯片高亮、购买记录全为该细分，"
                "span84天校准）；本条补标XXS尺码，不得冒充全尺码")

# Patagonia rank35–39 ("黑色/Black") and 40–44 ("黑色/BLK") had their
# current_price mapped in a cycle with 59–63 ("黑色BLK") in the earlier
# offline recovery audit. Corrected from the real spec-panel zoom shots.
PAT_PRICE_FIXES: dict[int, tuple[float, str]] = {
    35: (1063.0, "p2v2_bp_color_515_pricezoom.png"),
    36: (1246.0, "p2v2_bp_color_515_pricezoom.png"),
    37: (1284.0, "p2v4_bp_color_551_pricezoom.png"),
    38: (1224.0, "p2v2_bp_color_515_pricezoom.png"),
    39: (1259.0, "p2v2_bp_color_515_pricezoom.png"),
    40: (1057.0, "p2v7_bp_color_710_pricezoom.png"),
    41: (1369.0, "p2v7_bp_color_710_pricezoom.png"),
    42: (1322.0, "p2v7_bp_color_710_pricezoom.png"),
    43: (1250.0, "p2v7_bp_color_710_pricezoom.png"),
    44: (1393.0, "p2v7_bp_color_710_pricezoom.png"),
}
PAT_AUDIT_SHOTS = {
    35: "p2v2_bp_color_515.png", 36: "p2v2_bp_color_515.png",
    37: "p2v4_bp_color_551.png", 38: "p2v2_bp_color_515.png",
    39: "p2v2_bp_color_515.png",
    40: "p2v7_bp_color_710.png", 41: "p2v7_bp_color_710.png",
    42: "p2v7_bp_color_710.png", 43: "p2v7_bp_color_710.png",
    44: "p2v7_bp_color_710.png",
}
PAT_117_NOTE = ("系列弹窗『深蓝色』显示¥--（缺货），无该细分真实当前价；"
                "detail_007.png 的¥195及成交均价¥182.81/发售价¥434为全规格值禁回填。"
                "beanie_v6_chart_070.png/grid8_p7v2_tl07_1100.png 为『全部』混合口径，"
                "走势与耗时已清空，保持未获取")


def _clear_history(r: dict[str, Any], note: str) -> None:
    r["price_history"] = []
    r["filter_applied"] = False
    r["price_history_note"] = note
    r["evidence_scope_warning"] = True
    r["price_history_source"] = None
    r["timeline_scope_note"] = note


def apply_fixes(brand: str) -> list[dict[str, Any]]:
    path = DATA / f"{brand}_variant_data.json"
    d = json.loads(path.read_text(encoding="utf-8"))
    by_rank = {r["rank"]: r for r in d["skus"]}
    changes: list[dict[str, Any]] = []

    def log(rank: int, fields: list[str], reason: str) -> None:
        changes.append({"brand": brand, "rank": rank, "fields": fields, "reason": reason})

    if brand == "Chanel":
        for rank, note in CHANEL_CLEAR.items():
            r = by_rank[rank]
            _clear_history(r, note)
            r["sell_100_time"] = None
            log(rank, ["price_history", "sell_100_time", "filter_applied",
                       "price_history_note", "evidence_scope_warning"], note)

    elif brand == "Dior":
        for rank, note in DIOR_CLEAR_HISTORY.items():
            _clear_history(by_rank[rank], note)
            log(rank, ["price_history", "filter_applied", "price_history_note"], note)
        for rank, note in DIOR_CLEAR_TIME_KEEP_HISTORY.items():
            r = by_rank[rank]
            r["sell_100_time"] = None
            r["filter_applied"] = True
            r["price_history_note"] = note
            r["timeline_scope_note"] = note
            log(rank, ["sell_100_time", "filter_applied", "price_history_note"], note)
        for rank, note in DIOR_KEEP_HISTORY.items():
            r = by_rank[rank]
            r["filter_applied"] = True
            r["price_history_note"] = note
            log(rank, ["filter_applied", "price_history_note"], note)

    elif brand == "巴塔哥尼亚":
        for rank, note in PAT_CLEAR_HISTORY.items():
            _clear_history(by_rank[rank], note)
            log(rank, ["price_history", "filter_applied", "price_history_note"], note)
        r135 = by_rank[135]
        r135["size"] = "XXS"
        r135["variant_title"] = "深自然拼羽灰/DNPG XXS"
        r135["filter_applied"] = True
        r135["price_history_note"] = PAT_XXS_NOTE
        r135["timeline_scope_note"] = PAT_XXS_NOTE
        log(135, ["size", "variant_title", "filter_applied", "price_history_note"], PAT_XXS_NOTE)
        for rank, (val, shot) in PAT_PRICE_FIXES.items():
            r = by_rank[rank]
            cp = r.get("current_price") or {}
            old = cp.get("value")
            color = "黑色/Black" if rank <= 39 else "黑色/BLK"
            cp["value"] = val
            cp["source"] = (
                f"离线复核真实「立即购买」规格面板截图（逐尺码独立展示价） · "
                f"颜色『{color}』尺码 {r.get('size')} · {shot}"
            )
            r["current_price"] = cp
            log(rank, ["current_price.value", "current_price.source"],
                f"纠正串品套价 {old} → {val}，依据 {shot}")
        r117 = by_rank[117]
        r117["current_price_note"] = PAT_117_NOTE
        r117["price_scope_warning"] = True
        log(117, ["current_price_note", "price_scope_warning"], PAT_117_NOTE)

    else:
        return changes

    d["meta"]["truth_audit_fix_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    path.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    return changes


def fix_price_recovery_audit() -> None:
    p = RUNS / "pat_price_recovery_audit_20261226.json"
    if not p.exists():
        return
    a = json.loads(p.read_text(encoding="utf-8"))
    for item in a.get("details", []):
        rank = item.get("rank")
        if rank in PAT_PRICE_FIXES:
            item["value"], item["shot"] = PAT_PRICE_FIXES[rank][0], PAT_AUDIT_SHOTS[rank]
        elif rank in (59, 60, 61, 62, 63):
            item["shot"] = "p2v6_bp_color_590.png"
    a["corrected_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    a["correction_note"] = "修正 rank35–39 与 rank40–44 的规格面板截图循环错配"
    p.write_text(json.dumps(a, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-audit-file", action="store_true")
    args = ap.parse_args()
    stamp = datetime.now().strftime("%Y%m%d")
    all_changes: list[dict[str, Any]] = []
    for brand in ("Dior", "Chanel", "巴塔哥尼亚"):
        src = DATA / f"{brand}_variant_data.json"
        bak = RUNS / f"{brand}_variant_data.before_truth_audit_{stamp}.json"
        if not bak.exists():
            shutil.copy2(src, bak)
        all_changes.extend(apply_fixes(brand))
    fix_price_recovery_audit()
    audit = RUNS / f"truth_audit_fix_{stamp}.json"
    audit.write_text(json.dumps({"at": datetime.now().astimezone().isoformat(),
                                 "count": len(all_changes), "changes": all_changes},
                                ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"applied {len(all_changes)} evidence-backed fixes; audit={audit}")
    if not args.no_audit_file:
        from .assemble import assemble
        from .dashboard import build_dashboard
        from .publish_builder import build_publish_html
        for brand in ("Dior", "Chanel", "巴塔哥尼亚"):
            print("assemble", brand, assemble(DATA / f"{brand}_variant_data.json",
                                              brand=brand, live_fallback=False, variant=True))
        print("dashboard", build_dashboard())
        print("publish", build_publish_html(ROOT / "index.html",
                                            ROOT / "publish_site" / "index.html"))


if __name__ == "__main__":
    main()
