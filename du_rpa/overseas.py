"""Real-source overseas counter price lookup (Japan / Korea / Hong Kong, China).

Policy: NEVER fabricate or infer a price. A price is recorded only when a price
string with the region's currency appears in a fetched, human-visible source page
or in a search-result snippet pointing to a credible retail/department-store URL.
Otherwise price stays None and status is 'unverified'.
"""
from __future__ import annotations

import html
import json
import re
import time
from dataclasses import asdict, dataclass
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

import requests

from .core import DATA, now_iso

TZ = timezone(timedelta(hours=8))
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

REGIONS = {
    "JP": {"label": "日本", "currency": "JPY", "symbol": "¥", "lang": "ja",
           "suffix": "日本 定価 公式 店舗 価格", "allowed": ["dior.com", "isetan", "takashimaya", "mitsukoshi",
                                                   "rakuten", "dior.jp", "ginza", "shiseido", "lounge"]},
    "KR": {"label": "韩国", "currency": "KRW", "symbol": "₩", "lang": "ko",
           "suffix": "한국 공식 가격 백화점", "allowed": ["dior.com", "lotte", "hyundai", "shinsegae",
                                                  "galleria", "29cm", "musinsa"]},
    "HK": {"label": "中国香港", "currency": "HKD", "symbol": "HK$", "lang": "zh-HK",
           "suffix": "香港 專櫃 官方 售價", "allowed": ["dior.com", "lanecrawford", "sogo", "harbourcity",
                                                "ifc", "joyce", "wingon"]},
}

PRICE_PATTERNS = {
    "JP": re.compile(r"(?:¥|￥)\s?([1-9][0-9,]{2,})|(?:[1-9][0-9,]{3,})\s?円"),
    "KR": re.compile(r"(?:₩|KRW)\s?([1-9][0-9,]{2,})|([1-9][0-9,]{3,})\s?원"),
    "HK": re.compile(r"(?:HK\$|HKD\s?|港幣\s?|\$)\s?([1-9][0-9,]{2,}(?:\.[0-9]{2})?)"),
}


@dataclass
class OverseasPrice:
    region: str
    label: str
    currency: str | None = None
    price: float | None = None
    price_text: str | None = None
    store: str | None = None
    url: str | None = None
    snippet: str | None = None
    status: str = "unverified"
    verified_at: str | None = None
    note: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _strip_tags(s: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", " ", s)).replace("\xa0", " ")


def bing_search(query: str, count: int = 10) -> list[dict[str, str]]:
    url = "https://www.bing.com/search?q=" + quote(query) + f"&count={count}&setlang=auto"
    r = requests.get(url, timeout=20, headers={"User-Agent": UA, "Accept-Language": "ja,ko,zh-HK,zh-CN,en;q=0.8"})
    r.raise_for_status()
    blocks = re.findall(r'<li class="b_algo".*?</li>', r.text, flags=re.S)
    out = []
    for b in blocks:
        m = re.search(r'<h2[^>]*>\s*<a[^>]+href="([^"]+)"[^>]*>(.*?)</a>', b, flags=re.S)
        if not m:
            continue
        link = html.unescape(m.group(1))
        title = _strip_tags(m.group(2)).strip()
        snip = re.search(r'<p[^>]*>(.*?)</p>', b, flags=re.S)
        snippet = _strip_tags(snip.group(1)).strip() if snip else ""
        out.append({"url": link, "title": title, "snippet": snippet})
    return out


def extract_price(text: str, region: str) -> tuple[float | None, str | None]:
    m = PRICE_PATTERNS[region].search(text)
    if not m:
        return None, None
    raw = next((g for g in m.groups() if g), None)
    if not raw:
        return None, None
    return float(raw.replace(",", "")), m.group(0)


def _domain_allowed(url: str, region: str, brand_token: str = "") -> bool:
    host = urlparse(url).netloc.lower()
    tokens = list(REGIONS[region]["allowed"])
    if brand_token and len(brand_token) >= 3:
        tokens.append(brand_token.lower())
    return any(tok in host for tok in tokens)


def _fetch_text(url: str, max_bytes: int = 400_000) -> str:
    try:
        r = requests.get(url, timeout=15, headers={"User-Agent": UA})
        if r.status_code != 200:
            return ""
        r.encoding = r.apparent_encoding or r.encoding
        return _strip_tags(r.text[:max_bytes])
    except Exception:
        return ""


def lookup_region(query: str, region: str, verified_cache: dict[str, Any] | None = None) -> OverseasPrice:
    """Try to find a real, verifiable counter price for one region."""
    cfg = REGIONS[region]
    res = OverseasPrice(region=region, label=cfg["label"], currency=cfg["currency"])

    # 1) Prefer agent-verified sources (URL + observed price evidence recorded during research)
    if verified_cache:
        cand = verified_cache.get(region)
        if cand and cand.get("url") and cand.get("price") is not None:
            res.price = float(cand["price"])
            res.currency = cand.get("currency", cfg["currency"])
            res.price_text = cand.get("price_text")
            res.store = cand.get("store")
            res.url = cand["url"]
            res.snippet = cand.get("snippet")
            res.status = "verified"
            res.verified_at = cand.get("verified_at", now_iso())
            res.note = cand.get("note")
            return res

    # 2) Live search: query regional terms + product identifier, prefer official/retailer domains
    q = f'{query} {cfg["suffix"]}'
    try:
        hits = bing_search(q)
    except Exception as e:
        res.note = f"搜索失败: {type(e).__name__}"
        return res

    m_brand = re.search(r"[A-Za-z]{3,}", query)
    brand_token = m_brand.group(0) if m_brand else ""
    candidates = sorted(hits, key=lambda h: (0 if _domain_allowed(h["url"], region, brand_token) else 1))
    for h in candidates[:8]:
        allowed = _domain_allowed(h["url"], region, brand_token)
        text = f'{h["title"]} {h["snippet"]}'
        price, ptext = extract_price(text, region)
        if price is None:
            # Try fetching the page body to confirm a price is genuinely displayed
            body = _fetch_text(h["url"])
            price, ptext = extract_price(body, region)
            text = body[:400] if body else text
        if price is not None:
            res.price = price
            res.price_text = ptext
            res.store = h["title"][:120]
            res.url = h["url"]
            res.snippet = re.sub(r"\s+", " ", text)[:400]
            res.status = "verified" if allowed else "search_snippet"
            res.verified_at = now_iso()
            res.note = "来自公开搜索结果，请点击来源链接复核" if res.status == "search_snippet" else None
            return res
    res.note = "未检索到可核验的公开专柜价格（不做估算）"
    return res


def lookup_all(query: str, verified_cache: dict[str, Any] | None = None,
               delay: float = 0.8) -> dict[str, dict[str, Any]]:
    out = {}
    for region in ("JP", "KR", "HK"):
        out[region] = lookup_region(query, region, verified_cache).to_dict()
        time.sleep(delay)
    return out


def cache_path(brand: str) -> Path:
    return DATA / f"verified_sources_{brand.lower().replace(' ', '_')}.json"


def load_verified_cache(brand: str) -> dict[str, Any]:
    p = cache_path(brand)
    if p.exists():
        return json.loads(p.read_text(encoding="utf-8"))
    return {}


def save_verified_cache(brand: str, cache: dict[str, Any]) -> Path:
    """Persist newly confirmed public source prices for reuse on later runs."""
    p = cache_path(brand)
    p.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
    return p
