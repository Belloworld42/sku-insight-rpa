"""Build the read-only external sharing copy of the results page.

The interactive console depends on the local RPA backend (port 8765) and DOM
nodes inside #view-rpa. Removing that section without also removing its script
block causes an initialization TypeError that prevents any dataset from
rendering, so both halves are cut together here.
"""
from __future__ import annotations

from pathlib import Path

ANALYTICS = (
    '<script async src="https://cdn.jsdelivr.net/npm/@tencent-ai/'
    'workbuddy-analytics@latest/lib/analytics.global.js"></script>\n'
)
NOTICE = (
    '<div style="background:#fff8e8;border:1px solid #f0d9a8;border-radius:10px;'
    'padding:9px 14px;margin:0 0 14px;font-size:12px;color:#7a5a12">'
    '外网分享版：可浏览、筛选、排序、放大证据与导出 CSV；'
    '启动新品牌采集与联网核验专柜价需在本机目标电商 App 上运行 RPA 控制台。</div>\n'
)
CONSOLE_SPLIT = "/* ---------- RPA console ---------- */"


def build_publish_html(src: Path, dst: Path) -> Path:
    s = src.read_text(encoding="utf-8")
    assert "<head>" in s and '<div class="tabs">' in s
    s = s.replace("<head>", "<head>\n" + ANALYTICS, 1)
    s = s.replace(
        '    <button class="tab" data-view="rpa">RPA 采集控制台</button>\n', "", 1
    )
    start = s.find("  <!-- RPA 控制台 -->")
    assert start > 0, "RPA console section not found"
    end = s.find("</section>", start)
    assert end > start
    newline = s.find("\n", end)
    s = s[:start] + s[(newline + 1) if newline > 0 else (end + len("</section>")):]
    s = s.replace(
        '<span class="badge">多品牌 · RPA 控制台</span>',
        '<span class="badge">多品牌 · 外网只读分享版</span>',
        1,
    )
    s = s.replace('  <div class="tabs">', NOTICE + '  <div class="tabs">', 1)

    cut = s.find(CONSOLE_SPLIT)
    assert cut > 0, "RPA console script marker not found"
    tail = s.find("</script>", cut)
    assert tail > cut
    s = (
        s[:cut]
        + "renderBrandBar(); selectBrand(CURRENT_BRAND);\n"
        + s[tail:]
    )
    dst.parent.mkdir(parents=True, exist_ok=True)
    dst.write_text(s, encoding="utf-8")
    return dst


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    out = build_publish_html(root / "index.html", root / "publish_site" / "index.html")
    print(f"built {out} ({out.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
