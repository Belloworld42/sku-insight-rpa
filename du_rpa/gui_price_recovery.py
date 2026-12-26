"""Bounded GUI recovery of missing per-size current prices from 立即购买 spec panel.

Only reads real prices shown by the app; never estimates or copies a color-card
price onto a different size. Each recovered value is bound to its screenshot.
"""
from __future__ import annotations

import argparse
import json
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from .apparel_collector import (
    PROMO_TITLE_WORDS, _detail_matches, _find_grid_index, _open_verified_card,
    _read_buy_panel_prices, brand_tokens, matches_brand,
)
from .assemble import assemble
from .collector import _back, parse_cards, search_brand
from .core import AppDriver, DATA, ROOT
from .dashboard import build_dashboard
from .recover_buy_panel_prices import canon_size, color_matches, offline_recover

SIZE_EQUIV = {"3XL": "XXXL", "2XL": "XXL", "XXS": "XXS", "均码": "OS"}
TAIL_SIZE = re.compile(
    r"-(XXXS|XXS|XXXL|XXL|2XL|3XL|XS|XL|S|M|L|OS|均码|\.\.)$", re.I
)


def _norm_size(sz: str | None) -> str:
    u = (sz or "").strip().upper()
    return SIZE_EQUIV.get(u, canon_size(u) if u else "")


def _color_of_row(r: dict[str, Any]) -> str:
    return TAIL_SIZE.sub("", r.get("variant_title") or "") or (r.get("color") or "")


def _size_of_row(r: dict[str, Any]) -> str:
    sz = (r.get("size") or "").strip()
    if sz and sz != "..":
        return sz
    m = TAIL_SIZE.search(r.get("variant_title") or "")
    return m.group(1).lstrip("-") if m else ""


def _title_key(s: str | None) -> str:
    return re.sub(r"\s+", "", (s or "")).lower()


def gui_recover_prices(
    brand: str = "巴塔哥尼亚",
    data_path: Path | None = None,
    only_parents: set[int] | None = None,
    max_minutes: float = 15.0,
    rebuild: bool = True,
    only_colors: set[str] | None = None,
) -> dict[str, Any]:
    data_path = data_path or DATA / f"{brand}_variant_data.json"
    full = json.loads(data_path.read_text(encoding="utf-8"))
    out_dir = ROOT / "runs/pat_gui_price_recovery_20261226"
    out_dir.mkdir(parents=True, exist_ok=True)
    started = time.monotonic()
    d = AppDriver(run_dir=out_dir)
    d.activate()
    tokens = brand_tokens(brand)
    cards = parse_cards(search_brand(d, brand))
    for attempt in range(3):
        valid = [c for c in cards if matches_brand(c.get("title", ""), tokens)
                 and not any(p in c.get("title", "") for p in PROMO_TITLE_WORDS)]
        if len(valid) >= 9:
            break
        time.sleep(0.7)
        cards = parse_cards(d.see(f"resync{attempt}", retries=2))
    valid = [c for c in cards if matches_brand(c.get("title", ""), tokens)
             and not any(p in c.get("title", "") for p in PROMO_TITLE_WORDS)][:10]
    (out_dir / "parent_cards.json").write_text(json.dumps(valid, ensure_ascii=False, indent=2), encoding="utf-8")

    filled = 0
    visited: list[dict[str, Any]] = []
    def _save_audit() -> None:
        (out_dir / "result.json").write_text(json.dumps({
            "at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "filled": filled, "visited": visited,
        }, ensure_ascii=False, indent=2), encoding="utf-8")

    # Map dataset parent_rank -> live card index by exact product title.
    # The live 销量 order can shift between runs; rank index alone is unsafe.
    live_by_title = {_title_key(c.get("title")): (idx, c) for idx, c in enumerate(valid)}
    parent_titles: dict[int, str] = {}
    for r in full["skus"]:
        pr = int(r.get("parent_rank") or 0)
        if r.get("parent_title"):
            parent_titles[pr] = r["parent_title"]
    ordered_targets = []
    for pr in sorted(parent_titles):
        if only_parents is not None and pr not in only_parents:
            continue
        hit = live_by_title.get(_title_key(parent_titles[pr]))
        if hit:
            ordered_targets.append((pr, parent_titles[pr], hit[0], hit[1]))
        else:
            print(f"  [p{pr}] 当前搜索结果未找到完全同名商品『{parent_titles[pr]}』，跳过以防串品", flush=True)

    for parent_rank, title, idx, card in ordered_targets:
        if (time.monotonic() - started) / 60 >= max_minutes:
            print("[gui_price_recovery] 时间预算用尽", flush=True)
            break
        tag = f"p{parent_rank}"
        if not _open_verified_card(d, brand, idx, title, tokens, tag):
            print(f"  [{tag}] 详情页校验失败，跳过", flush=True)
            continue
        needed = [r for r in full["skus"]
                  if int(r.get("parent_rank") or 0) == parent_rank
                  and (r.get("current_price") or {}).get("value") is None
                  and _size_of_row(r)]
        colors = list(dict.fromkeys(_color_of_row(r) for r in needed))
        if only_colors is not None:
            colors = [c for c in colors if c in only_colors]
            if not colors:
                continue
        print(f"[{tag}] {title[:40]} | 需补 {len(needed)} 条 / {len(colors)} 个颜色", flush=True)
        for col in colors:
            if (time.monotonic() - started) / 60 >= max_minutes:
                break
            got = _read_buy_panel_prices(d, f"{tag}_price", col)
            prices = got.get("prices") or {}
            shot = got.get("shot")
            err = got.get("error")
            print(f"  {col}: {prices} {('ERR:' + err) if err else ''}", flush=True)
            visited.append({"parent": parent_rank, "color": col,
                            "selected_color": got.get("selected_color"),
                            "prices": prices, "shot": shot, "error": err})
            if not prices:
                continue
            price_by_size = {_norm_size(k): v for k, v in prices.items() if v is not None}
            for r in needed:
                if not color_matches(_color_of_row(r), col):
                    continue
                sz = _norm_size(_size_of_row(r))
                if sz not in price_by_size:
                    continue
                if (r.get("current_price") or {}).get("value") is not None:
                    continue
                r["current_price"] = {
                    "value": price_by_size[sz],
                    "currency": "CNY",
                    "source": f"得物 App「立即购买」规格面板 颜色『{got.get('selected_color') or col}』尺码 {r.get('size')} 独立展示价",
                    "captured_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                }
                r.pop("current_price_note", None)
                r["price_scope_warning"] = False
                if shot:
                    r.setdefault("evidence", {})["buy_panel_shot"] = shot
                filled += 1
            data_path.write_text(json.dumps(full, ensure_ascii=False, indent=2), encoding="utf-8")
            _save_audit()
        for _ in range(4):
            chk = d.see(f"{tag}_back{_}", retries=1)
            if _find_grid_index(d, title) is not None and "立即购买" not in " ".join(i.text for i in chk):
                break
            _back(d)
        else:
            search_brand(d, brand)

    full.setdefault("meta", {})["gui_price_recovery_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    full["meta"]["gui_price_recovery_note"] = (
        f"定向 GUI 读取「立即购买」规格面板逐尺码独立价，补回 {filled} 条缺失当前价；"
        "价格均绑定真实截图，¥--/缺货保持空值。"
    )
    data_path.write_text(json.dumps(full, ensure_ascii=False, indent=2), encoding="utf-8")
    built = assemble(data_path, brand=brand, live_fallback=False, variant=True) if rebuild else {}
    dashboard = build_dashboard() if rebuild else None
    return {
        "filled": filled,
        "visited": len(visited),
        "budget_exceeded": (time.monotonic() - started) / 60 >= max_minutes,
        "audit": str(out_dir / "result.json"),
        "built": {k: str(v) for k, v in built.items()},
        "dashboard": str(dashboard) if dashboard else None,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--brand", default="巴塔哥尼亚")
    ap.add_argument("--data", type=Path, default=None)
    ap.add_argument("--parents", type=int, nargs="*", default=None)
    ap.add_argument("--max-minutes", type=float, default=15.0)
    ap.add_argument("--colors", type=str, nargs="*", default=None)
    ap.add_argument("--no-rebuild", action="store_true")
    args = ap.parse_args()
    print(json.dumps(gui_recover_prices(
        args.brand, args.data, set(args.parents) if args.parents else None,
        args.max_minutes, not args.no_rebuild,
        set(args.colors) if args.colors else None,
    ), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
