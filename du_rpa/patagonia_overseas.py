"""Verified overseas counter prices for the 巴塔哥尼亚 (Patagonia) top-10 variant dataset.

Every price below comes from a real, clickable page retrieved/verified on 2026-12-25:
- 中国香港：patagonia.com.hk 官方线上商店商品页 / 集合页（港币明码，Shopify 商品数据复核）
- 日本：stores.patagonia.jp 官方门店目录所列授权店 / 百货专柜日元标价，及日本正规取扱店官网
- 韩国：patagonia.co.kr 价格由前端脚本动态加载，无可引用的公开明码，全部保持 price=null 并写明原因

服装按所属母商品款式同款/同系列映射，scope_note 明确未按具体颜色×尺码逐一核验；
不采纳二手平台、代购或折扣转售价，不做任何估算或编造。
"""
from __future__ import annotations

import json
from typing import Any

from .assemble import APPAREL_SCOPE_NOTE, REGION_ORDER, write_csv
from .core import DATA, ROOT, now_iso
from .dashboard import build_dashboard
from .ui_builder import build_html

VERIFIED_AT = "2026-12-25T19:40:00+08:00"
REGION_LABEL = {"JP": "日本", "KR": "韩国", "HK": "中国香港"}
REGION_CURRENCY = {"JP": "JPY", "KR": "KRW", "HK": "HKD"}

KR_UNAVAILABLE_NOTE = (
    "韩国官网（patagonia.co.kr）价格由前端脚本动态加载，无可引用的公开明码页面；"
    "未采纳代购/二手/折扣站报价，保持未获取（不估算）"
)

VERIFIED: dict[int, dict[str, Any]] = {
    1: {
        "canonical": "Patagonia Men's Better Sweater® Fleece Jacket（Style 25528，Stonewash/STH 等配色）",
        "HK": {
            "currency": "HKD",
            "price": 1450,
            "price_text": "HK$1,450.00",
            "store": "Patagonia 中国香港官方线上商店 · Men's Better Sweater® Fleece Jacket 25528-STH",
            "url": "https://www.patagonia.com.hk/products/mens-better-sweater-jacket-25528-sth",
            "snippet": "Men's Better Sweater® Fleece Jacket - Stonewash，Style No. 25528，Sale price HK$1,450.00",
            "status": "verified",
            "note": "目标 App 详情页主货号 25528，与官网同款；官网为同款全色统一标价，未按 XL 尺码单独区分。",
            "verified_at": VERIFIED_AT,
        },
    },
    2: {
        "canonical": "Patagonia Men's R1® Air Fleece Jacket（Style 40275，Pelican/PLCN 等配色）",
        "JP": {
            "currency": "JPY",
            "price": 23100,
            "price_text": "23,100円(税込)",
            "store": "日本 Patagonia 正规取扱店 TANGRAM ONLINE SHOP（Pelican 配色，非品牌直营）",
            "url": "https://tangram-shop.com/index.html",
            "snippet": "【パタゴニア】メンズ・R1 エア・ジャケット【カラー Pelican】SP26 正規取扱店 23,100円(税込)",
            "status": "verified_authorized_retailer",
            "note": "Pelican 与目标 App 色号 PLCN 对应；为日本授权经销零售价而非品牌直营专柜价，已在渠道注明。",
            "verified_at": "2026-12-24",
        },
        "HK": {
            "currency": "HKD",
            "price": 1450,
            "price_text": "HK$1,450.00",
            "store": "Patagonia 中国香港官方线上商店 · Men's R1® Air Fleece Jacket 40275-PLCN",
            "url": "https://www.patagonia.com.hk/products/mens-r1-air-fleece-jacket-40275-plcn",
            "snippet": "Men's R1® Air Fleece Jacket - Pelican，Sale price HK$1,450.00",
            "status": "verified",
            "note": "同款官方标价，未按具体色号/尺码逐一核验。",
            "verified_at": VERIFIED_AT,
        },
    },
    3: {
        "canonical": "Patagonia Men's Long-Sleeved P-6 Logo Responsibili-Tee®（Style 38518，Black/WHI/NENA 等配色）",
        "HK": {
            "currency": "HKD",
            "price": 520,
            "price_text": "HK$520.00",
            "store": "Patagonia 中国香港官方线上商店 · Men's Long-Sleeved P-6 Logo Responsibili-Tee® 38518-BLK",
            "url": "https://www.patagonia.com.hk/products/copy-of-mens-long-sleeved-p-6-logo-responsibili-tee-r-38518-blk",
            "snippet": "Men's Long-Sleeved P-6 Logo Responsibili-Tee® - Black，Style No. 38518，Sale price HK$520.00",
            "status": "verified",
            "note": "目标 App 标题「Responsibili-Tee P-6 美式复古经典Logo印花宽松圆领长袖运动T恤」与官网 38518 长袖款对应；同款全色统一标价，未按尺码逐一核验。",
            "verified_at": VERIFIED_AT,
        },
    },
    4: {
        "canonical": "Patagonia Men's Down Sweater™ Jacket（Style 84675，800 蓬鹅绒）",
        "JP": {
            "currency": "JPY",
            "price": 39600,
            "price_text": "¥39,600 JPY",
            "store": "日本 Patagonia 官方门店目录 TWO PEDAL（大阪府東大阪市）· Men's Down Sweater 84675",
            "url": "https://stores.patagonia.jp/shop/389109/two-pedal",
            "snippet": "PATAGONIA - Men's Down Sweater（Style 84675）¥39,600 JPY In Stock",
            "status": "verified",
            "note": "Patagonia 日本官方门店目录（stores.patagonia.jp）列示的授权零售店含税定价，非品牌直营门店；未按具体色号/尺码区分。",
            "verified_at": VERIFIED_AT,
        },
        "HK": {
            "currency": "HKD",
            "price": 2490,
            "price_text": "HK$2,490.00",
            "store": "Patagonia 中国香港官方线上商店 · Men's Down Sweater™ Jacket",
            "url": "https://www.patagonia.com.hk/collections/mens",
            "snippet": "Men's Down Sweater™ Jacket Sale price HK$2,490.00",
            "status": "verified",
            "note": "目标 App 标题「800蓬鹅绒保暖羽绒服」，与 Down Sweater Jacket 800 蓬规格对应；同款官方标价，未按具体色号/尺码逐一核验。",
            "verified_at": "2026-12-24",
        },
    },
    5: {
        "canonical": "Patagonia Men's R2® TechFace Jacket（Style 83627，Black/May Grey 等配色）",
        "HK": {
            "currency": "HKD",
            "price": 1850,
            "price_text": "HK$1,850.00",
            "store": "Patagonia 中国香港官方线上商店 · Men's R2® TechFace Jacket 83627-BLK",
            "url": "https://www.patagonia.com.hk/products/mens-r2-techface-jacket-83627-blk",
            "snippet": "Men's R2® TechFace Jacket - Black，Style No. 83627，Sale price HK$1,850.00",
            "status": "verified",
            "note": "目标 App 标题「R2 TechFace 锁温保暖防风防雨立领抓绒衣」与官网 83627 同款；同款官方标价，未按颜色×尺码逐一核验。",
            "verified_at": VERIFIED_AT,
        },
    },
    6: {
        "canonical": "Patagonia Men's Better Sweater® Fleece Vest（Style 25882，Black/STH/NENA 等配色）",
        "JP": {
            "currency": "JPY",
            "price": 19800,
            "price_text": "¥19,800 JPY",
            "store": "日本 Patagonia 官方门店目录 SORA 大阪高島屋店 · Men's Better Sweater Vest 25882",
            "url": "https://stores.patagonia.jp/shop/390914/sora-%E5%A4%A7%E9%98%AA%E9%AB%98%E5%B3%B6%E5%B1%8B%E5%BA%97",
            "snippet": "SORA 大阪高島屋店（大阪高島屋6F）Men's Better Sweater Vest ¥19,800 JPY In Stock",
            "status": "verified",
            "note": "Patagonia 日本官方门店目录列示的百货专柜含税定价，目标 App 详情页主货号 25882-服 与官网同款。",
            "verified_at": VERIFIED_AT,
        },
        "HK": {
            "currency": "HKD",
            "price": 1150,
            "price_text": "HK$1,150.00",
            "store": "Patagonia 中国香港官方线上商店 · Men's Better Sweater® Fleece Vest 25882-BLK",
            "url": "https://www.patagonia.com.hk/products/mens-better-sweater-vest-25882-blk",
            "snippet": "Men's Better Sweater® Fleece Vest - Black，Style No. 25882，Sale price HK$1,150.00",
            "status": "verified",
            "note": "目标 App 详情页主货号 25882-服 与官网同款；同款官方标价，未按颜色×尺码逐一核验。",
            "verified_at": VERIFIED_AT,
        },
    },
    7: {
        "canonical": "Patagonia 100% 再生聚酯纤维绒线帽（官网同材质款 Everyday Beanie 33431 / Fisherman's Rolled Beanie 29105）",
        "HK": {
            "currency": "HKD",
            "price": 390,
            "price_text": "HK$390.00",
            "store": "Patagonia 中国香港官方线上商店 · Everyday Beanie 33431 / Fisherman's Rolled Beanie 29105",
            "url": "https://www.patagonia.com.hk/products/everyday-beanie-33431-brmb",
            "snippet": "Everyday Beanie - Berm Brown，Style No. 33431，100% recycled polyester beanie yarn，Sale price HK$390.00；Fisherman's Rolled Beanie 29105 同为 HK$390.00",
            "status": "verified",
            "note": "目标 App 页标注「品牌Logo 再生聚酯纤维 绒线帽」但未给主货号；官网两款 100% 再生聚酯绒线帽统一 HK$390，按同材质同品类官方定价映射，未按具体织唛配色逐一核验。",
            "verified_at": VERIFIED_AT,
        },
    },
    8: {
        "canonical": "Patagonia Men's R1® Air Fleece Crewneck（Style 40236，BLK/PLCN/SMDB 等配色）",
        "JP": {
            "currency": "JPY",
            "price": 17050,
            "price_text": "¥17,050 JPY",
            "store": "日本 Patagonia 官方门店目录 STRIDE LAB 福岡 · Men's R1 Air Crew 40236",
            "url": "https://stores.patagonia.jp/shop/323769/stride-lab%E7%A6%8F%E5%B2%A1",
            "snippet": "PATAGONIA - Men's R1 Air Crew（Style 40236）¥17,050 JPY In Stock",
            "status": "verified",
            "note": "Patagonia 日本官方门店目录列示的授权零售店含税定价；与目标 App「R1 Air FW25 圆领长袖抓绒衣」款号 40236 及配色 PLCN/SMDB 对应。",
            "verified_at": VERIFIED_AT,
        },
        "HK": {
            "currency": "HKD",
            "price": 950,
            "price_text": "HK$950.00",
            "store": "Patagonia 中国香港官方线上商店 · Men's R1® Air Fleece Crewneck 40236-PLCN",
            "url": "https://www.patagonia.com.hk/products/mens-r1-air-fleece-crewneck-40236-plcn",
            "snippet": "Men's R1® Air Fleece Crewneck - Pelican，Style No. 40236，Sale price HK$950.00",
            "status": "verified",
            "note": "官网 40236 含 BLK/PLCN/SMDB 配色，与目标 App 细分色号一致；同款全色统一标价，未按尺码逐一核验。",
            "verified_at": VERIFIED_AT,
        },
    },
    9: {
        "canonical": "Patagonia Men's Classic Retro-X® Fleece Jacket（Style 23057，NAT/DNAT 拼色）",
        "JP": {
            "currency": "JPY",
            "price": 38500,
            "price_text": "¥38,500 JPY",
            "store": "日本 Patagonia 官方门店目录 TWO PEDAL（大阪府東大阪市）· Men's Classic Retro-X Fleece Jacket 23057",
            "url": "https://stores.patagonia.jp/shop/389109/two-pedal",
            "snippet": "PATAGONIA - Men's Classic Retro-X Fleece Jacket（Style 23057）¥38,500 JPY In Stock",
            "status": "verified",
            "note": "Patagonia 日本官方门店目录列示的授权零售店含税定价，目标 App 详情页主货号 23057-服 与官网同款。",
            "verified_at": VERIFIED_AT,
        },
        "HK": {
            "currency": "HKD",
            "price": 2250,
            "price_text": "HK$2,250.00",
            "store": "Patagonia 中国香港官方线上商店 · Men's Classic Retro-X® Fleece Jacket 23057-DNLC",
            "url": "https://www.patagonia.com.hk/products/mens-classic-retro-x-fleece-jacket-23057-dnlc",
            "snippet": "Men's Classic Retro-X® Fleece Jacket - Dark Natural w/Cobalt Blue，Style No. 23057，Sale price HK$2,250.00",
            "status": "verified",
            "note": "目标 App 详情页主货号 23057-服、自然色/深自然色拼色与官网 23057 对应；同款官方标价，未按具体拼色逐一核验。",
            "verified_at": VERIFIED_AT,
        },
    },
}

JP_UNAVAILABLE_NOTES = {
    1: "日本官方门店库存页列有 Men's Better Sweater Jacket（25528），但未显示可核验的日元明码，未采纳二手/代购标价（不估算）",
    3: "未检索到该款长袖 Responsibili-Tee（38518）在日本官方/授权店的可核验日元明码，未采纳代购价（不估算）",
    5: "未检索到 Men's R2 TechFace Jacket（83627）在日本官方/授权店的可核验日元明码（不估算）",
    7: "未检索到该再生聚酯绒线帽在日本官方/授权店的可核验日元明码（不估算）",
}


def _overseas_entry(parent_rank: int, region: str) -> dict[str, Any]:
    cand = VERIFIED.get(parent_rank, {}).get(region)
    if cand and cand.get("price") is not None:
        return {
            "region": region,
            "label": REGION_LABEL[region],
            "currency": cand["currency"],
            "price": cand["price"],
            "price_text": cand.get("price_text"),
            "store": cand.get("store"),
            "url": cand.get("url"),
            "snippet": cand.get("snippet"),
            "status": cand.get("status", "verified"),
            "note": cand.get("note"),
            "scope_note": APPAREL_SCOPE_NOTE,
            "verified_at": cand.get("verified_at"),
            "source_type": "verified_web_research",
        }
    if region == "KR":
        note = KR_UNAVAILABLE_NOTE
    elif region == "JP":
        note = JP_UNAVAILABLE_NOTES.get(parent_rank, "未检索到可核验的公开日元专柜价格（不做估算）")
    else:
        note = "未检索到可核验的公开港币专柜价格（不做估算）"
    return {
        "region": region,
        "label": REGION_LABEL[region],
        "currency": REGION_CURRENCY[region],
        "price": None,
        "status": "unverified",
        "note": note,
    }


def apply() -> dict[str, Any]:
    path = DATA / "巴塔哥尼亚_variant_data.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    for sku in doc["skus"]:
        pr = int(sku.get("parent_rank") or sku.get("rank"))
        if VERIFIED.get(pr, {}).get("canonical"):
            sku["canonical"] = VERIFIED[pr]["canonical"]
        sku["overseas"] = {r: _overseas_entry(pr, r) for r in REGION_ORDER}
    doc["meta"]["overseas_policy"] = (
        "日本/韩国/中国香港专柜价格均附可点击真实来源链接；按所属服装款式同款/同系列映射，"
        "并在 scope_note 中注明未按具体颜色×尺码逐一核验；日本官方门店目录列示的授权店/百货专柜价"
        "与品牌直营价在 note 中区分；无法核验的地区保持 price=null 并标注原因，绝不估算或编造。"
    )
    doc["meta"]["overseas_verified_at"] = VERIFIED_AT
    doc["meta"]["overseas_source_script"] = "du_rpa/patagonia_overseas.py"
    doc["meta"]["overseas_assembled_at"] = now_iso()

    cache: dict[str, Any] = {}
    for pr, entry in VERIFIED.items():
        c: dict[str, Any] = {"canonical": entry["canonical"]}
        for r in REGION_ORDER:
            if entry.get(r, {}).get("price") is not None:
                c[r] = dict(entry[r])
        cache[str(pr)] = c
    (DATA / "verified_sources_巴塔哥尼亚.json").write_text(
        json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    write_csv(doc, DATA / "巴塔哥尼亚_variant_data.csv")
    build_html(doc, ROOT / "巴塔哥尼亚_variant_data_report.html", ROOT)
    build_dashboard(ROOT / "index.html")
    by_region = {
        r: sum(1 for s in doc["skus"] if (s.get("overseas") or {}).get(r, {}).get("price") is not None)
        for r in REGION_ORDER
    }
    return {
        "skus": len(doc["skus"]),
        "with_any_overseas": sum(1 for s in doc["skus"] if any(
            (s.get("overseas") or {}).get(r, {}).get("price") is not None for r in REGION_ORDER
        )),
        "by_region": by_region,
        "by_parent": {
            str(pr): {r: _overseas_entry(pr, r)["price"] for r in REGION_ORDER}
            for pr in sorted(VERIFIED)
        },
    }


if __name__ == "__main__":
    print(json.dumps(apply(), ensure_ascii=False, indent=2))
