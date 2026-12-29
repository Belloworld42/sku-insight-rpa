"""Extract genuine App '购买记录（N万+）' labels and expose them with exact scope."""
from __future__ import annotations

import json
import re
from pathlib import Path

from .assemble import write_csv
from .core import DATA, ROOT, run_core
from .dashboard import build_dashboard
from .ui_builder import build_html

RE_PURCHASE = re.compile(r"购买记录\s*[（(]\s*([0-9.]+[万wW]?\+?|[0-9,]+)\s*[）)]")

APPAREL_SALES_NOTE = (
    "目标 App 服装系列弹窗细分卡片仅展示颜色/花样与价格，不显示『x人付款』销量数值；"
    "按『销量』排序后的第 1 张卡片即该系列细分销量第 1 名。"
    "商品页『购买记录（N万+）』为全颜色/全尺码累计记录条数，见『购买记录总数』字段，不冒充细分销量。"
)
PURCHASE_NOTE = (
    "目标 App『购买记录（N万+）』为该商品页全部颜色/尺码累计购买记录条数；"
    "实机验证选中具体颜色×尺码后数字不变（#3 黑色/Black-M 筛选前后均为 4.3万+），"
    "故不能作为细分 SKU 销量，仅作该商品热度参考。"
)


def extract_records_label(ev: dict) -> tuple[str | None, str | None]:
    """Read the '购买记录（...）' label from genuine chart/sheet screenshots."""
    for key in ("chart_shot", "chip_shot", "color_shot", "timeline_tail_shot"):
        shot = ev.get(key)
        if not shot:
            continue
        path = Path(shot)
        if not path.exists():
            path = ROOT / shot
        if not path.exists():
            continue
        res = run_core("ocr", str(path), timeout=60)
        for item in res.get("items", []):
            m = RE_PURCHASE.search(item["text"])
            if m:
                return m.group(1), key
    return None, None


def main() -> None:
    for brand in ("巴塔哥尼亚", "Dior"):
        path = DATA / f"{brand}_variant_data.json"
        d = json.loads(path.read_text(encoding="utf-8"))
        is_apparel = d.get("meta", {}).get("category") == "apparel"
        for s in d["skus"]:
            label, src = extract_records_label(s.get("evidence") or {})
            s["purchase_records_label_raw"] = label
            s["purchase_records_note"] = PURCHASE_NOTE if label else None
            s["purchase_records_evidence_key"] = src
            if is_apparel:
                s["variant_sales_note"] = APPAREL_SALES_NOTE
        path.write_text(json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
        csv_path = DATA / f"{brand}_variant_data.csv"
        # write_csv has a fixed column list; append the new column explicitly here.
        import csv
        cols = list(csv.DictReader(csv_path.open(encoding="utf-8-sig")).fieldnames)
        if "purchase_records_label_raw" not in cols:
            cols.insert(cols.index("variant_sales_label_raw") + 1, "purchase_records_label_raw")
        with csv_path.open("w", newline="", encoding="utf-8-sig") as f:
            w = csv.DictWriter(f, fieldnames=cols)
            w.writeheader()
            for s in d["skus"]:
                row = {k: "" for k in cols}
                hp = s.get("price_history") or []
                t = s.get("sell_100_time") or {}
                cp = s.get("current_price") or {}
                ev = s.get("evidence") or {}
                ov = s.get("overseas") or {}
                row.update({
                    "rank": s.get("rank"), "parent_rank": s.get("parent_rank"),
                    "parent_title": s.get("parent_title"),
                    "parent_sales_label_raw": s.get("parent_sales_label_raw"),
                    "variant_title": s.get("variant_title"), "variant_code": s.get("variant_code"),
                    "variant_rank_in_series": s.get("variant_rank_in_series"), "size": s.get("size"),
                    "variant_sales_label_raw": s.get("variant_sales_label_raw"),
                    "variant_sales_count": s.get("variant_sales_count"),
                    "purchase_records_label_raw": s.get("purchase_records_label_raw"),
                    "sell_100_value": t.get("value"), "sell_100_unit": t.get("unit"),
                    "sell_100_method": t.get("method"), "sell_100_formula": t.get("formula"),
                    "current_price_cny": cp.get("value"),
                    "avg_transaction_price_cny": s.get("avg_transaction_price"),
                    "want_count": s.get("want_count"),
                    "history_points": len(hp),
                    "history_min": min((p["price"] for p in hp), default=None),
                    "history_max": max((p["price"] for p in hp), default=None),
                    "captured_at": s.get("captured_at"),
                    "series_popup_shot": ev.get("series_popup_shot"),
                    "chart_shot": ev.get("chart_shot"),
                    "timeline_tail_shot": ev.get("timeline_tail_shot"),
                })
                for r in ("JP", "KR", "HK"):
                    o = ov.get(r) or {}
                    row[f"{r}_price"] = o.get("price")
                    row[f"{r}_url"] = o.get("url")
                w.writerow(row)
        build_html(d, ROOT / f"{brand.lower()}_variant_data_report.html")
        print(brand, [(s["rank"], s.get("purchase_records_label_raw")) for s in d["skus"]])
    build_dashboard()
    print("rebuilt dashboard and reports")


if __name__ == "__main__":
    main()
