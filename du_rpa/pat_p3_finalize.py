"""Apply the verified 黑色/Black-M patch to 巴塔哥尼亚 data and rebuild all reports."""
from __future__ import annotations

import json
from pathlib import Path

from .assemble import assemble
from .core import DATA, ROOT, now_iso
from .dashboard import build_dashboard

PATCH_DIR = ROOT / "runs" / "巴塔哥尼亚_p3_size_patch_20261224_1241"
SALES_NOTE = (
    "目标 App 服装系列弹窗细分卡片仅展示颜色/花样与价格，不显示『x人付款』数值；"
    "按『销量』排序后的第 1 张卡片即为该系列细分销量第 1 名（不估算销量数字）。"
)


def main() -> None:
    res = json.loads((PATCH_DIR / "p3_result.json").read_text(encoding="utf-8"))
    raw_path = DATA / "巴塔哥尼亚_variant_raw.json"
    raw = json.loads(raw_path.read_text(encoding="utf-8"))
    chart = res["chart"]
    tl = res["timeline"]
    p3 = next(s for s in raw["skus"] if s["rank"] == 3)
    p3.update({
        "variant_title": res["variant_title"],
        "color": "黑色",
        "size": res["size"],
        "spec_color": "黑色/Black",
        "available_sizes": ["XS", "S", "M", "L", "XL", "XXL", "XXXL"],
        "filter_applied": True,
        "current_price": {
            "value": 376.0, "currency": "CNY",
            "source": "目标电商 App 系列弹窗「黑色/Black」细分卡片展示价 ¥376（同色各尺码通常同价；详情页默认展示 ¥489、发售价 ¥499）",
            "captured_at": now_iso(),
        },
        "avg_transaction_price": chart["avg_transaction_price"],
        "want_count": chart["want_count"],
        "sell_100_time": tl["sell_100_time"],
        "timeline_explicit_100_note": tl["explicit_100_note"],
        "timeline_tail": tl["tail_record"],
        "timeline_samples": tl["samples"],
        "price_history": chart["points"],
        "price_history_source": "目标电商 App「最近购买」按『黑色/Black-M』筛选后的价格趋势折线（按坐标轴刻度数字化，误差约 ±1~3 元）",
        "chart_calibration": chart["calibration"],
        "evidence": {
            "color_shot": str(PATCH_DIR / "sheet_top_019.png"),
            "chip_shot": str(PATCH_DIR / "chip_shot_020.png"),
            "chart_shot": chart["chart_shot"],
            "timeline_tail_shot": tl["tail_shot"],
            "series_popup_shot": p3["evidence"]["series_popup_shot"],
        },
        "size_selection_note": (
            "目标 App 该商品购买记录 chips 按尺码字母序（XS→XXXL）展示，非热卖排序；"
            "按『最近购买』前 100 条真实成交统计黑色/Black 各尺码出现频次："
            "M 26 次最多（XL 18、S 16、L 16、XS 2），据此选定热卖尺码 M。"
        ),
        "variant_sales_note": SALES_NOTE,
        "captured_at": now_iso(),
    })
    p3.pop("filter_scope_note", None)
    p3["error"] = None

    for s in raw["skus"]:
        s["variant_sales_note"] = SALES_NOTE
    meta = raw["meta"]
    meta["data_quality_note"] = (
        "服装类实测：目标 App「巴塔哥尼亚」销量前 10 网格中 7 个为该品牌有效商品（另 3 个为多款可选/榜单推广位），"
        "已成功采集其中 6 个商品的细分 SKU，全部精确到颜色×尺码（含 #3 复古Logo长袖T恤 黑色/Black-M）；"
        "其余 1 个（绒线帽）款式弹窗未能自动解析，未填充估算值。已加入品牌与母商品双重校验，防止串品。"
        "服装系列弹窗不展示细分销量数字，细分销量列如实标注 App 无数值并给出系列销量排序位次。"
    )
    meta["ranking"] = (
        "目标 App 品牌搜索「销量」排序前 10 个商品，每个取系列销量排序第 1 的颜色/花样，"
        "再取该颜色热卖尺码第 1 名（尺码热卖按 App chips 顺序或真实成交频次判定）"
    )
    ev_runs = meta.setdefault("evidence_runs", [])
    if str(PATCH_DIR.relative_to(ROOT)) not in ev_runs:
        ev_runs.append(str(PATCH_DIR.relative_to(ROOT)))
    raw_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")

    out = assemble(raw_path=raw_path, brand="巴塔哥尼亚")
    print("assembled:", {k: str(v) for k, v in out.items()})
    print("dashboard:", build_dashboard())
    for s in raw["skus"]:
        print(" ", s["rank"], s["variant_title"], "size=", s["size"],
              "100=", (s["sell_100_time"] or {}).get("value"), (s["sell_100_time"] or {}).get("unit"),
              "pts=", len(s["price_history"] or []))


if __name__ == "__main__":
    main()
