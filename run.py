#!/usr/bin/env python3
"""Target app variant-level SKU RPA.

Collects brand top-N products, then for each product the best-selling variant
(color / specification) via the series popup's 销量 sort; reads that variant's
current price, exact time to sell 100 units from the color-filtered purchase
records, its filtered price-trend history, and real-source JP/KR/HK prices.

Examples:
  python3 run.py --brand Dior --top 10
  python3 run.py --brand Nike --top 10 --variants-per-product 2 --live-overseas
  python3 run.py --brand Dior --skip-rpa
  python3 run.py --brand Dior --parent-only   # legacy SPU-level collector
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from du_rpa.assemble import assemble
from du_rpa.apparel_collector import run_apparel_collection
from du_rpa.collector import run_collection
from du_rpa.core import DATA
from du_rpa.dashboard import build_dashboard
from du_rpa.self_check import run_self_check, sync_fields_to_raw
from du_rpa.variant_collector import run_variant_collection

APPAREL_BRANDS = {
    "巴塔哥尼亚", "patagonia", "nike", "耐克", "adidas", "阿迪达斯", "new balance",
    "nb", "始祖鸟", "arc'teryx", "arcteryx", "北面", "the north face", "优衣库",
    "uniqlo", "lululemon", "李宁", "安踏", "斐乐", "fila", "冠军", "champion",
    "哥伦比亚", "columbia", "salomon", "萨洛蒙", "hoka", "昂跑", "on running",
}


def resolve_category(brand: str, category: str) -> str:
    if category in ("cosmetics", "apparel"):
        return category
    return "apparel" if brand.strip().lower() in APPAREL_BRANDS else "cosmetics"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--brand", default="Dior")
    ap.add_argument("--category", choices=("auto", "cosmetics", "apparel"), default="auto",
                    help="商品类目：cosmetics=美妆色号，apparel=服装颜色×尺码，auto=按品牌自动判断")
    ap.add_argument("--top", type=int, default=10, help="品牌销量榜前 N 个商品")
    ap.add_argument("--variants-per-product", type=int, default=10,
                    help="每个商品取系列内销量前 K 个颜色/细分 SKU（默认 10；服装为每个颜色遍历全部尺码）")
    ap.add_argument("--one-size", dest="all_sizes", action="store_false",
                    help="服装仅取每个颜色的热卖尺码第 1 名（旧口径；默认全尺码）")
    ap.add_argument("--max-minutes", type=float, default=None,
                    help="服装采集总时间预算（分钟），用尽即停并保留已采真实数据")
    ap.add_argument("--live-overseas", dest="live_overseas", action="store_true", default=True,
                    help="默认开启：对未在 verified_sources 中核验的日/韩/港专柜价执行实时联网检索")
    ap.add_argument("--no-live-overseas", dest="live_overseas", action="store_false",
                    help="仅使用已核验缓存，不联网检索专柜价")
    ap.add_argument("--overseas-only", action="store_true",
                    help="不跑目标电商 App，仅对已有细分数据重新核验/补齐日/韩/港专柜价")
    ap.add_argument("--skip-rpa", action="store_true", help="跳过目标电商 App 采集，使用已有 raw JSON")
    ap.add_argument("--parent-only", action="store_true", help="使用旧的 SPU 聚合级采集器")
    ap.add_argument("--self-check", dest="self_check", action="store_true", default=True,
                    help="默认开启：采集完成后自检当前价/走势缺失并有上限地定向重采")
    ap.add_argument("--no-self-check", dest="self_check", action="store_false",
                    help="关闭采集后自检重采")
    ap.add_argument("--self-check-max-items", type=int, default=8,
                    help="自检最多定向重采多少条细分 SKU（默认 8）")
    ap.add_argument("--self-check-seconds", type=float, default=180,
                    help="自检重采总时间预算秒数（默认 180，耗尽即停）")
    args = ap.parse_args()

    category = resolve_category(args.brand, args.category)
    variant = not args.parent_only
    suffix = "variant_raw" if variant else "raw"
    raw_path = DATA / f"{args.brand.lower()}_{suffix}.json"
    if args.overseas_only:
        data_path = DATA / f"{args.brand.lower()}_variant_data.json"
        if not data_path.exists():
            raise SystemExit(f"未找到已有细分数据: {data_path}（请先执行一次 RPA 采集）")
        paths = assemble(data_path, brand=args.brand, live_fallback=True, variant=True)
        build_dashboard()
        data = json.loads(paths["json"].read_text(encoding="utf-8"))
        print("\n=== 专柜价核验完成 ===")
        for p in paths.values():
            print("输出:", p)
        for r in ("JP", "KR", "HK"):
            print(f"{r}: {sum(1 for s in data['skus'] if ((s.get('overseas') or {}).get(r) or {}).get('price') is not None)}/{len(data['skus'])}")
        return
    if not args.skip_rpa:
        if variant and category == "apparel":
            raw = run_apparel_collection(args.brand, top=args.top,
                                         variants_per_product=args.variants_per_product,
                                         all_sizes=args.all_sizes,
                                         max_minutes=args.max_minutes)
        else:
            raw = (run_variant_collection(args.brand, top=args.top,
                                          variants_per_product=args.variants_per_product)
                   if variant else run_collection(args.brand, top=args.top))
        raw_path.write_text(json.dumps(raw, ensure_ascii=False, indent=2), encoding="utf-8")
    elif not raw_path.exists():
        raise SystemExit(f"未找到已有采集数据: {raw_path}")

    paths = assemble(raw_path, brand=args.brand, live_fallback=args.live_overseas, variant=variant)
    build_dashboard()
    if variant and args.self_check:
        check = run_self_check(
            paths["json"], args.brand, category,
            max_items=args.self_check_max_items,
            max_seconds=args.self_check_seconds,
            rebuild=True,
        )
        sync_fields_to_raw(raw_path, paths["json"])
        print(f"自检: 重采 {len(check['gui_retry_targets'])} 条 / "
              f"上限 {args.self_check_max_items} 条，预算 {args.self_check_seconds:g}s，"
              f"实际 {check['elapsed_seconds']}s，"
              f"离线补回 价格{len(check['offline_recovered']['patched_price'])}条 / "
              f"走势{len(check['offline_recovered']['patched_trend'])}条，"
              f"审计 runs/{args.brand.lower().replace(' ', '_')}_self_check_audit.json")
    data = json.loads(paths["json"].read_text(encoding="utf-8"))
    print("\n=== 采集完成 ===")
    for p in paths.values():
        print("输出:", p)
    print(f"品牌: {args.brand} | 细分 SKU 数: {len(data['skus'])}")
    for s in data["skus"]:
        t = s.get("sell_100_time") or {}
        cp = s.get("current_price") or {}
        ov = s.get("overseas") or {}
        label = s.get("variant_title") or s.get("title") or ""
        vals = " / ".join(f"{r}:{ov.get(r, {}).get('price')}" for r in ("JP", "KR", "HK"))
        print(f"#{s['rank']:<2} P{s.get('parent_rank','-'):<2} {label[:26]:<28} ¥{cp.get('value')} | "
              f"100件:{t.get('value')}{t.get('unit') or ''} ({t.get('method')}) | "
              f"走势{len(s.get('price_history') or [])}点 | 海外 {vals}")


if __name__ == "__main__":
    main()
