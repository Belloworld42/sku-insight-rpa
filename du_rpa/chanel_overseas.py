"""Verified overseas counter prices for the Chanel top-10 variant dataset.

Every price below comes from a real, clickable source retrieved on 2026-12-25.
Regions without a publicly verifiable official / official-channel price stay
``price: null`` with an explicit reason -- no estimation or reseller pricing.

Parent title corrections (P5/P6/P7/P9) are based on the real variant popup
screenshots audited in chanel_finalize.py: the parent card titles drifted during
navigation, while the corrected variant shade/volume names identify the actual
CHANEL product families (LES BEIGES, ROUGE ALLURE, CHANCE, BLEU DE CHANEL).
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .assemble import REGION_ORDER, VARIANT_SCOPE_NOTE, write_csv
from .core import DATA, ROOT, now_iso
from .dashboard import build_dashboard
from .ui_builder import build_html

VERIFIED_AT = "2026-12-25T19:30:00+08:00"
REGION_LABEL = {"JP": "日本", "KR": "韩国", "HK": "中国香港"}
REGION_CURRENCY = {"JP": "JPY", "KR": "KRW", "HK": "HKD"}

# Parent titles corrected from the audited variant shades/volumes.
PARENT_TITLE_FIX = {
    5: "CHANEL 米色时尚眼部彩盘 LES BEIGES EYESHADOW PALETTE",
    6: "CHANEL 炫亮魅力唇膏 ROUGE ALLURE 闪漾亮泽唇膏",
    7: "CHANEL 邂逅系列香水 CHANCE",
    9: "CHANEL 蔚蓝男士香水 BLEU DE CHANEL",
}

KR_UNAVAILABLE_NOTE = (
    "CHANEL 韩国官网价格需会员登录，无可引用的公开明码页面；"
    "未采纳第三方代购/折扣站报价，保持未获取（不估算）"
)
FRAGRANCE_UNAVAILABLE_NOTE = (
    "香港官网仅标注「起价」（CHANCE EAU TENDRE EDT 起 HKD 715、"
    "BLEU DE CHANEL EDT 起 HKD 760），未按 35ml/50ml/100ml 具体规格明码；"
    "官网同系列具体容量价需登录后查看，不做估算"
)

# Verified public prices, keyed by parent_rank.
VERIFIED: dict[int, dict[str, Any]] = {
    1: {
        "canonical": "LE ROUGE DUO ULTRA TENUE 香奈儿双效持色唇釉（8ml，174 ENDLESS PINK 等 19 色）",
        "JP": {
            "currency": "JPY",
            "price": 5700,
            "price_text": "5,700日元（免税）",
            "store": "成田机场免税店 Fa-So-La SHOPS 官网 · CHANEL 双效持色唇釉 8ML",
            "url": "https://www.fasola-shop.com/zh-CN/boutique/chanel/itemdetail.aspx?sCD=5503143793",
            "snippet": "免税价格 5,700日元；规格 8ML；可选颜色含 174 ENDLESS PINK、182 LIGHT BROWN、186 PINK NUDE、154 INTENSE CARAMEL",
            "status": "verified",
            "note": "日本机场免税店官网价（非日本市区百货专柜定价，存在渠道价差）",
            "verified_at": VERIFIED_AT,
        },
        "HK": {
            "currency": "HKD",
            "price": 400,
            "price_text": "HKD 400",
            "store": "CHANEL 香港官网 · LE ROUGE DUO ULTRA TENUE 极致持久亮色两用唇彩（Ref.175174）",
            "url": "https://chanel.com/hk-zh/makeup/lips/c/5x1x1/page-2",
            "snippet": "LE ROUGE DUO ULTRA TENUE 極致持久亮色兩用唇彩 編號175174，19 個可選顏色，HKD 400；174 - ENDLESS PINK HKD 400（Ref.175174）",
            "status": "verified",
            "note": "中国香港官方官网标价，全色系统一 HKD 400（含 174/154/182/186/188/69/192/176/40/196）",
            "verified_at": VERIFIED_AT,
        },
    },
    2: {
        "canonical": "LA MOUSSE 山茶花洁面乳 150ml（新版 Camellia Cleansing Cream-to-Foam，Ref.133225）",
        "JP": {
            "currency": "JPY",
            "price": 8470,
            "price_text": "¥8,470（税込）",
            "store": "日本媒体转引 CHANEL 官方新品发布 · LA MOUSSE 150mL 发售价",
            "url": "https://news.mixi.jp/view_news.pl?id=8371811&media_id=63",
            "snippet": "「シャネル(CHANEL)」が洗顔フォームを刷新し、「ラ ムース」(150mL 8470円)として7月4日に発売する",
            "status": "verified",
            "note": "日本 150mL 官方发售价（含税，媒体转引官方发布）；另成田/关西机场免税店官网 150mL 为 ¥7,800（https://www.kixdutyfree.jp/en/brand-product-list?brandid=chanel&cgid=cleansers-makeup-removers），75mL 未按规格逐一核验",
            "verified_at": VERIFIED_AT,
        },
        "HK": {
            "currency": "HKD",
            "price": 475,
            "price_text": "HKD 475",
            "store": "CHANEL 香港官网 · LA MOUSSE Camellia Cleansing Cream-to-Foam 150ml（Ref.133225）",
            "url": "https://www.chanel.cn/hk-en/makeup/p/185270/c/6x2x30",
            "snippet": "LA MOUSSE CAMELLIA CLEANSING CREAM-TO-FOAM Ref. 133225 — HKD 475",
            "status": "verified",
            "note": "中国香港官方官网 150ml 标价；75ml 及老版/两支护套装未按规格逐一核验",
            "verified_at": VERIFIED_AT,
        },
    },
    5: {
        "canonical": "LES BEIGES EYESHADOW PALETTE 香奈儿米色时尚眼部彩盘（五色眼影，Ref.184189/184199）",
        "HK": {
            "currency": "HKD",
            "price": 620,
            "price_text": "HKD 620",
            "store": "CHANEL 香港官网 · LES BEIGES EYESHADOW PALETTE（SOFT，Ref.184199）",
            "url": "https://www.chanel.com/hk-en/makeup/chanel-beauty-book/look-this-way/5x1x4x35",
            "snippet": "LES BEIGES EYESHADOW PALETTE HEALTHY GLOW NATURAL EYESHADOW PALETTE Ref. 184199 — SOFT — HKD 620",
            "status": "verified",
            "note": "中国香港官网 SOFT 色号标价；同系列 WARM/TENDER/DEEP/GOLDEN/LIGHT/MEDIUM 按系列映射，未按每色逐一核验",
            "verified_at": VERIFIED_AT,
        },
    },
    6: {
        "canonical": "ROUGE ALLURE 香奈儿炫亮魅力唇膏（Luminous Intense Lip Colour，3.5g，Ref.160211）",
        "HK": {
            "currency": "HKD",
            "price": 400,
            "price_text": "HKD 400",
            "store": "CHANEL 香港官网 · ROUGE ALLURE 閃漾亮澤唇膏（Ref.160211）",
            "url": "https://chanel.com/hk-zh/makeup/lips/c/5x1x1/page-2",
            "snippet": "ROUGE ALLURE 閃漾亮澤唇膏 編號160211，12 個可選顏色，HKD 400；内地官网同编号含 211 - SUBTILE、196 - À DEMI-MOT、209 - ALTER EGO、212 - CARACTÈRE、206 - ILLUSION、176 - INDÉPENDANTE、99 - PIRATE、152 - INSAISISSABLE",
            "status": "verified",
            "note": "中国香港官方官网标价，同系列色号统一 HKD 400（含 211/209/196/212/206/176/99/152/54）",
            "verified_at": VERIFIED_AT,
        },
    },
}


def _overseas_entry(parent_rank: int, region: str) -> dict[str, Any]:
    entry = VERIFIED.get(parent_rank, {})
    cand = entry.get(region)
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
            "scope_note": VARIANT_SCOPE_NOTE,
            "verified_at": cand.get("verified_at"),
            "source_type": "verified_web_research",
        }
    if parent_rank in (7, 9) and region == "HK":
        note = FRAGRANCE_UNAVAILABLE_NOTE
    elif parent_rank in (7, 9):
        note = KR_UNAVAILABLE_NOTE if region == "KR" else (
            "日本官网价需登录后查看，机场免税店仅有日元免税价而非市区专柜定价；不做估算"
        )
    else:
        note = KR_UNAVAILABLE_NOTE if region == "KR" else "未检索到可核验的公开专柜价格（不做估算）"
    return {
        "region": region,
        "label": REGION_LABEL[region],
        "currency": REGION_CURRENCY[region],
        "price": None,
        "status": "unverified",
        "note": note,
    }


def apply() -> dict[str, Any]:
    path = DATA / "chanel_variant_data.json"
    doc = json.loads(path.read_text(encoding="utf-8"))
    for sku in doc["skus"]:
        pr = int(sku["parent_rank"])
        if pr in PARENT_TITLE_FIX:
            sku["parent_title"] = PARENT_TITLE_FIX[pr]
        if VERIFIED.get(pr):
            sku["canonical"] = VERIFIED[pr]["canonical"]
        sku["overseas"] = {r: _overseas_entry(pr, r) for r in REGION_ORDER}
    doc["meta"]["overseas_policy"] = (
        "日本/韩国/中国香港专柜价格均附可点击真实来源链接；按所属商品同款/同系列映射，"
        "并在 scope_note 中注明未按具体细分色号逐一核验；免税价与市区专柜价在 note 中区分；"
        "无法核验或官网仅显示起价的地区保持 price=null 并标注原因，绝不估算或编造。"
    )
    doc["meta"]["overseas_verified_at"] = VERIFIED_AT
    doc["meta"]["overseas_source_script"] = "du_rpa/chanel_overseas.py"

    cache = {}
    for pr, entry in VERIFIED.items():
        c: dict[str, Any] = {"canonical": entry["canonical"]}
        for r in REGION_ORDER:
            if entry.get(r, {}).get("price") is not None:
                c[r] = {k: v for k, v in entry[r].items() if k != "verified_at"} | {"verified_at": entry[r].get("verified_at")}
        cache[str(pr)] = c
    (DATA / "verified_sources_chanel.json").write_text(
        json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    write_csv(doc, DATA / "chanel_variant_data.csv")
    build_html(doc, ROOT / "chanel_variant_data_report.html", ROOT)
    build_dashboard(ROOT / "index.html")
    got = sum(1 for s in doc["skus"] if any((s.get("overseas") or {}).get(r, {}).get("price") is not None for r in REGION_ORDER))
    return {
        "skus": len(doc["skus"]),
        "with_overseas": got,
        "by_region": {
            r: sum(1 for s in doc["skus"] if (s.get("overseas") or {}).get(r, {}).get("price") is not None)
            for r in REGION_ORDER
        },
    }


if __name__ == "__main__":
    print(json.dumps(apply(), ensure_ascii=False))
