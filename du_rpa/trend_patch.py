"""Apply verified trend-repair results to the Dior dataset and rebuild reports.

Only real digitized chart pixels from targeted live diagnosis are written.
"""
from __future__ import annotations

import json
from pathlib import Path

from .assemble import write_csv
from .core import DATA, ROOT, now_iso
from .dashboard import build_dashboard
from .ui_builder import build_html


def rel(path: str) -> str:
    p = Path(path)
    try:
        return str(p.relative_to(ROOT))
    except ValueError:
        return path


def patch(data_path: Path | None = None, diag_path: Path | None = None) -> dict[str, Path]:
    data_path = data_path or (DATA / "dior_variant_data.json")
    diag_path = diag_path or (ROOT / "runs/trend_diagnose_2026-12-24_5343/diagnosis.json")
    data = json.loads(data_path.read_text(encoding="utf-8"))
    diag = json.loads(diag_path.read_text(encoding="utf-8"))
    items = diag["items"]

    cap_map = {"5": "30ml", "9": "60ml"}
    for rank_str, cap in cap_map.items():
        s = next((x for x in data["skus"] if str(x["rank"]) == rank_str), None)
        state = items[rank_str]["states"]["capacity_filtered"]
        if not s or not state.get("points"):
            continue
        s["price_history"] = state["points"]
        s["price_history_source"] = (
            f"目标电商 App「最近购买」按 {cap} 容量筛选后的「90天」价格趋势折线"
            f"（{now_iso()} 实机复测数字化，按坐标轴线性校准，误差约 ±1~3 元）"
        )
        s["chart_calibration"] = {
            "y_axis": state.get("y_axis"),
            "x_axis": state.get("x_axis"),
            "dropped_y_ticks": state.get("dropped_y_ticks"),
        }
        if state.get("avg_transaction_price") is not None:
            s["avg_transaction_price"] = state["avg_transaction_price"]
        if state.get("want_count") is not None:
            s["want_count"] = state["want_count"]
        ev = s.setdefault("evidence", {})
        ev["chart_shot"] = rel(state["shot"])
        ev["sheet_open_chart_shot"] = rel(items[rank_str]["states"]["sheet_open"]["shot"])
        ev["diagnosis_run"] = rel(str(diag_path.parent))
        s["filter_applied"] = True
        s["price_history_note"] = (
            f"已补采：按 {cap} 容量筛选后的真实 90 天折线（{len(state['points'])} 点）。"
            "原采集因容量筛选未命中导致购买记录弹层被拖滚动、折线滚出可视区，并非 App 无数据。"
        )
        s.pop("timeline_scope_note", None)
        print(f"补回 #{rank_str} {cap}: {len(state['points'])} 点, "
              f"¥{min(p['price'] for p in state['points'])}–¥{max(p['price'] for p in state['points'])}, "
              f"均价 {state.get('avg_transaction_price')}")

    # Rank 7: shade-specific chart genuinely has no line; document precisely.
    s7 = next((x for x in data["skus"] if str(x.get("rank")) == "7"), None)
    if s7:
        s7["price_history"] = []
        s7["price_history_source"] = None
        s7["price_history_note"] = (
            "该色号（#009 玫瑰豆沙）在「最近购买」按色号筛选后的 90 天价格趋势图未绘制青色折线，"
            "且『最低出价/想要人数』为空，属目标电商 App 侧无足够成交数据；"
            "未筛选时的全色号混合折线口径不同，未用于替代（不估算）。"
        )
        ev7 = s7.setdefault("evidence", {})
        ev7["shade_filtered_chart_shot"] = ev7.get("chart_shot")
        ev7["unfiltered_chart_shot"] = rel(items["7"]["states"]["sheet_open"]["shot"])
        ev7["diagnosis_run"] = rel(str(diag_path.parent))

    meta = data.setdefault("meta", {})
    meta["trend_diagnosis_at"] = now_iso()
    meta["trend_diagnosis"] = (
        "对 3 条无走势记录做了实机复测：#5/#9 为 RPA 容量筛选与滚动缺陷，"
        "按 30ml/60ml 筛选后取得真实 90 天折线各 29 点并补回；"
        "#7 按 #009 色号筛选后 App 确无折线，保持未获取，不用混合口径替代。"
    )
    runs = meta.setdefault("evidence_runs", [])
    for r in ("runs/trend_diagnose_2026-12-24_5343", "runs/trend_diagnose_2026-12-24_5298"):
        if r not in runs:
            runs.append(r)

    data_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    csv_path = write_csv(data, DATA / "dior_variant_data.csv")
    html_path = build_html(data, ROOT / "dior_variant_data_report.html")
    build_dashboard()
    return {"json": data_path, "csv": csv_path, "html": html_path, "dashboard": ROOT / "index.html"}


if __name__ == "__main__":
    print(json.dumps({k: str(v) for k, v in patch().items()}, ensure_ascii=False, indent=2))
