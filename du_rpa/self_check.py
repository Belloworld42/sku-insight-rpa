"""Post-collection self-check with bounded, targeted re-collection.

After a brand run finishes, inspect every variant SKU for missing `current_price`
or `price_history`. Recover what can be recovered offline from already-saved real
screenshots at zero GUI cost, then re-collect only the remaining *retryable* SKUs
under strict budgets (max items, max wall-clock seconds, at most one retry per SKU)
so a failing App page never stalls the whole brand task.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from .core import DATA, ROOT, now_iso, run_core
from .chart_digitizer import digitize
from .core import OcrItem

# Notes that already prove the App has no usable 90-day teal line or that the
# item was audited as a mixed/mismatched popup. Retrying these wastes time.
NON_RETRYABLE_TOKENS = (
    "未绘制", "灰色价格分布柱", "混合口径", "全部/混合", "错配", "拒绝写入", "无足够成交",
)


def _has_price(s: dict[str, Any]) -> bool:
    return bool((s.get("current_price") or {}).get("value"))


def _has_trend(s: dict[str, Any]) -> bool:
    return bool(s.get("price_history"))


def inspect(data: dict[str, Any]) -> dict[str, Any]:
    """Classify every SKU's missing price / trend without touching the GUI."""
    missing_price: list[dict[str, Any]] = []
    missing_trend: list[dict[str, Any]] = []
    retryable: list[dict[str, Any]] = []
    skipped: list[dict[str, Any]] = []
    for s in data.get("skus", []):
        note = str(s.get("price_history_note") or "")
        no_line = any(tok in note for tok in NON_RETRYABLE_TOKENS)
        p_miss = not _has_price(s)
        t_miss = not _has_trend(s)
        if p_miss:
            missing_price.append({"rank": s["rank"], "title": s.get("variant_title")})
        if t_miss:
            missing_trend.append({"rank": s["rank"], "title": s.get("variant_title"),
                                  "reason": note or "未标注原因"})
        p_retry = p_miss
        t_retry = t_miss and not no_line
        if p_retry or t_retry:
            # Missing current price is the highest-value fix; then recoverable trends.
            priority = 0 if p_retry else 1
            retryable.append({
                "rank": int(s["rank"]),
                "parent_rank": int(s.get("parent_rank") or 0),
                "variant_rank_in_series": int(s.get("variant_rank_in_series") or 0),
                "variant_title": s.get("variant_title") or "",
                "variant_code": s.get("variant_code"),
                "size": s.get("size"),
                "price_missing": p_retry,
                "trend_missing": t_retry,
                "_priority": priority,
            })
        elif p_miss or t_miss:
            skipped.append({"rank": s["rank"], "reason": note or "已知不可重试"})
    retryable.sort(key=lambda r: (r["_priority"], r["rank"]))
    for r in retryable:
        r.pop("_priority", None)
    return {
        "total": len(data.get("skus", [])),
        "has_price": sum(1 for s in data.get("skus", []) if _has_price(s)),
        "has_trend": sum(1 for s in data.get("skus", []) if _has_trend(s)),
        "missing_price": missing_price,
        "missing_trend": missing_trend,
        "retryable": retryable,
        "skipped": skipped,
    }


def _resolve(path_str: str | None) -> Path | None:
    if not path_str:
        return None
    p = Path(path_str)
    if p.is_absolute() and p.exists():
        return p
    q = ROOT / path_str
    return q if q.exists() else None


def offline_recover(data: dict[str, Any], zoom_trend: bool = False) -> dict[str, Any]:
    """Fill empty fields from already-saved real screenshots; no GUI interaction.

    * current_price: AGENTS.md §2 / line 25 — only for SKUs with `filter_applied`
      and a real 趋势区最低出价 (shortage ¥--), set `price_type="lowest_ask"` and
      `price_scope_warning=True` so the UI labels 「最低出价 · 细分缺货」. Never use
      last_deal / avg_transaction as current_price, and leave 「未获取」 when the
      lowest ask itself is ¥--. 最近成交价 / 发售价 remain in their own fields.
    * price_history: optionally re-digitize with zoomed y-axis OCR, only when a
      saved chart shot exists, `filter_applied` is true, the note does not mark it
      unrecoverable, and the calibration passes strict range/span checks.
    """
    from .core import extract_trend_prices
    from datetime import date
    from PIL import Image
    import tempfile

    patched_price: list[int] = []
    patched_trend: list[int] = []
    for s in data.get("skus", []):
        # Only spend OCR time on SKUs that actually have a missing field.
        if _has_price(s) and (_has_trend(s) or
                              any(tok in str(s.get("price_history_note") or "")
                                  for tok in NON_RETRYABLE_TOKENS)):
            continue
        ev = s.get("evidence") or {}
        shot = _resolve(ev.get("chart_shot")) or _resolve(ev.get("sheet_filtered_shot"))
        note = str(s.get("price_history_note") or "")
        no_line = any(tok in note for tok in NON_RETRYABLE_TOKENS)
        if not shot:
            continue
        try:
            res = run_core("ocr", str(shot), timeout=120)
            items = [OcrItem(i["text"], float(i["conf"]), float(i["x"]),
                             float(i["y"]), float(i["w"]), float(i["h"])) for i in res.get("items", [])]
            filter_ok = bool(s.get("filter_applied"))
            stats = extract_trend_prices(" ".join(i.text for i in items))
            if filter_ok:
                for k in ("avg_transaction_price", "last_deal_price", "lowest_ask_price",
                          "release_price", "want_count"):
                    if stats.get(k) is not None and s.get(k) is None:
                        s[k] = stats[k]
            # 最低出价回填硬门禁：仅命中细分筛选且确实缺货的条目，且最低出价非 ¥--。
            if (filter_ok and not _has_price(s)
                    and stats.get("lowest_ask_price") is not None):
                val = stats["lowest_ask_price"]
                s["current_price"] = {
                    "value": val, "currency": "CNY", "price_type": "lowest_ask",
                    "source": (f"目标电商 App 已存真实截图：趋势区最低出价（¥{val:g}；"
                               "命中细分筛选但该细分显示 ¥--/缺货，按 AGENTS.md 第 25 行约定回填，"
                               "非该细分成交价；最近成交价与发售价分别保留）"),
                    "captured_at": now_iso(),
                }
                s["price_scope_warning"] = True
                s["current_price_note"] = "最低出价 · 细分缺货（趋势区真实最低在卖报价，非细分卡片价）"
                patched_price.append(int(s["rank"]))
            if zoom_trend and filter_ok and not _has_trend(s) and not no_line:
                # Zoom-OCR the y-axis band to recover faint ticks, then digitize.
                im = Image.open(shot)
                scale = im.width / 2048.0
                anchors = [i for i in items if 500 <= i.y <= 900 and i.x < 220 and
                           i.text.strip().lstrip("¥￥~").replace(",", "").replace(".", "", 1).isdigit()]
                y0 = max(0, int(min((a.y for a in anchors), default=610) / scale) - 40)
                box = (0, y0, int(420 / scale), min(im.height, y0 + 320))
                with tempfile.TemporaryDirectory() as td:
                    cp = Path(td) / "yaxis.png"
                    im.crop(box).save(cp)
                    zr = run_core("ocr", str(cp), timeout=120)
                    zoom = [OcrItem(it["text"], float(it["conf"]), float(it["x"]),
                                    float(it["y"]) + box[1] * scale, float(it["w"]), float(it["h"]))
                            for it in zr.get("items", [])]
                items = items + zoom
                dig = digitize(shot, items, date.today().year, max_date=date.today(), window_days=90)
                pts = dig.get("points") or []
                ya = dig.get("y_axis") or []
                lo = min((y["label"] for y in ya), default=None)
                hi = max((y["label"] for y in ya), default=None)
                span = ((date.fromisoformat(pts[-1]["date"]) - date.fromisoformat(pts[0]["date"])).days
                        if pts else None)
                if (len(pts) >= 8 and lo is not None and hi is not None and span is not None
                        and 30 <= span <= 90
                        and min(p["price"] for p in pts) >= lo * 0.99
                        and max(p["price"] for p in pts) <= hi * 1.01):
                    s["price_history"] = pts
                    s["price_history_source"] = (
                        "目标电商 App 已存真实截图近 90 天价格趋势折线（自检放大 OCR 补齐刻度并数字化）"
                    )
                    s["chart_calibration"] = {"y_axis": ya, "x_axis": dig.get("x_axis"),
                                              "dropped_y_ticks": dig.get("dropped_y_ticks")}
                    s["price_history_note"] = "采集后自检从已存真实弹层截图离线补回。"
                    patched_trend.append(int(s["rank"]))
        except Exception as e:
            print(f"[self_check] #{s['rank']} 离线补救失败: {type(e).__name__}: {e}")
    return {"patched_price": patched_price, "patched_trend": patched_trend}


def _merge_recovered(target: dict[str, Any], fresh: dict[str, Any]) -> list[str]:
    """Merge only missing real fields from a re-collected variant record."""
    changed: list[str] = []
    if not _has_price(target) and _has_price(fresh):
        cp = fresh["current_price"]
        # 最低出价回填必须来自命中细分筛选的真实趋势区。
        if cp.get("price_type") != "lowest_ask" or fresh.get("filter_applied"):
            target["current_price"] = cp
            if cp.get("price_type") == "lowest_ask":
                target["price_scope_warning"] = True
                target["current_price_note"] = "最低出价 · 细分缺货（趋势区真实最低在卖报价，非细分卡片价）"
            changed.append("current_price")
    for k in ("avg_transaction_price", "last_deal_price", "lowest_ask_price",
              "release_price", "want_count"):
        if target.get(k) is None and fresh.get(k) is not None:
            target[k] = fresh[k]
    if not _has_trend(target) and _has_trend(fresh) and fresh.get("filter_applied"):
        target["price_history"] = fresh["price_history"]
        target["price_history_source"] = fresh.get("price_history_source")
        target["chart_calibration"] = fresh.get("chart_calibration")
        target["price_history_note"] = "采集后自检定向重采补回（命中细分筛选、近 90 天窗口）。"
        changed.append("price_history")
    ev_fresh = fresh.get("evidence") or {}
    if ev_fresh.get("chart_shot"):
        target.setdefault("evidence", {})["chart_shot"] = ev_fresh["chart_shot"]
    return changed


def _retry_apparel(data_path: Path, brand: str, targets: list[dict[str, Any]],
                   deadline: float) -> dict[str, Any]:
    """Targeted re-collection for apparel variants, grouped by parent to limit navigation."""
    from .apparel_collector import (_open_apparel_series, _open_verified_card,
                                    brand_tokens, collect_one_apparel_variant)
    from .collector import search_brand
    from .core import AppDriver
    from .sub_top10 import _pick_scanned_card, scan_series_top
    from .trend_repair import _recover_network, _return_to_results

    run_dir = ROOT / "runs" / f"{brand.lower().replace(' ', '_')}_self_check_{DATA.name}"
    run_dir.mkdir(parents=True, exist_ok=True)
    d = AppDriver(run_dir=run_dir)
    d.activate()
    tokens = brand_tokens(brand)
    audit: list[dict[str, Any]] = []
    if time.monotonic() >= deadline:
        return {"audit": audit, "budget_exceeded": True}
    try:
        search_brand(d, brand)
    except Exception as e:
        return {"audit": [{"outcome": "search_error", "error": str(e)}], "budget_exceeded": False}
    data = json.loads(data_path.read_text(encoding="utf-8"))
    by_rank = {int(s["rank"]): s for s in data.get("skus", [])}
    groups: dict[int, list[dict[str, Any]]] = {}
    for t in targets:
        groups.setdefault(int(t["parent_rank"]), []).append(t)
    budget_exceeded = False
    for pr, group in sorted(groups.items()):
        if time.monotonic() >= deadline:
            budget_exceeded = True
            audit.append({"outcome": "budget_exceeded", "parent_rank": pr})
            break
        tag = f"sc_p{pr}"
        parent_title = next((s.get("parent_title") or "" for s in data["skus"]
                             if int(s.get("parent_rank") or 0) == pr), "")
        try:
            if not _return_to_results(d, tag):
                raise RuntimeError("未能返回品牌销量榜")
            _recover_network(d, tag)
            if not _open_verified_card(d, brand, pr - 1, parent_title, tokens, tag):
                raise RuntimeError("父商品定位校验失败")
            _open_apparel_series(d, tag)
            vcards = scan_series_top(d, "apparel", max_cards=10, tag=tag)
        except Exception as e:
            for t in group:
                audit.append({"rank": t["rank"], "outcome": "nav_error", "error": str(e)})
            continue
        for t in group:
            rank = int(t["rank"])
            if time.monotonic() >= deadline:
                budget_exceeded = True
                audit.append({"rank": rank, "outcome": "budget_exceeded"})
                break
            vi = int(t.get("variant_rank_in_series") or 0)
            if not (1 <= vi <= len(vcards)):
                audit.append({"rank": rank, "outcome": "card_not_found", "vi": vi,
                              "scanned": len(vcards)})
                continue
            vtag = f"sc_r{rank}"
            try:
                _open_apparel_series(d, vtag)
                vc = vcards[vi - 1]
                _pick_scanned_card(d, "apparel", vc, vtag)
                det = collect_one_apparel_variant(d, run_dir, vtag,
                                                  vc.get("name") or t["variant_title"],
                                                  vc.get("price"), vc.get("price_text", ""),
                                                  parent_title,
                                                  target_size=(by_rank[rank].get("size") or None))
                changed = _merge_recovered(by_rank[rank], det)
                audit.append({"rank": rank, "outcome": "patched" if changed else "no_new_field",
                              "fields": changed, "filter_applied": bool(det.get("filter_applied"))})
                if changed:
                    print(f"[self_check] {brand} #{rank} 补回 {','.join(changed)}")
            except Exception as e:
                audit.append({"rank": rank, "outcome": "error", "error": f"{type(e).__name__}: {e}"})
        data_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    return {"audit": audit, "budget_exceeded": budget_exceeded}


def sync_fields_to_raw(raw_path: Path, data_path: Path) -> int:
    """Persist self-check recovered fields back into raw JSON (fill empty only)."""
    if not raw_path.exists():
        return 0
    raw = json.loads(raw_path.read_text(encoding="utf-8"))
    data = json.loads(data_path.read_text(encoding="utf-8"))
    by_rank = {int(s["rank"]): s for s in raw.get("skus", [])}
    keys = ("current_price", "price_type", "price_scope_warning", "current_price_note",
            "price_history", "price_history_source", "price_history_note",
            "chart_calibration", "avg_transaction_price", "last_deal_price",
            "lowest_ask_price", "release_price", "want_count")
    changed = 0
    for s in data.get("skus", []):
        t = by_rank.get(int(s["rank"]))
        if not t:
            continue
        for k in keys:
            if t.get(k) is None and s.get(k) is not None:
                t[k] = s[k]
                changed += 1
        ev_t = t.setdefault("evidence", {})
        for k, v in (s.get("evidence") or {}).items():
            if k not in ev_t:
                ev_t[k] = v
    if changed:
        raw_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    return changed


def run_self_check(data_path: Path, brand: str, category: str = "cosmetics",
                   max_items: int = 8, max_seconds: float = 180,
                   zoom_trend: bool = True, dry_run: bool = False,
                   rebuild: bool = True) -> dict[str, Any]:
    """Run bounded self-check on an assembled brand dataset."""
    started = time.monotonic()
    deadline = started + max_seconds
    data = json.loads(data_path.read_text(encoding="utf-8"))
    before = inspect(data)
    offline = {"patched_price": [], "patched_trend": []}
    if not dry_run:
        offline = offline_recover(data, zoom_trend=zoom_trend)
        data_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    after_offline = inspect(data)
    targets = after_offline["retryable"][:max_items] if not dry_run else []
    gui: dict[str, Any] = {"audit": [], "budget_exceeded": False}
    if targets and not dry_run:
        remaining = deadline - time.monotonic()
        if remaining <= 5:
            gui["budget_exceeded"] = True
            gui["audit"] = [{"rank": t["rank"], "outcome": "budget_exceeded"} for t in targets]
        elif category == "cosmetics":
            from .trend_repair import repair_brand
            gui = repair_brand(brand, ranks={int(t["rank"]) for t in targets},
                               data_path=data_path, max_items=len(targets),
                               max_seconds=remaining)
        else:
            gui = _retry_apparel(data_path, brand, targets, deadline)
    data = json.loads(data_path.read_text(encoding="utf-8"))
    after = inspect(data)
    report = {
        "brand": brand, "category": category, "at": now_iso(),
        "dry_run": dry_run,
        "budgets": {"max_items": max_items, "max_seconds": max_seconds},
        "elapsed_seconds": round(time.monotonic() - started, 1),
        "before": {k: before[k] for k in ("total", "has_price", "has_trend")},
        "offline_recovered": offline,
        "gui_retry_targets": targets,
        "gui_audit": gui.get("audit", []),
        "budget_exceeded": bool(gui.get("budget_exceeded")),
        "after": {k: after[k] for k in ("total", "has_price", "has_trend")},
        "remaining_retryable": len(after["retryable"]),
        "remaining_known_unrecoverable": len(after["skipped"]),
    }
    if not dry_run:
        data["meta"]["self_check"] = {
            "at": report["at"], "elapsed_seconds": report["elapsed_seconds"],
            "before": report["before"], "after": report["after"],
            "offline_recovered": offline,
            "budget_exceeded": report["budget_exceeded"],
        }
        data_path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    audit_path = ROOT / "runs" / f"{brand.lower().replace(' ', '_')}_self_check_audit.json"
    audit_path.parent.mkdir(parents=True, exist_ok=True)
    audit_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    if rebuild and not dry_run:
        from .assemble import assemble
        from .dashboard import build_dashboard
        assemble(data_path, brand=brand, live_fallback=False, variant=True)
        build_dashboard()
    print(f"[self_check] {brand}: 价格 {report['before']['has_price']}→{report['after']['has_price']}，"
          f"走势 {report['before']['has_trend']}→{report['after']['has_trend']}，"
          f"耗时 {report['elapsed_seconds']}s / 预算 {max_seconds}s"
          + ("（预算用尽，已停止后续重试）" if report["budget_exceeded"] else ""))
    return report


def main() -> None:
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--brand", required=True)
    ap.add_argument("--category", choices=("auto", "cosmetics", "apparel"), default="auto")
    ap.add_argument("--max-items", type=int, default=8)
    ap.add_argument("--max-seconds", type=float, default=180)
    ap.add_argument("--zoom-trend", dest="zoom_trend", action="store_true", default=True)
    ap.add_argument("--no-zoom-trend", dest="zoom_trend", action="store_false")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    from run import resolve_category
    category = (resolve_category(args.brand, args.category)
                if args.category == "auto" else args.category)
    p = DATA / f"{args.brand.lower().replace(' ', '_')}_variant_data.json"
    rep = run_self_check(p, args.brand, category, args.max_items, args.max_seconds,
                         zoom_trend=args.zoom_trend, dry_run=args.dry_run)
    print(json.dumps({k: v for k, v in rep.items()
                      if k in ("before", "after", "offline_recovered", "budget_exceeded",
                               "elapsed_seconds", "remaining_retryable",
                               "remaining_known_unrecoverable")},
                     ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
