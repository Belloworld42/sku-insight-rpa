"""Targeted live repair for SKUs whose 90-day price trend was missed in capture.

Root cause observed on real screenshots: the 最近购买 bottom sheet had been
scrolled down to the purchase-record list, so the 得物价格趋势 chart above it
was outside the viewport (the data exists in the App). This script re-opens each
target variant via the 销量-sorted series popup, scrolls the sheet back to its
top, explicitly selects the 90天 tab, captures the real chart and digitizes it.
Only real pixel-digitized points are written; nothing is estimated.
"""
from __future__ import annotations

import argparse
import json
import re
import time
from datetime import date
from pathlib import Path
from typing import Any

from .assemble import write_csv
from .chart_digitizer import digitize
from .collector import _back, _close_sheet, open_card, search_brand
from .core import DATA, ROOT, AppDriver, OcrItem, now_iso
from .dashboard import build_dashboard
from .sub_top10 import _pick_scanned_card, scan_series_top
from .ui_builder import build_html
from .variant_collector import (
    _click_series_sales_tab,
    _close_series_popup,
    _digitize_chart,
    _open_series_popup,
    _pick_variant_in_filter,
    _texts,
    extract_trend_prices,
)

TODAY = date.today()
DEFAULT_BRAND = "Dior"


def _rel(path: str | Path | None) -> str | None:
    if not path:
        return None
    p = Path(path)
    try:
        return str(p.relative_to(ROOT))
    except ValueError:
        return str(p)


def _sheet_to_top(d: AppDriver, tag: str, max_scrolls: int = 6) -> bool:
    """Swipe down inside the sheet until the 得物价格趋势 header is visible."""
    for k in range(max_scrolls):
        items = d.see(f"{tag}_top{k}", retries=2)
        if _recover_network(d, f"{tag}_top{k}"):
            items = d.last_items
        if any("得物价格趋势" in i.text for i in items):
            return True
        d.drag(1000, 700, 1000, 1450, steps=22)
        time.sleep(0.45)
    items = d.see(f"{tag}_top_final", retries=2)
    return any("得物价格趋势" in i.text for i in items)


def _select_90d_and_digitize(d: AppDriver, tag: str) -> dict[str, Any]:
    """Click the 90天 tab explicitly, then digitize the visible real chart."""
    # OCR frequently merges "最新 30天 90天 全部" into one box, so use the
    # pixel-verified center of the 90天 tab on the 2048x1600 screenshot (1935, 583).
    d.click(1935, 583, pause=0.85)
    d.see(f"{tag}_chart90", retries=2)
    shot = str(d.last_shot)
    # Zoom passes augment OCR recall without changing the saved full-frame shot
    d.ocr_zoomed((0, 520, 220, 900), scale=4)
    d.ocr_zoomed((1600, 460, 2040, 700), scale=3)
    d.ocr_zoomed((30, 800, 2020, 900), scale=2)
    items = d.last_items
    dig = digitize(Path(shot), items, TODAY.year, max_points=35,
                   max_date=TODAY, window_days=90)
    stats = extract_trend_prices(_texts(items))
    return {
        "shot": str(shot),
        "points": dig.get("points", []),
        "method": dig.get("method"),
        "status": dig.get("status"),
        "y_axis": dig.get("y_axis"),
        "x_axis": dig.get("x_axis"),
        "dropped_y_ticks": dig.get("dropped_y_ticks"),
        "stats": stats,
        "blob": _texts(items),
    }


def _recover_network(d: AppDriver, tag: str) -> bool:
    """Handle the App's transient '网络不给力 / 刷新网络' page."""
    items = d.last_items
    if not any("网络不给力" in i.text or "刷新网络" in i.text for i in items):
        return False
    hit = next((i for i in items if "刷新网络" in i.text), None)
    if hit:
        d.click(hit.center[0], hit.center[1], pause=2.5)
    else:
        d.click(1024, 870, pause=2.5)
    d.see(f"{tag}_netrec", retries=2)
    return True


def _return_to_results(d: AppDriver, tag: str) -> bool:
    """Back out of variant/detail pages until the 销量-sorted brand results are shown."""
    for k in range(4):
        items = d.see(f"{tag}_back{k}", retries=1)
        blob = _texts(items)
        if "销量" in blob and ("综合" in blob or "为您展示" in blob) and "历史记录" not in blob:
            return True
        _back(d)
        time.sleep(0.45)
    return False


def repair_brand(brand: str, ranks: set[int] | None = None,
                 data_path: Path | None = None, max_items: int | None = None,
                 force: bool = False, max_seconds: float | None = None) -> dict[str, Any]:
    started = time.monotonic()
    deadline = started + max_seconds if max_seconds and max_seconds > 0 else None
    data_path = data_path or (DATA / f"{brand.lower().replace(' ', '_')}_variant_data.json")
    data = json.loads(data_path.read_text(encoding="utf-8"))
    targets = [s for s in data.get("skus", [])
               if (force or not s.get("price_history") or not (s.get("current_price") or {}).get("value"))
               and (ranks is None or int(s["rank"]) in ranks)]
    if max_items:
        targets = targets[:max_items]
    run_dir = ROOT / "runs" / f"{brand.lower().replace(' ', '_')}_trend_repair_{TODAY.isoformat()}"
    run_dir.mkdir(parents=True, exist_ok=True)
    audit: list[dict[str, Any]] = []
    if not targets:
        print(f"[trend_repair] {brand}: 无待修复条目")
    else:
        d = AppDriver(run_dir=run_dir)
        d.activate()
        from .apparel_collector import PROMO_TITLE_WORDS, brand_tokens, matches_brand
        tokens = brand_tokens(brand)
        from .collector import parse_cards
        last_err: Exception | None = None
        for s_try in range(3):
            try:
                search_brand(d, brand)
                last_err = None
                break
            except Exception as e:
                last_err = e
                print(f"[trend_repair] 搜索第 {s_try+1} 次失败: {e}")
                time.sleep(1.0)
        if last_err:
            raise last_err
        cards: list[dict[str, Any]] = []
        for wait in range(10):
            items = d.last_items if wait == 0 else d.see(f"nav5_wait{wait}", retries=2)
            if _recover_network(d, f"nav5_wait{wait}"):
                items = d.last_items
            cards = [c for c in parse_cards(items)
                     if matches_brand(c.get("title", ""), tokens)
                     and not any(p in c.get("title", "") for p in PROMO_TITLE_WORDS)][:10]
            if len(cards) >= 10:
                break
            time.sleep(0.6)
        if len(cards) < 10:
            raise RuntimeError(f"搜索『{brand}』仅识别 {len(cards)} 个卡片，无法安全定位商品")
        for s in targets:
            rank = int(s["rank"])
            if deadline is not None and time.monotonic() >= deadline:
                audit.append({"rank": rank, "outcome": "budget_exceeded",
                              "error": f"复采预算 {max_seconds:g}s 已用尽，停止后续条目"})
                print(f"[trend_repair] 预算 {max_seconds:g}s 用尽，跳过剩余 {len(targets) - len(audit)} 条")
                break
            pr = int(s.get("parent_rank") or 0)
            vi = int(s.get("variant_rank_in_series") or 0)
            name = s.get("variant_title") or ""
            tag = f"r{rank}_p{pr}v{vi}"
            rec: dict[str, Any] = {"rank": rank, "parent_rank": pr,
                                   "variant_rank_in_series": vi, "variant_title": name}
            try:
                # 1) Return to the 销量-sorted results, then open parent detail
                if not _return_to_results(d, tag):
                    raise RuntimeError("未能返回品牌销量榜结果页")
                open_card(d, pr - 1)
                popup = _open_series_popup(d, tag)
                if not popup.get("ok"):
                    raise RuntimeError(popup.get("reason") or "系列弹窗未打开")
                scanned = scan_series_top(d, "cosmetics", max_cards=10, max_drags=8, tag=tag)
                if len(scanned) < vi:
                    raise RuntimeError(f"系列弹窗仅扫到 {len(scanned)} 张卡片，未到第 {vi} 张")
                card = scanned[vi - 1]
                # scan_series_top closes the popup; re-open and sort before picking.
                popup2 = _open_series_popup(d, f"{tag}_reopen")
                if not popup2.get("ok"):
                    raise RuntimeError("二次打开系列弹窗失败")
                _pick_scanned_card(d, "cosmetics", card, tag)
                # Some cards open the full-screen image gallery instead of
                # navigating to the detail page; exit back to the detail page.
                from .collector import _click_px
                blob = _texts(d.last_items)
                if (any(k in blob for k in ("用香建议", "明星同款", "识图找同款"))
                        and "最近购买" not in blob):
                    _click_px(d, 1040, 140)
                    time.sleep(0.55)
                    d.see(f"{tag}_gallery_exit", retries=2)
                # Popup may remain open on some flows
                if any("含礼盒" in i.text or "选择规格" in i.text for i in d.last_items):
                    _close_series_popup(d)
                    d.see(f"{tag}_after_close", retries=2)
                # 2) Open 最近购买 sheet (detail content loads asynchronously)
                hit = None
                for wk in range(8):
                    hit = d.find("最近购买")
                    if hit:
                        break
                    blob = _texts(d.last_items)
                    if any(k in blob for k in ("用香建议", "明星同款", "识图找同款")):
                        _click_px(d, 1040, 140)
                        time.sleep(0.5)
                    elif any("含礼盒" in i.text or "选择规格" in i.text for i in d.last_items):
                        _close_series_popup(d)
                        time.sleep(0.5)
                    d.see(f"{tag}_detailwait{wk}", retries=1)
                if not hit:
                    _recover_network(d, f"{tag}_detailwait")
                    hit = d.find("最近购买")
                if not hit:
                    raise RuntimeError("详情页未找到『最近购买』")
                d.click(hit.center[0], hit.center[1], pause=0.7)
                for wk in range(6):
                    d.see(f"{tag}_sheet{wk}", retries=1)
                    if any("购买记录" in i.text or "成交均价" in i.text for i in d.last_items):
                        break
                    time.sleep(0.4)
                # 3) Apply variant filter (capacity chip or spec panel)
                code = s.get("variant_code")
                size = s.get("size")
                picked = _pick_variant_in_filter(d, code, name, tag, size=size)
                if not picked and any("确定" in i.text for i in d.last_items):
                    from .collector import _click_px
                    _click_px(d, 1994, 494)
                    time.sleep(0.45)
                rec["filter_applied"] = picked
                # 4) Scroll back to sheet top so the chart is in viewport
                if not _sheet_to_top(d, tag):
                    raise RuntimeError("弹层回到顶部后仍未见『得物价格趋势』")
                # 5) Explicitly select 90天 + digitize real pixels
                res = _select_90d_and_digitize(d, tag)
                span_days = None
                if res["points"]:
                    span_days = (date.fromisoformat(res["points"][-1]["date"])
                                 - date.fromisoformat(res["points"][0]["date"])).days
                rec.update({"status": res["status"], "points": len(res["points"]),
                            "span_days": span_days,
                            "shot": _rel(res["shot"]), "blob": res["blob"][:300],
                            "stats": res["stats"]})
                _close_sheet(d)
                # 命中细分筛选但详情当前价缺失时，按既有口径用趋势区真实成交/出价回填
                if picked and not (s.get("current_price") or {}).get("value"):
                    st = res["stats"] or {}
                    if st.get("lowest_ask_price") is not None:
                        val, ptype, src = st["lowest_ask_price"], "lowest_ask", "趋势区最低出价（细分可能缺货）"
                    elif st.get("last_deal_price") is not None:
                        val, ptype, src = st["last_deal_price"], "last_deal", "趋势区最近成交价"
                    elif st.get("avg_transaction_price") is not None:
                        val, ptype, src = st["avg_transaction_price"], "avg_transaction", "趋势区成交均价"
                    else:
                        val = None
                    if val is not None:
                        s["current_price"] = {"value": val, "currency": "CNY", "price_type": ptype,
                                              "source": f"得物 App「最近购买」筛选细分后{src}",
                                              "captured_at": now_iso()}
                        rec["price_patched"] = val
                if not picked:
                    # 未命中细分筛选就不允许写入（并清除此前可能残留的混合口径走势）
                    s["price_history"] = []
                    s["price_history_source"] = None
                    s["chart_calibration"] = None
                    s["price_history_note"] = (
                        "定向复采未能命中该细分筛选（停留在全部/混合口径），已清除以免误作细分90天趋势"
                    )
                    rec["outcome"] = "unfiltered"
                    print(f"[trend_repair] #{rank} 未命中细分筛选，拒绝写入走势")
                elif res["points"]:
                    s["price_history"] = res["points"]
                    s["price_history_source"] = (
                        "得物 App「最近购买」筛选细分后的近 90 天价格趋势折线（显式选中『90天』，"
                        "按坐标轴真实刻度数字化，误差约 ±1~3 元；定向复采补回）"
                    )
                    s["chart_calibration"] = {
                        "y_axis": res["y_axis"], "x_axis": res["x_axis"],
                        "dropped_y_ticks": res["dropped_y_ticks"],
                    }
                    ev = s.setdefault("evidence", {})
                    ev["chart_shot"] = _rel(res["shot"])
                    ev["trend_repair_at"] = now_iso()
                    s["price_history_note"] = (
                        f"定向复采补回：原采集时弹层滚至购买记录区导致趋势图不在可视区；"
                        f"复采显式选中『90天』后数字化 {len(res['points'])} 个真实折线点。"
                    )
                    for k in ("avg_transaction_price", "last_deal_price", "lowest_ask_price",
                              "release_price", "want_count"):
                        if res["stats"].get(k) is not None:
                            s[k] = res["stats"][k]
                    rec["outcome"] = "patched"
                    print(f"[trend_repair] #{rank} 补回 {len(res['points'])} 点，"
                          f"¥{min(p['price'] for p in res['points'])}–¥{max(p['price'] for p in res['points'])}")
                else:
                    rec["outcome"] = "no_line"
                    print(f"[trend_repair] #{rank} 未提取到折线: {res['status']}")
            except Exception as e:
                rec["outcome"] = "error"
                rec["error"] = f"{type(e).__name__}: {e}"
                print(f"[trend_repair] #{rank} 失败: {rec['error']}")
            audit.append(rec)
            (run_dir / "audit.json").write_text(
                json.dumps({"brand": brand, "at": now_iso(), "items": audit},
                           ensure_ascii=False, indent=2), encoding="utf-8")
    data["meta"]["trend_repair_at"] = now_iso()
    data_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    csv_path = write_csv(data, DATA / f"{brand.lower().replace(' ', '_')}_variant_data.csv")
    html_path = build_html(data, ROOT / f"{brand.lower().replace(' ', '_')}_variant_data_report.html")
    build_dashboard()
    ok = sum(1 for a in audit if a.get("outcome") == "patched")
    print(f"[trend_repair] {brand}: 成功补回 {ok}/{len(audit)}，审计 {_rel(run_dir / 'audit.json')}")
    return {"json": data_path, "csv": csv_path, "html": html_path,
            "audit": run_dir / "audit.json", "patched": ok, "total": len(audit),
            "elapsed_seconds": round(time.monotonic() - started, 1),
            "budget_exceeded": any(a.get("outcome") == "budget_exceeded" for a in audit)}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--brand", default=DEFAULT_BRAND)
    ap.add_argument("--ranks", default="", help="逗号分隔的细分 rank；留空表示全部缺失走势条目")
    ap.add_argument("--max-items", type=int, default=None)
    ap.add_argument("--force", action="store_true", help="强制复采已有走势的条目")
    args = ap.parse_args()
    ranks = {int(x) for x in re.split(r"[,\s]+", args.ranks.strip()) if x.isdigit()} or None
    print(json.dumps({k: str(v) for k, v in repair_brand(args.brand, ranks, max_items=args.max_items,
                                                          force=args.force).items()},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
