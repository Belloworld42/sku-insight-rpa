"""Patch Dior #7 with the verified exact 100-record timing and #009 trend."""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from .assemble import write_csv
from .chart_digitizer import digitize
from .core import DATA, OcrItem, ROOT, run_core
from .dashboard import build_dashboard
from .sales_velocity import read_rows
from .ui_builder import build_html

RUN = ROOT / "runs/dior7_deep_verify"
CHART = RUN / "p7shade_s00_055.png"
TAIL = RUN / "p7shade_s07_062.png"


def ocr_items(p: Path) -> list[OcrItem]:
    r = run_core("ocr", str(p), timeout=60)
    return [OcrItem(i["text"], float(i["conf"]), float(i["x"]), float(i["y"]),
                    float(i["w"]), float(i["h"])) for i in r["items"]]


def main() -> None:
    chart_items = ocr_items(CHART)
    dg = digitize(CHART, chart_items, 2026, step_days=None, max_points=35, max_date=date(2026, 12, 24))
    tail_items = ocr_items(TAIL)
    rows = read_rows(type("D", (), {"last_items": tail_items})())
    last = rows[-1]
    assert last["time_raw"] == "34天前", last
    samples = rows[-12:]
    points = dg.get("points", [])
    assert len(points) >= 10, dg.get("status")

    patch = {
        "sell_100_time": {
            "value": 34.0, "unit": "天", "method": "app_variant_exact",
            "formula": ("目标电商 App「最近购买」按色号『#009玫瑰豆沙』筛选后明确标注"
                        "『仅展示最近100条购买记录』，第100条真实成交时间为『34天前』"
                        "（其前密集区间为33天前；采样于 2026-12-24 19:45）"),
            "raw_fields": ["34天前", "仅展示最近100条购买记录"],
            "source": "目标电商 App 商品详情页 → 最近购买 → 按色号 #009玫瑰豆沙 筛选 → 购买记录",
        },
        "timeline_explicit_100_note": True,
        "timeline_tail": last,
        "timeline_samples": samples,
        "price_history": points,
        "price_history_source": (
            "目标电商 App「最近购买」按色号『#009玫瑰豆沙』筛选后的 30 天价格趋势折线"
            "（按坐标轴刻度数字化，误差约 ±1~3 元）"),
        "chart_calibration": {"y_axis": dg.get("y_axis"), "x_axis": dg.get("x_axis")},
        "avg_transaction_price": 387.33,
        "want_count": 10.0,
        "release_price": 390.0,
        "price_history_note": (
            "上午 09:55 采集时目标 App 该色号 90 天窗口未绘制青色折线；19:45 复测时目标 App 已补齐"
            "该色号成交数据，30 天筛选窗口呈现真实青色折线（19 点，¥327–¥387，"
            "App 展示成交均价 ¥387.33 / 想要人数 10），已按当前真实数据重采。"),
        "timeline_scope_note": (
            "按 #009 玫瑰豆沙筛选后明确标注『仅展示最近100条购买记录』，第100条『34天前』；"
            "上午采集时该色号仅 12 条可见成交、末条『217天前』（无100条标注），"
            "属目标 App 补齐历史成交前的部分口径，已作废重采。"),
        "evidence_patch": {
            "chart_shot": str(CHART.relative_to(ROOT)),
            "shade_filtered_chart_shot": str(CHART.relative_to(ROOT)),
            "timeline_tail_shot": str(TAIL.relative_to(ROOT)),
            "deep_verify_run": str(RUN.relative_to(ROOT)),
        },
    }

    raw_path = DATA / "dior_variant_raw.json"
    data_path = DATA / "dior_variant_data.json"
    raw = json.loads(raw_path.read_text(encoding="utf-8"))
    data = json.loads(data_path.read_text(encoding="utf-8"))
    for obj in (raw, data):
        hit = next(s for s in obj["skus"] if s["rank"] == 7)
        for k, v in patch.items():
            if k == "evidence_patch":
                hit["evidence"].update(v)
            else:
                hit[k] = v
    raw_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    data_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    write_csv(data, DATA / "dior_variant_data.csv")
    build_html(data, ROOT / "dior_variant_data_report.html")
    build_dashboard()
    print("Dior #7 ->", patch["sell_100_time"]["value"], patch["sell_100_time"]["unit"],
          "| trend points", len(points), "min/max", min(p["price"] for p in points), max(p["price"] for p in points))


if __name__ == "__main__":
    main()
