"""Full GUI RPA collector for the target app: brand sales ranking -> top SKU details."""
from __future__ import annotations

import json
import re
import subprocess
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any

from .chart_digitizer import digitize
from .core import AppDriver, OcrItem, RUNS, now_iso, run_core
from .extract import parse_duration, parse_price, parse_sales
from .sales_velocity import parse_relative_time, to_hours

TODAY = date.today()


def _click_px(d: AppDriver, px: float, py: float) -> None:
    gx, gy = d.to_global(px, py)
    d.activate()
    run_core("click", f"{gx:.1f}", f"{gy:.1f}")


def _back(d: AppDriver) -> None:
    _click_px(d, 44, 154)
    time.sleep(0.45)


def _dismiss_modal(d: AppDriver) -> None:
    if d.find("我知道了"):
        try:
            d.click_text("我知道了", pause=0.35)
        except Exception:
            pass


def _close_sheet(d: AppDriver) -> None:
    # X button at top-right of the 最近购买 bottom sheet
    _click_px(d, 2010, 424)
    time.sleep(0.35)


def _exit_fullscreen_image(d: AppDriver) -> bool:
    """Apparel image gallery uses a split full-screen mode; exit via its top-left <."""
    items = d.see("nav_fs", retries=2)
    blob = " ".join(i.text for i in items)
    if "识图找同款" in blob or ("全部" in blob and "上身" in blob and "细节" in blob and "人付款" not in blob):
        _click_px(d, 1040, 140)
        time.sleep(0.45)
        return True
    return False


def restart_app() -> None:
    """Restart DUApp for a deterministic clean home state (no modals / page stack)."""
    subprocess.run(["killall", "DUApp"], capture_output=True)
    time.sleep(0.9)
    subprocess.run(["open", "-a", "/Applications/DUApp.app"], capture_output=True)
    time.sleep(2.6)


def _dismiss_startup_overlays(d: AppDriver, tag: str, allow_promo: bool = True,
                              rounds: int = 5) -> list[OcrItem]:
    """Clear splash ad / gender sheet / delayed coupon modal after restarting DUApp.

    These overlays appear asynchronously (up to ~1.5s after launch) and swallow
    every tap, so check twice cleanly before assuming the home page is usable.
    """
    clean = 0
    items: list[OcrItem] = []
    for step in range(rounds):
        items = d.see(f"{tag}_ov{step}", retries=1)
        blob = " ".join(i.text for i in items)
        ad = d.find("跳过", min_conf=0.2, items=items)
        if ad and ("向上滑动" in blob or "跳转详情页" in blob or ad.y > 1300):
            d.click(ad.center[0], ad.center[1], pause=0.7)
            clean = 0
            continue
        if any("选择性别" in i.text for i in items):
            _click_px(d, 1754, 1338)
            time.sleep(0.5)
            clean = 0
            continue
        coupon = any("优惠券即将过期" in i.text or "优惠券包" in i.text for i in items)
        promo = allow_promo and any("新人折扣" in i.text or "限时折扣" in i.text for i in items)
        if coupon or promo:
            run_core("key", "escape")
            time.sleep(0.45)
            items = d.see(f"{tag}_ov_esc{step}", retries=1)
            if any("优惠券即将过期" in i.text or "优惠券包" in i.text for i in items):
                # Coupon card close X (window-local px for the 2048x1600 window).
                _click_px(d, 1213, 747)
                time.sleep(0.45)
            clean = 0
            continue
        clean += 1
        if clean >= 2:
            return items
        time.sleep(0.4)
    return items


def search_brand(d: AppDriver, brand: str) -> list[OcrItem]:
    """Navigate from a clean app state to brand search results sorted by 销量."""
    restart_app()
    d.activate()
    items = _dismiss_startup_overlays(d, "nav0")
    for attempt in range(3):
        # Locate the home 搜索 entry by OCR (position changes across home layouts).
        search_hit = d.find("搜索", min_conf=0.3, items=items)
        if search_hit:
            d.click(search_hit.center[0], search_hit.center[1], pause=0.9)
        else:
            _click_px(d, 1961, 315)
            time.sleep(0.9)
        items = d.see(f"nav2{'' if attempt == 0 else 'r' + str(attempt)}")
        items = _dismiss_startup_overlays(d, f"nav2_{attempt}", allow_promo=False, rounds=3)
        if any("开启系统通知" in i.text for i in items):
            _click_px(d, 2000, 1126)
            time.sleep(0.35)
            items = d.see("nav2b")
        # Search page has no home promo strip; if it does, the tap was swallowed.
        if not any("新人折扣" in i.text or "新人优惠券包" in i.text for i in items):
            break
        time.sleep(0.4)
    # Search results page input bar sits at y≈120; direct Unicode typing avoids CJK IME issues.
    for attempt in range(2):
        _click_px(d, 600, 120)
        run_core("hotkey", "a", "--cmd")
        run_core("key", "delete")
        run_core("type", brand)
        time.sleep(0.35)
        typed = d.see(f"nav3{'' if attempt == 0 else 'b'}")
        if brand.strip().lower() in " ".join(i.text for i in typed).lower():
            break
    run_core("key", "return")
    time.sleep(0.9)
    items = d.see("nav4")
    if any("新人折扣" in i.text or "新人优惠券包" in i.text for i in items):
        raise RuntimeError(f"搜索『{brand}』未进入结果页（仍停留在首页，已中止以防误采）")
    # Click 销量 sort tab. OCR often merges 综合/速度/销量/价格/新品 into one box,
    # so use the verified fixed position of 销量 in the sort bar instead of its box center.
    _click_px(d, 226, 420)
    return d.see("nav5")


def parse_cards(items: list[OcrItem]) -> list[dict[str, Any]]:
    """Group OCR boxes on the sorted result grid into product cards."""
    # detect sales labels like 7.2万+人付款 / 7000+人付款 / 938人付款
    sales_re = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*(万)?\+?\s*人付款")
    price_re = re.compile(r"^¥\s?([0-9][0-9,]*(?:\.[0-9]+)?)")
    groups: dict[int, dict[str, Any]] = {}
    for it in items:
        if it.y < 700:
            continue
        m = sales_re.search(it.text)
        if m:
            col = min(4, int(it.x // 410))
            row = int(round((it.y - 930) / 411))
            key = row * 10 + col
            n = float(m.group(1)) * (10000 if m.group(2) else 1)
            g = groups.setdefault(key, {"row": row, "col": col, "sales_label_raw": it.text,
                                        "sales_count": int(round(n)), "title": "", "price": None})
            g["sales_label_raw"], g["sales_count"] = it.text, int(round(n))
            continue
        pm = price_re.match(it.text.strip())
        if pm and it.y > 700:
            col = min(4, int(it.x // 410))
            row = int(round((it.y - 927) / 411))
            key = row * 10 + col
            g = groups.setdefault(key, {"row": row, "col": col, "sales_label_raw": "",
                                        "sales_count": None, "title": "", "price": None})
            g["price"] = float(pm.group(1).replace(",", ""))
            continue
        # product titles are long (>12 chars) and start with brand-ish text
        if len(it.text) >= 12 and it.y > 700 and "人付款" not in it.text and "推荐" not in it.text:
            col = min(4, int(it.x // 410))
            row = int(round((it.y - 895) / 411))
            key = row * 10 + col
            g = groups.setdefault(key, {"row": row, "col": col, "sales_label_raw": "",
                                        "sales_count": None, "title": "", "price": None})
            if len(it.text) > len(g["title"]):
                g["title"] = it.text
    return [groups[k] for k in sorted(groups) if groups[k]["sales_label_raw"] or groups[k]["title"]]


def open_card(d: AppDriver, index: int) -> None:
    row, col = divmod(index, 5)
    px = 200 + col * 410
    py = 908 + row * 411
    _click_px(d, px, py)
    time.sleep(1.0)
    _dismiss_modal(d)
    d.see("detail")
    # Bottom variant strip loads slightly after the rest of the page
    if not any(1250 < i.y < 1420 for i in d.last_items):
        time.sleep(0.6)
        d.see("detail_retry")


def extract_detail(d: AppDriver, run_dir: Path, idx: int, history_days: str = "90天") -> dict[str, Any]:
    """Read price, sales, price-history chart and exact 100-unit sale time."""
    items = d.see(f"sku{idx}_detail")
    detail_shot = d.last_shot
    blob = " ".join(i.text for i in items)
    out: dict[str, Any] = {
        "captured_at": now_iso(),
        "detail_raw_text": blob[:4000],
        "evidence": {"detail_shot": str(detail_shot) if detail_shot else None},
        "current_price": None,
        "sales_label_raw": None,
        "sales_count": None,
        "sell_100_time": {"value": None, "unit": None, "method": "unavailable", "formula": None},
        "price_history": [],
        "price_history_source": None,
    }
    # current price ~¥337 at top of detail page; exclude subsidy/coupon banners
    for it in items:
        if it.x > 950 and it.y < 300 and not any(k in it.text for k in ("补贴", "赠你", "券", "省")):
            m = re.search(r"[~～]?¥\s?([0-9][0-9,]*(?:\.[0-9]+)?)", it.text)
            if m and float(m.group(1).replace(",", "")) >= 50:
                out["current_price"] = {"value": float(m.group(1).replace(",", "")),
                                        "currency": "CNY",
                                        "source": "目标 App 商品详情页当前展示价（" + it.text.strip() + "）",
                                        "captured_at": now_iso()}
                break
    # sales label 最近购买（113万+）
    sm = re.search(r"最近购买\s*[（(]\s*([0-9.]+)\s*(万)?\+?\s*[)）]", blob)
    if sm:
        out["sales_label_raw"] = sm.group(0)
        out["sales_count"] = int(round(float(sm.group(1)) * (10000 if sm.group(2) else 1)))
    # average transaction price / release price
    am = re.search(r"成交均价\s*[￥¥]\s?([0-9.]+)", blob)
    if am:
        out["avg_transaction_price"] = float(am.group(1))
    rm = re.search(r"发售价\s*[￥¥]\s?([0-9.]+)", blob)
    if rm:
        out["release_price"] = float(rm.group(1))

    # Open 最近购买 / 购买记录 bottom sheet
    hit = d.find("最近购买")
    if not hit:
        out["sell_100_time"]["formula"] = "详情页未展示购买记录入口"
        return out
    d.click(hit.center[0], hit.center[1])
    sheet_items = d.see(f"sku{idx}_sheet")
    out["evidence"]["sheet_shot"] = str(d.last_shot) if d.last_shot else None

    # Price trend tab (90天 / 30天)
    tab = None
    for it in sheet_items:
        if (history_days in it.text or ("90" in it.text and "天" in it.text)) and 530 < it.y < 620:
            tab = it
            break
    if tab:
        d.click(tab.center[0], tab.center[1])
        chart_items = d.see(f"sku{idx}_chart")
    else:
        chart_items = sheet_items
    chart_shot = d.last_shot
    out["evidence"]["chart_shot"] = str(chart_shot) if chart_shot else None
    if chart_shot:
        dig = digitize(chart_shot, chart_items, TODAY.year, step_days=None, max_points=35, max_date=TODAY)
        if dig["status"] == "digitized" and dig["points"]:
            out["price_history"] = dig["points"]
            out["price_history_source"] = dig["method"] + f"（{history_days}窗口）"
            out["chart_calibration"] = {"y_axis": dig["y_axis"], "x_axis": dig["x_axis"]}

    # Scroll purchase timeline to the last (100th) record
    last_rows: list[dict[str, Any]] = []
    note_100 = False
    for page in range(28):
        cur = d.see(f"sku{idx}_hist{page:02d}")
        texts = [i.text for i in cur]
        note_100 = any("最近100条" in t for t in texts)
        # rows with relative time, sorted by y
        from .sales_velocity import read_rows
        last_rows = read_rows(d)
        if note_100:
            break
        d.drag(1000, 1450, 1000, 650, steps=25)
    if last_rows:
        last = last_rows[-1]
        last_shot = d.last_shot
        out["evidence"]["timeline_tail_shot"] = str(last_shot) if last_shot else None
        out["timeline_tail"] = {"last_record": last, "explicit_100_note": note_100}
        if note_100 and last.get("time_raw"):
            out["sell_100_time"] = {
                "value": last["value"],
                "unit": last["unit"],
                "method": "app_detail_exact",
                "formula": f"目标 App 商品详情页「购买记录」明确标注『仅展示最近100条购买记录』，第100条成交时间为『{last['time_raw']}』（采样于 {now_iso()}）",
                "raw_fields": [last["time_raw"], "仅展示最近100条购买记录"],
                "source": "目标电商 App 商品详情页 → 最近购买 → 购买记录",
            }
        elif last.get("time_raw"):
            out["sell_100_time"] = {
                "value": last["value"],
                "unit": last["unit"],
                "method": "app_timeline_partial",
                "formula": f"购买记录滚动到底部，末条可见成交时间『{last['time_raw']}』（未出现100条标注，仅供参考）",
                "raw_fields": [last["time_raw"]],
            }
    _close_sheet(d)
    return out


def run_collection(brand: str, top: int = 10, out_dir: Path | None = None) -> dict[str, Any]:
    run_dir = out_dir or (RUNS / f"{brand.lower().replace(' ', '_')}_{date.today().isoformat()}")
    run_dir.mkdir(parents=True, exist_ok=True)
    d = AppDriver(run_dir=run_dir)
    d.activate()
    results = search_brand(d, brand)
    cards = parse_cards(results)
    (run_dir / "cards.json").write_text(json.dumps(cards, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[collector] 识别到 {len(cards)} 张商品卡片，取前 {top} 个")
    skus: list[dict[str, Any]] = []
    for i in range(min(top, len(cards))):
        card = cards[i]
        print(f"[collector] SKU {i+1}: {card['title'][:45]} | {card.get('sales_label_raw')}")
        try:
            open_card(d, i)
            det = extract_detail(d, run_dir, i + 1)
        except Exception as e:
            print(f"[collector] SKU {i+1} 采集失败: {e}")
            det = {"error": str(e), "captured_at": now_iso(), "evidence": {},
                   "current_price": None, "sell_100_time": {"value": None, "unit": None, "method": "unavailable"}}
        sku = {
            "rank": i + 1,
            "title": det.get("title") or card.get("title") or f"{brand} SKU #{i+1}",
            "list_title": card.get("title"),
            "style_code": None,
            "spu_id": None,
            "sales_label_raw": det.get("sales_label_raw") or card.get("sales_label_raw"),
            "sales_count": det.get("sales_count") or card.get("sales_count"),
            "avg_transaction_price": det.get("avg_transaction_price"),
            "release_price": det.get("release_price"),
            "current_price": det.get("current_price") or (
                {"value": card["price"], "currency": "CNY", "source": "目标 App 销量排序列表卡片价"} if card.get("price") else None),
            "sell_100_time": det.get("sell_100_time"),
            "price_history": det.get("price_history", []),
            "price_history_source": det.get("price_history_source"),
            "overseas": {},
            "captured_at": det.get("captured_at"),
            "evidence": det.get("evidence", {}),
            "raw_text": det.get("detail_raw_text"),
            "error": det.get("error"),
        }
        skus.append(sku)
        # go back to sorted results (may need one or two back presses)
        _back(d)
        chk = d.see(f"back_{i+1}")
        if not chk or ("销量" not in " ".join(x.text for x in chk) and "综合" not in " ".join(x.text for x in chk)):
            _back(d)
            d.see(f"back2_{i+1}")
    return {
        "meta": {
            "brand": brand,
            "collected_at": now_iso(),
            "source_app": "目标电商 App Mac 客户端 (com.siwuai.duapp)",
            "method": "macOS GUI RPA（CGEvent + Apple Vision 中文 OCR + 价格曲线像素数字化）",
            "ranking": "目标 App 搜索「销量」排序（页面标注：近90天热销商品）",
            "no_fabrication_policy": "所有数值来自目标电商 App 真实界面或附可点击来源的公开网页；无法核实的字段保持 null/未获取",
            "run_dir": str(run_dir),
        },
        "skus": skus,
    }
