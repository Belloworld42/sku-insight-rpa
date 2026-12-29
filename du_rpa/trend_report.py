"""Build a standalone diagnostic HTML with directly previewable embedded screenshots."""
from __future__ import annotations

import base64
import html
import io
from pathlib import Path

from PIL import Image

from .core import ROOT, now_iso

CASES = [
    {
        "rank": "#5 花漾甜心 30ml",
        "verdict": "RPA 缺陷 · 已补回真实走势",
        "tone": "ok",
        "cause": (
            "香水类商品的容量规格（30ml/50ml/100ml/150ml）直接排在「最近购买」弹层顶部，"
            "不在「更多 > 选择规格」里。原采集器找不到色号卡片后连续 4 次向下拖动弹层，"
            "把价格趋势图整个滚出可视区，导致 chart_shot 只剩购买记录，被误记为「App 未提供折线图」。"
        ),
        "fix": (
            "实机复测直接点击 30ml 容量芯片，取得 90 天真实折线 29 点（¥480–¥498，成交均价 ¥488.81），"
            "已写回 JSON/CSV/HTML；采集器新增「弹层容量芯片直选」逻辑。"
        ),
        "shots": [
            ("原采集 chart_shot（弹层已滚动，图表不在画面内）",
             "runs/dior_variants_repair2_2026-12-24/p5v1_chart_055.png"),
            ("弹层打开瞬间（存在全容量混合折线，均价 ¥685.72）",
             "runs/dior_variants_repair2_2026-12-24/p5v1_sheet_open_049.png"),
            ("实机复测：选中 30ml 后的真实折线（29 点，均价 ¥488.81）",
             "runs/trend_diagnose_2026-12-24_5343/p5_open_cap_012.png"),
        ],
    },
    {
        "rank": "#7 #009 玫瑰豆沙",
        "verdict": "App 侧该色号无折线 · 保持未获取",
        "tone": "warn",
        "cause": (
            "按 #009 色号筛选确实生效，购买记录全为 #009，但目标 App 90 天趋势图只画了灰色柱状分布，"
            "没有青色价格折线，且「最低出价 ¥- / 想要人数 -」为空，说明该色号成交稀疏、App 无足够数据绘制曲线。"
            "OCR 与像素检测均确认（line_not_found），并非识别失败。"
        ),
        "fix": (
            "未筛选时的全色号混合折线（均价 ¥341.57）虽然存在，但口径不同，不能拿来冒充 #009 的历史价格，"
            "因此保持 price_history=[] 并如实注明原因，绝不估算。"
        ),
        "shots": [
            ("原采集 chart_shot（#009 已筛选，无青色折线）",
             "runs/dior_variants_repair2_2026-12-24/p7v1_chart_070.png"),
            ("坐标轴放大：最低出价 ¥- / 想要人数 -",
             "runs/dior_variants_repair2_2026-12-24/p7v1_chart_070_zoom.png"),
            ("未筛选的全色号混合折线（口径不同，不可用于 #009）",
             "runs/trend_diagnose_2026-12-24_5343/p7_sheet_open_019.png"),
        ],
    },
    {
        "rank": "#9 旷野 淡香版 60ml",
        "verdict": "RPA 缺陷 · 已补回真实走势",
        "tone": "ok",
        "cause": (
            "与 #5 完全相同的容量芯片问题：60ml/100ml/200ml/30ml 芯片直接位于弹层顶部，"
            "原采集器误点「更多 >」并拖动弹层，折线滚出画面后误记为「未提供折线图」。"
        ),
        "fix": (
            "实机复测点击 60ml 芯片，取得 90 天真实折线 29 点（¥559–¥582，成交均价 ¥560.09），"
            "已写回 JSON/CSV/HTML。"
        ),
        "shots": [
            ("原采集 chart_shot（弹层已滚动，无图表区）",
             "runs/dior_variants_repair2_2026-12-24/p9v1_chart_109.png"),
            ("弹层打开瞬间（存在全容量混合折线，均价 ¥637.67）",
             "runs/dior_variants_repair2_2026-12-24/p9v1_sheet_open_103.png"),
            ("实机复测：选中 60ml 后的真实折线（29 点，均价 ¥560.09）",
             "runs/trend_diagnose_2026-12-24_5343/p9_open_cap_030.png"),
        ],
    },
]


def _img_src(rel: str, max_width: int = 1100, quality: int = 80) -> str | None:
    p = ROOT / rel
    if not p.exists():
        return None
    im = Image.open(p).convert("RGB")
    if im.width > max_width:
        im.thumbnail((max_width, max_width * 2), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=quality, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def build(out_path: Path | None = None) -> Path:
    out_path = out_path or (ROOT / "趋势走势诊断.html")
    sections = []
    for idx, c in enumerate(CASES):
        figs = []
        for label, rel in c["shots"]:
            src = _img_src(rel)
            if not src:
                continue
            figs.append(
                f'<figure class="shot"><figcaption>{html.escape(label)}</figcaption>'
                f'<img src="{src}" data-full="{src}" alt="{html.escape(label)}" loading="lazy"/>'
                f'<div class="path">{html.escape(rel)}</div></figure>'
            )
        sections.append(f"""
<section class="case">
  <div class="chead"><h2>{html.escape(c['rank'])}</h2><span class="pill {c['tone']}">{html.escape(c['verdict'])}</span></div>
  <div class="cause"><b>原因：</b>{html.escape(c['cause'])}</div>
  <div class="cause fix"><b>处置：</b>{html.escape(c['fix'])}</div>
  <div class="shots">{''.join(figs)}</div>
</section>""")

    page = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>价格趋势缺失原因诊断 · 截图直览</title>
<style>
:root{{--bg:#f5f6f8;--panel:#fff;--line:#e5e8ee;--text:#1b2230;--muted:#6b7688;--accent:#d5304a;--blue:#2f6fed;--green:#15996b;--amber:#c97a00}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--text);font:14px/1.6 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif}}
.wrap{{max-width:1480px;margin:0 auto;padding:28px 24px 60px}}
h1{{margin:0 0 6px;font-size:24px}}
h2{{margin:0;font-size:18px}}
.sub{{color:var(--muted);font-size:13px}}
.summary{{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px 18px;margin:18px 0 24px;box-shadow:0 2px 12px rgba(20,30,50,.04)}}
table{{width:100%;border-collapse:collapse;font-size:13px}}
th,td{{text-align:left;padding:10px 12px;border-bottom:1px solid #eef0f5;vertical-align:top}}
th{{color:var(--muted);font-size:12px;background:#fafbfc}}
.case{{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:18px 20px;margin-bottom:22px;box-shadow:0 2px 12px rgba(20,30,50,.04)}}
.chead{{display:flex;align-items:center;gap:12px;flex-wrap:wrap;margin-bottom:10px}}
.pill{{padding:3px 10px;border-radius:999px;font-size:12px;font-weight:600}}
.pill.ok{{background:#e8f7f1;color:var(--green)}} .pill.warn{{background:#fff4e3;color:var(--amber)}}
.cause{{font-size:13px;color:#3c4658;margin:6px 0}}
.cause.fix{{color:#2a5c48}}
.shots{{display:grid;grid-template-columns:repeat(auto-fit,minmax(360px,1fr));gap:14px;margin-top:14px}}
.shot{{margin:0;border:1px solid var(--line);border-radius:10px;overflow:hidden;background:#fafbfc}}
.shot figcaption{{padding:9px 11px;font-size:12px;font-weight:600;border-bottom:1px solid var(--line)}}
.shot img{{display:block;width:100%;height:auto;cursor:zoom-in;background:#fff}}
.path{{padding:6px 11px;font-size:10px;color:var(--muted);word-break:break-all;font-family:ui-monospace,Menlo,monospace}}
.lb{{position:fixed;inset:0;background:rgba(10,15,25,.9);display:none;z-index:99;align-items:center;justify-content:center;flex-direction:column;gap:10px;padding:20px;cursor:zoom-out}}
.lb.show{{display:flex}}
.lb img{{max-width:96vw;max-height:86vh;object-fit:contain;border-radius:6px}}
.lb .cap{{color:#fff;font-size:13px}}
code{{background:#f1f3f7;padding:2px 6px;border-radius:5px;font-size:12px}}
</style>
</head>
<body>
<div class="wrap">
  <h1>价格趋势缺失原因诊断</h1>
  <div class="sub">Dior 销量前 10 细分 SKU 中 3 条原为「未获取」走势的逐条核查 · 截图内嵌可直接预览，点击可放大 · 生成于 {now_iso()}</div>

  <div class="summary">
    <table>
      <thead><tr><th>条目</th><th>原状态</th><th>真实原因</th><th>实机复测 / 处置</th></tr></thead>
      <tbody>
        <tr><td>#5 花漾甜心 30ml</td><td>走势空（误记 App 无图）</td><td>容量芯片在弹层顶部，原采集拖滚弹层使折线滚出屏幕</td><td><b>29 点</b> ¥480–¥498，均价 ¥488.81，已补回</td></tr>
        <tr><td>#7 #009 玫瑰豆沙</td><td>走势空</td><td>色号筛选后 App 确无折线（最低出价/想要人数为空）</td><td>保持未获取，不用混合色号折线替代</td></tr>
        <tr><td>#9 旷野 淡香版 60ml</td><td>走势空（误记 App 无图）</td><td>同 #5，容量芯片未命中导致弹层被拖滚</td><td><b>29 点</b> ¥559–¥582，均价 ¥560.09，已补回</td></tr>
      </tbody>
    </table>
    <div class="sub" style="margin-top:10px">结论：3 条中 <b>2 条为 RPA 采集缺陷已修复</b>，<b>1 条为目标电商 App 侧该色号无足够成交数据</b>。所有补回数值均来自真实折线像素数字化，未做任何估算。采集器已修复：优先直选弹层容量芯片、等待折线异步加载后再 OCR。</div>
  </div>
  {''.join(sections)}
</div>
<div class="lb" id="lb"><img id="lbImg" alt="放大预览"/><div class="cap" id="lbCap"></div></div>
<script>
document.querySelectorAll('img[data-full]').forEach(img=>img.onclick=()=>{{
  document.getElementById('lbImg').src=img.dataset.full;
  document.getElementById('lbCap').textContent=img.alt;
  document.getElementById('lb').classList.add('show');
}});
document.getElementById('lb').onclick=()=>document.getElementById('lb').classList.remove('show');
</script>
</body>
</html>
"""
    out_path.write_text(page, encoding="utf-8")
    return out_path


if __name__ == "__main__":
    p = build()
    print(p, p.stat().st_size)
