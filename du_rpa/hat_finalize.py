"""Append the verified beanie variant (#7) to 巴塔哥尼亚 data and rebuild all reports."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .assemble import assemble
from .core import DATA, ROOT, now_iso, run_core
from .dashboard import build_dashboard

HAT_DIR = ROOT / "runs" / "pat_hat_collect"
SALES_NOTE = (
    "目标 App「请选择不同款式」弹窗按『销量』排序后，细分颜色卡片直接展示『x人付款』数值；"
    "本项取销量排序第 1 张卡片（黑色 ¥195，4000+人付款）。"
)


def main() -> None:
    res = json.loads((HAT_DIR / "hat_result.json").read_text(encoding="utf-8"))
    popup_shot = HAT_DIR / "popup_sales_010.png"
    ocr = run_core("ocr", str(popup_shot), timeout=60)
    texts = [i["text"] for i in ocr["items"]]
    m = next((re.search(r"([0-9]+(?:\.[0-9]+)?)\s*(万)?\+?\s*人付款", t) for t in texts if "人付款" in t), None)
    if not m:
        raise RuntimeError("款式弹窗未识别到细分销量")
    sales_label = m.group(0)
    mult = 10000 if m.group(2) else 1
    sales_count = int(float(m.group(1)) * mult)
    print("VERIFIED SALES:", sales_label, sales_count, flush=True)

    raw_path = DATA / "巴塔哥尼亚_variant_raw.json"
    raw = json.loads(raw_path.read_text(encoding="utf-8"))
    if any(s.get("rank") == 7 or s.get("hat") for s in raw["skus"]):
        print("已存在绒线帽条目，跳过追加")
    else:
        sku = {
            "rank": 7,
            "parent_rank": 7,
            "parent_title": res["parent_title"],
            "parent_sales_label_raw": res["parent_sales_label_raw"],
            "parent_price": res["parent_price"],
            "grid_rank": res["grid_rank"],
            "category": "apparel",
            "hat": True,
            "gender": "男女同款",
            "color": res["color"],
            "size": "OS",
            "variant_title": res["variant_title"],
            "variant_code": None,
            "variant_rank_in_series": 1,
            "variant_sales_label_raw": sales_label,
            "variant_sales_count": sales_count,
            "variant_sales_note": SALES_NOTE,
            "purchase_records_label_raw": res["purchase_records_label_raw"],
            "filter_applied": True,
            "current_price": {
                "value": res["current_price"], "currency": "CNY",
                "source": "目标电商 App「请选择不同款式」弹窗按销量排序第 1 张卡片展示价（黑色 ¥195）",
                "captured_at": now_iso(),
            },
            "avg_transaction_price": res["avg_transaction_price"],
            "want_count": res["want_count"],
            "sell_100_time": res["sell_100_time"],
            "timeline_explicit_100_note": res["timeline_explicit_100_note"],
            "timeline_tail": res["timeline_tail"],
            "timeline_samples": res["timeline_samples"],
            "price_history": res["price_history"],
            "price_history_source": "目标电商 App「最近购买」按『黑色-OS』筛选后的 90 天价格趋势折线（按坐标轴刻度数字化，误差约 ±1~3 元）",
            "chart_calibration": res["chart_calibration"],
            "evidence": res["evidence"],
            "size_selection_note": "该商品为针织帽均码，规格 chips 为『颜色-OS』，无尺码细分。",
            "captured_at": now_iso(),
        }
        raw["skus"].append(sku)

    meta = raw["meta"]
    meta["data_quality_note"] = (
        "服装类实测：目标 App「巴塔哥尼亚」销量前 10 网格中 7 个为该品牌有效商品（另 3 个为多款可选/榜单推广位），"
        "7 个全部采集完成：#1~#6 为颜色×尺码服装，#7 为「再生聚酯 情侣绒线帽」颜色-OS 均码"
        "（款式弹窗入口与其他服装不同，已单独适配；该弹窗按销量排序后显示『x人付款』细分销量 4000+人付款）。"
        "已加入品牌与母商品双重校验，防止串品；前 6 条服装弹窗不展示细分销量数字，如实标注并给出系列销量排序位次。"
    )
    meta["ranking"] = (
        "目标 App 品牌搜索「销量」排序前 10 个商品中的有效品牌商品，每个取系列/款式销量排序第 1 的细分 SKU；"
        "服装精确到颜色×尺码，绒线帽等均码商品精确到颜色-OS。"
    )
    ev_runs = meta.setdefault("evidence_runs", [])
    if "runs/pat_hat_collect" not in ev_runs:
        ev_runs.append("runs/pat_hat_collect")

    # Thumbnail builder expects p<parent_rank>_series.json beside series_popup_shot
    cards = json.loads((HAT_DIR / "popup_cards.json").read_text(encoding="utf-8"))
    cards[0]["name"] = "黑色"
    (HAT_DIR / "p7_series.json").write_text(json.dumps({"cards": cards}, ensure_ascii=False, indent=2), encoding="utf-8")

    raw_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    out = assemble(raw_path=raw_path, brand="巴塔哥尼亚")
    print("assembled:", {k: str(v) for k, v in out.items()})
    print("dashboard:", build_dashboard())
    for s in raw["skus"]:
        print(" ", s["rank"], s["variant_title"], "sales=", s.get("variant_sales_label_raw"),
              "100=", (s["sell_100_time"] or {}).get("value"), (s["sell_100_time"] or {}).get("unit"),
              "pts=", len(s["price_history"] or []))


if __name__ == "__main__":
    main()
