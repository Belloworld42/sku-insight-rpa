"""Multi-brand interactive dashboard with an integrated RPA launch console."""
from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any

from .core import DATA, ROOT

DEFAULT_BRANDS = [
    {"name": "Dior", "category": "cosmetics", "top": 10, "variants": 10, "enabled": True},
    {"name": "巴塔哥尼亚", "category": "apparel", "top": 10, "variants": 10, "enabled": True},
]


def load_brands() -> list[dict[str, Any]]:
    p = DATA / "brands.json"
    if not p.exists():
        return [dict(b) for b in DEFAULT_BRANDS]
    try:
        brands = json.loads(p.read_text(encoding="utf-8"))
        return brands if isinstance(brands, list) else [dict(b) for b in DEFAULT_BRANDS]
    except Exception:
        return [dict(b) for b in DEFAULT_BRANDS]


def save_brands(brands: list[dict[str, Any]]) -> None:
    (DATA / "brands.json").write_text(json.dumps(brands, ensure_ascii=False, indent=2), encoding="utf-8")


def discover_datasets() -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for p in sorted(DATA.glob("*_variant_data.json")):
        try:
            d = json.loads(p.read_text(encoding="utf-8"))
            brand = (d.get("meta") or {}).get("brand") or p.stem.replace("_variant_data", "")
            out[brand] = d
        except Exception:
            continue
    return out


DASHBOARD_HTML = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>得物细分 SKU 情报台 · 多品牌 RPA 控制台</title>
<style>
:root{
  --bg:#f5f6f8; --panel:#ffffff; --line:#e5e8ee; --text:#1b2230; --muted:#6b7688;
  --accent:#d5304a; --accent-soft:#fdecef; --blue:#2f6fed; --green:#15996b; --amber:#c97a00;
  --shadow:0 1px 3px rgba(20,30,50,.06),0 8px 24px rgba(20,30,50,.04);
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:14px/1.55 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif}
.wrap{max-width:1500px;margin:0 auto;padding:24px 26px 60px}
header{display:flex;justify-content:space-between;align-items:flex-start;gap:20px;flex-wrap:wrap;margin-bottom:16px}
h1{margin:0 0 6px;font-size:24px;letter-spacing:-.3px}
h2{margin:0;font-size:18px}
.sub{color:var(--muted);font-size:13px}
.badge{display:inline-flex;align-items:center;gap:6px;padding:4px 10px;border-radius:999px;background:var(--accent-soft);color:var(--accent);font-weight:600;font-size:12px}
.meta{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:10px 14px;font-size:12px;color:var(--muted);box-shadow:var(--shadow)}
.meta b{color:var(--text)}
.tabs{display:flex;gap:8px;border-bottom:1px solid var(--line);margin:14px 0 20px}
.tab{padding:10px 18px;cursor:pointer;border:0;border-bottom:2px solid transparent;background:transparent;color:var(--muted);font-weight:600}
.tab.active{color:var(--accent);border-bottom-color:var(--accent)}
.tab:hover{background:transparent;color:var(--text)}
.view{display:none}.view.active{display:block}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:14px;margin-bottom:18px}
.kpi{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:15px 18px;box-shadow:var(--shadow)}
.kpi .lbl{font-size:12px;color:var(--muted)}
.kpi .val{font-size:25px;font-weight:700;margin-top:4px;letter-spacing:-.5px}
.kpi .hint{font-size:11px;color:var(--muted);margin-top:2px}
.toolbar{display:flex;gap:10px;flex-wrap:wrap;align-items:center;background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:12px 14px;box-shadow:var(--shadow);margin-bottom:16px}
input,select,button,textarea{font:inherit;border:1px solid var(--line);border-radius:9px;background:#fff;color:var(--text);padding:8px 12px;outline:none}
input:focus,select:focus,textarea:focus{border-color:var(--accent);box-shadow:0 0 0 3px rgba(213,48,74,.1)}
input[type=search]{min-width:210px;flex:1}
button{cursor:pointer;transition:.15s}
button:hover{background:#fafbfc;border-color:#cfd6e2}
button.primary{background:var(--accent);border-color:var(--accent);color:#fff;font-weight:600}
button.primary:hover{background:#bf2740}
button.blue{background:var(--blue);border-color:var(--blue);color:#fff;font-weight:600}
button.blue:hover{background:#235cd1}
button.danger{color:var(--accent)}
button.ov-one{color:var(--blue)}
button:disabled{opacity:.5;cursor:not-allowed}
.count{margin-left:auto;color:var(--muted);font-size:12px}
.brandbar{display:flex;gap:8px;flex-wrap:wrap;align-items:center;margin-bottom:14px}
.bchip{padding:7px 14px;border-radius:999px;border:1px solid var(--line);background:#fff;cursor:pointer;font-size:13px;font-weight:600;color:var(--muted)}
.bchip.active{background:var(--accent);border-color:var(--accent);color:#fff}
.bchip .n{opacity:.75;font-weight:400;margin-left:5px;font-size:11px}
table{width:100%;border-collapse:collapse;background:var(--panel);border:1px solid var(--line);border-radius:14px;overflow:hidden;box-shadow:var(--shadow)}
th{text-align:left;font-size:12px;color:var(--muted);font-weight:600;background:#fafbfc;padding:11px 12px;border-bottom:1px solid var(--line);white-space:nowrap}
td{padding:10px 12px;border-bottom:1px solid #f0f2f6;vertical-align:middle}
tr:last-child td{border-bottom:0}
tbody tr.clickable{cursor:pointer;transition:background .12s}
tbody tr.clickable:hover{background:#fdf7f8}
.rank{width:32px;height:32px;border-radius:9px;display:inline-flex;align-items:center;justify-content:center;font-weight:700;background:#f1f3f7;color:var(--muted)}
.rank.top{background:var(--accent);color:#fff}
.parent{font-size:12px;color:#6b7688;max-width:250px;line-height:1.35}
.title{font-weight:600;max-width:230px;line-height:1.4}
.code{font-size:11px;color:var(--muted);font-family:ui-monospace,SFMono-Regular,Menlo,monospace;margin-top:3px}
.num{font-variant-numeric:tabular-nums;font-weight:600}
.price{color:var(--accent);font-size:15px}
.pill{display:inline-block;padding:2px 8px;border-radius:6px;font-size:11px;font-weight:600;white-space:nowrap}
.pill.ok{background:#e8f7f1;color:var(--green)} .pill.warn{background:#fff4e3;color:var(--amber)} .pill.na{background:#f0f2f5;color:#8a94a4}
.pill.blue{background:#eaf1ff;color:var(--blue)}
.spark{width:96px;height:30px;display:block}
.rowthumb{width:56px;height:62px;object-fit:contain;border:1px solid var(--line);border-radius:8px;background:#fff;cursor:zoom-in;display:block;transition:.15s}
.rowthumb:hover{border-color:var(--accent);transform:scale(1.04)}
.empty{padding:44px;text-align:center;color:var(--muted)}
.overlay{position:fixed;inset:0;background:rgba(18,24,36,.45);display:none;z-index:50;align-items:center;justify-content:center;padding:24px}
.overlay.show{display:flex}
.modal{background:var(--panel);border-radius:18px;width:min(1050px,100%);max-height:90vh;overflow:auto;box-shadow:0 24px 70px rgba(0,0,0,.22)}
.mhead{position:sticky;top:0;background:#fff;border-bottom:1px solid var(--line);padding:18px 24px;display:flex;justify-content:space-between;align-items:flex-start;gap:16px;z-index:2}
.mhead h2{margin:0;font-size:19px}
.mbody{padding:22px 24px 30px}
.grid2{display:grid;grid-template-columns:1fr 1fr;gap:18px}
@media(max-width:860px){.grid2{grid-template-columns:1fr}}
.card{border:1px solid var(--line);border-radius:12px;padding:16px;margin-top:16px}
.card h3{margin:0 0 12px;font-size:14px}
.kv{display:flex;justify-content:space-between;gap:12px;padding:7px 0;border-bottom:1px dashed #edf0f5;font-size:13px}
.kv:last-child{border-bottom:0}.kv span:first-child{color:var(--muted)}
a{color:var(--blue);text-decoration:none;word-break:break-all} a:hover{text-decoration:underline}
.note{background:#f8f9fc;border-left:3px solid var(--blue);padding:10px 12px;border-radius:0 8px 8px 0;font-size:12px;color:#455066;margin-top:12px}
.mini{width:100%;font-size:12px;border-collapse:collapse}
.mini th,.mini td{padding:6px 8px;border-bottom:1px solid #f0f2f6;text-align:left;font-size:12px}
svg text{fill:#6b7688;font-size:11px}
.legend{display:flex;gap:14px;flex-wrap:wrap;font-size:12px;color:var(--muted);margin-top:8px}
.dot{width:8px;height:8px;border-radius:50%;display:inline-block;margin-right:5px}
.evgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:14px}
.ev{margin:0;border:1px solid var(--line);border-radius:10px;overflow:hidden;background:#fafbfc}
.ev figcaption{padding:8px 10px;font-size:12px;font-weight:600;border-bottom:1px solid var(--line)}
.ev img{display:block;width:100%;height:auto;cursor:zoom-in;background:#fff}
.evpath{padding:6px 10px;font-size:10px;color:var(--muted);word-break:break-all;font-family:ui-monospace,Menlo,monospace}
.lightbox{position:fixed;inset:0;background:rgba(12,17,28,.86);display:none;z-index:90;align-items:center;justify-content:center;flex-direction:column;padding:24px;gap:12px}
.lightbox.show{display:flex}
.lightbox img{max-width:96vw;max-height:84vh;object-fit:contain;border-radius:8px;box-shadow:0 20px 60px rgba(0,0,0,.4)}
.lightbox .lcap{color:#fff;font-size:13px}
/* RPA console */
.panel{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:18px 20px;box-shadow:var(--shadow);margin-bottom:16px}
.panel h3{margin:0 0 12px;font-size:15px}
.formrow{display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end}
.field{display:flex;flex-direction:column;gap:4px;font-size:12px;color:var(--muted)}
.field input,.field select{min-width:120px}
.statusgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:12px}
.stat{padding:12px 14px;border:1px solid var(--line);border-radius:10px;background:#fafbfc}
.stat .l{font-size:11px;color:var(--muted)}
.stat .v{font-size:15px;font-weight:700;margin-top:3px}
.console{background:#141a24;color:#d7e2f0;border-radius:10px;padding:14px 16px;font:12px/1.65 ui-monospace,SFMono-Regular,Menlo,monospace;height:300px;overflow:auto;white-space:pre-wrap}
.console .err{color:#ff8a9b}.console .ok{color:#6ee7a8}.console .dim{color:#8291a8}
.progress{height:8px;border-radius:99px;background:#edf0f5;overflow:hidden;margin-top:10px}
.progress i{display:block;height:100%;width:0;background:var(--accent);transition:width .3s}
.hintbox{background:#fff7e8;border:1px solid #f4dca8;border-radius:10px;padding:12px 14px;font-size:12px;color:#8a5a00;margin-bottom:14px}
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <div style="display:flex;align-items:center;gap:10px"><h1>得物细分 SKU 情报台</h1><span class="badge">多品牌 · RPA 控制台</span></div>
      <div class="sub">粒度：色号 / 颜色×尺码级细分 SKU · 得物 App 真实界面采集 + 联网公开专柜价格检索 · 未获取项如实留空</div>
    </div>
    <div class="meta" id="metaBox"></div>
  </header>

  <div class="tabs">
    <button class="tab active" data-view="data">数据情报台</button>
    <button class="tab" data-view="rpa">RPA 采集控制台</button>
  </div>

  <!-- 数据情报台 -->
  <section class="view active" id="view-data">
    <div class="brandbar" id="brandBar"></div>
    <div class="kpis" id="kpis"></div>
    <div class="toolbar">
      <input type="search" id="q" placeholder="搜索商品 / 色号 / 尺码 / 货号 / 来源..."/>
      <select id="sortBy">
        <option value="time_asc" selected>卖100件耗时：短 → 长（默认）</option>
        <option value="rank">按商品销量榜 + 细分排序</option>
        <option value="variant_sales">按细分 SKU 销量</option>
        <option value="price_desc">当前价：高 → 低</option>
        <option value="price_asc">当前价：低 → 高</option>
        <option value="overseas">海外来源完整度</option>
      </select>
      <select id="filterQuality">
        <option value="all">全部数据</option>
        <option value="complete">仅完整数据（价格+走势+100件耗时）</option>
        <option value="exact">仅有「最近100条」精确口径</option>
        <option value="overseas">仅有海外专柜价</option>
      </select>
      <button class="primary" id="export">导出 CSV</button>
      <span class="count" id="count"></span>
    </div>
    <table>
      <thead><tr>
        <th style="width:76px">细分主图</th><th>#</th><th>所属商品（销量榜）</th><th>细分 SKU / 色号·尺码</th><th>细分销量（得物原始展示）</th>
        <th>卖出 100 件所需时间</th><th>当前价格</th><th>近 90 天历史价格走势</th><th>日本专柜</th><th>韩国专柜</th><th>中国香港专柜</th>
      </tr></thead>
      <tbody id="rows"></tbody>
    </table>
  </section>

  <!-- RPA 控制台 -->
  <section class="view" id="view-rpa">
    <div class="hintbox" id="offlineHint" style="display:none">
      当前以本地文件方式打开，数据浏览可用；要启动/管理 RPA 采集，请先在终端运行
      <code>cd /Users/wayne/WorkBuddy/2026-12-24-08-13-17/dewu-rpa &amp;&amp; python3 server.py</code>，
      然后访问 <code>http://127.0.0.1:8765/</code>。
    </div>
    <div class="panel">
      <h3>运行状态</h3>
      <div class="statusgrid" id="statusGrid"></div>
      <div class="progress"><i id="progressBar"></i></div>
    </div>
    <div class="panel">
      <h3>录入新品牌</h3>
      <div class="formrow">
        <div class="field"><span>品牌名称（得物搜索词）</span><input id="bName" placeholder="如：Nike / 始祖鸟 / 花西子"/></div>
        <div class="field"><span>类目采集逻辑</span><select id="bCategory">
          <option value="auto">自动识别</option>
          <option value="cosmetics">美妆 / 色号维度</option>
          <option value="apparel">服装 / 颜色×尺码维度</option>
        </select></div>
        <div class="field"><span>销量榜商品数</span><input id="bTop" type="number" min="1" max="30" value="10"/></div>
        <div class="field"><span>每商品细分销量前 N</span><input id="bVariants" type="number" min="1" max="10" value="10"/></div>
        <button class="primary" id="addBrand">添加品牌</button>
      </div>
      <div id="addFeedback" style="margin-top:10px;font-size:13px;min-height:18px"></div>
      <div class="sub" style="margin-top:10px">美妆走「色号」筛选链路；服装走「颜色/花样 × 尺码」两级筛选链路；采集完成后自动联网核验日本/韩国/中国香港专柜价（无真实来源则留空），并对当前价/走势缺失项做有预算上限的定向重采（最多 8 条 / 180 秒，单条仅重试一次）。多个品牌按顺序排队，得物 App 同一时间只能执行一个任务。</div>
    </div>
    <div class="panel">
      <div style="display:flex;justify-content:space-between;align-items:center;gap:12px;flex-wrap:wrap">
        <h3 style="margin:0">品牌队列与启动</h3>
        <div style="display:flex;gap:8px">
          <button class="blue" id="runSelected">启动选中品牌采集</button>
          <button id="stopRun" disabled>停止当前任务</button>
        </div>
      </div>
      <table style="margin-top:14px">
        <thead><tr><th style="width:36px">选</th><th>品牌</th><th>类目</th><th>商品数 / 细分数</th><th>最近采集</th><th>操作</th></tr></thead>
        <tbody id="brandRows"></tbody>
      </table>
    </div>
    <div class="panel">
      <h3>实时采集日志</h3>
      <div class="console" id="logBox">等待任务启动…</div>
    </div>
  </section>
</div>

<div class="overlay" id="overlay">
  <div class="modal">
    <div class="mhead">
      <div><h2 id="mTitle"></h2><div class="sub" id="mSub"></div></div>
      <button id="close">关闭 ✕</button>
    </div>
    <div class="mbody" id="mBody"></div>
  </div>
</div>

<div class="lightbox" id="lightbox"><img id="lbImg" alt="截图放大预览"/><div class="lcap" id="lbCap"></div></div>

<script id="dataset" type="application/json">__DATASETS__</script>
<script id="brandcfg" type="application/json">__BRANDS__</script>
<script>
const DATASETS = JSON.parse(document.getElementById('dataset').textContent);
const imgSrc = (db, g) => (db._img_registry && db._img_registry[g.src] && db._img_registry[g.src].src) || g.src;
let BRANDS = JSON.parse(document.getElementById('brandcfg').textContent);
let CURRENT_BRAND = new URLSearchParams(location.search).get('brand') || Object.keys(DATASETS)[0] || '';
if (!DATASETS[CURRENT_BRAND]) CURRENT_BRAND = Object.keys(DATASETS)[0] || '';
let DB = {}, SKUS = [], META = {};
let ONLINE = false;
const fmt = (v,d=0)=> v==null ? '—' : Number(v).toLocaleString('zh-CN',{maximumFractionDigits:d,minimumFractionDigits:d});
const esc = s => String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const cur = c => ({CNY:'¥',JPY:'¥',KRW:'₩',HKD:'HK$'}[c]||(c||'')+' ');

function selectBrand(name){
  if(!DATASETS[name]) return;
  CURRENT_BRAND = name;
  DB = DATASETS[name]; SKUS = DB.skus || []; META = DB.meta || {};
  document.getElementById('metaBox').innerHTML =
    `当前品牌：<b>${esc(META.brand||name)}</b> · ${esc(META.granularity||'细分 SKU')}<br>采集时间：<b>${esc(META.collected_at||'—')}</b>`;
  renderBrandBar(); renderKpis(); render();
}
function renderBrandBar(){
  document.getElementById('brandBar').innerHTML = Object.keys(DATASETS).map(b=>
    `<button class="bchip ${b===CURRENT_BRAND?'active':''}" data-brand="${esc(b)}">${esc(b)}<span class="n">${(DATASETS[b].skus||[]).length}</span></button>`
  ).join('');
  document.querySelectorAll('.bchip').forEach(el=>el.onclick=()=>selectBrand(el.dataset.brand));
}
function priceObj(s){ return s.current_price && s.current_price.value != null ? s.current_price : null; }
function hoursOf(t){ if(!t||t.value==null) return null; const u=(t.unit||'').toLowerCase();
  if(u.includes('小时')||u.includes('hour')||u==='h') return t.value;
  if(u.includes('天')||u.includes('day')||u==='d') return t.value*24;
  if(u.includes('分钟')||u.includes('min')) return t.value/60;
  if(u.includes('秒')||u.includes('sec')) return t.value/3600;
  return t.value; }
function overseasCount(s){ const o=s.overseas||{}; return ['JP','KR','HK'].filter(k=>o[k]&&o[k].price!=null).length; }
function kpiCard(lbl,val,hint){return `<div class="kpi"><div class="lbl">${lbl}</div><div class="val">${val}</div><div class="hint">${hint||''}</div></div>`;}
function renderKpis(){
  const vol = SKUS.filter(s=>s.variant_sales_count!=null).sort((a,b)=>b.variant_sales_count-a.variant_sales_count)[0];
  const ov = SKUS.reduce((a,s)=>a+overseasCount(s),0);
  const exact = SKUS.filter(s=>(s.sell_100_time||{}).method==='app_variant_exact').length;
  document.getElementById('kpis').innerHTML =
    kpiCard('细分 SKU 数', SKUS.length, '来自销量前 '+new Set(SKUS.map(s=>s.parent_rank)).size+' 个商品') +
    kpiCard('最高细分销量', vol&&vol.variant_sales_count!=null?fmt(vol.variant_sales_count):'—', vol?esc((vol.variant_title||'').slice(0,20)):'服装弹窗无销量数值') +
    kpiCard('精确 100 条口径', exact+' / '+SKUS.length, '筛选细分后明确标注100条') +
    kpiCard('海外来源核验', ov+' / '+(SKUS.length*3), '日本 / 韩国 / 中国香港');
}
function sparkline(pts, note){
  if(!pts||pts.length<2) return `<span class="pill na">未获取</span>${note?`<div style="font-size:10px;color:#8a94a4;margin-top:3px;max-width:110px">${esc(note.slice(0,32))}</div>`:''}`;
  const vs=pts.map(p=>p.price), mn=Math.min(...vs), mx=Math.max(...vs), rng=(mx-mn)||1;
  const d=vs.map((v,i)=>`${(i/(vs.length-1)*94+1).toFixed(1)},${(28-(v-mn)/rng*24).toFixed(1)}`).join(' ');
  return `<svg class="spark" viewBox="0 0 96 30"><polyline fill="none" stroke="#d5304a" stroke-width="1.8" points="${d}"/></svg>
          <div style="font-size:11px;color:#6b7688">${vs.length} 点 · ${fmt(mn)}–${fmt(mx)}</div>`;
}
function ovCell(o){
  if(!o||o.price==null) return '<span class="pill na">未获取</span>';
  return `<div class="num">${cur(o.currency)}${fmt(o.price,0)}</div><div style="font-size:11px;color:#6b7688;max-width:110px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap" title="${esc(o.store||'')}">${esc(o.store||o.url||'')}</div>`;
}
function timeCell(t){
  if(!t||t.value==null) return '<span class="pill na">未获取</span>';
  const exact = t.method==='app_variant_exact';
  return `<div class="num">${fmt(t.value, t.value<10?1:0)} ${esc(t.unit||'')}</div><span class="pill ${exact?'ok':'warn'}">${exact?'细分筛选精确值':'末条参考'}</span>`;
}
function filtered(){
  const q=document.getElementById('q').value.trim().toLowerCase();
  const qa=document.getElementById('filterQuality').value;
  let list=SKUS.filter(s=>{
    if(q){ const blob=[s.parent_title,s.variant_title,s.variant_code,s.size,s.color,s.gender,s.canonical,s.style_code,
      ...Object.values(s.overseas||{}).map(o=>o&&o.store)].join(' ').toLowerCase(); if(!blob.includes(q)) return false; }
    if(qa==='complete') return priceObj(s)&&(s.price_history||[]).length>1&&s.sell_100_time&&s.sell_100_time.value!=null;
    if(qa==='exact') return (s.sell_100_time||{}).method==='app_variant_exact';
    if(qa==='overseas') return overseasCount(s)>0;
    return true;
  });
  const by=document.getElementById('sortBy').value;
  list.sort((a,b)=>{
    if(by==='variant_sales') return (b.variant_sales_count??-1)-(a.variant_sales_count??-1);
    if(by==='price_desc') return (priceObj(b)?.value??-1)-(priceObj(a)?.value??-1);
    if(by==='price_asc') return (priceObj(a)?.value??Infinity)-(priceObj(b)?.value??Infinity);
    if(by==='rank') return (a.rank||0)-(b.rank||0);
    if(by==='overseas') return overseasCount(b)-overseasCount(a);
    // 默认：卖出 100 件最快优先；无耗时的数据排在末尾
    return ((hoursOf(a.sell_100_time)??Infinity)-(hoursOf(b.sell_100_time)??Infinity)) || ((a.rank||0)-(b.rank||0));
  });
  return list;
}
function render(){
  const list=filtered();
  document.getElementById('count').textContent=`显示 ${list.length} / ${SKUS.length} 条`;
  document.getElementById('rows').innerHTML = list.length ? list.map(s=>{
    const p=priceObj(s), o=s.overseas||{};
    const tags=[s.gender,s.size].filter(Boolean).map(t=>`<span class="pill blue" style="margin-right:4px">${esc(t)}</span>`).join('');
    return `<tr class="clickable" data-idx="${esc(s.rank)}">
      <td>${s._thumb?`<img class="rowthumb" src="${s._thumb}" alt="${esc(s.variant_title||'细分 SKU')} 主图" data-full="${s._thumb}"/>`:'<span class="pill na">无图</span>'}</td>
      <td><span class="rank ${s.rank<=3?'top':''}">${esc(s.rank)}</span></td>
      <td><div class="parent">P${esc(s.parent_rank)} · ${esc(s.parent_title||'—')}</div><div class="code">${esc(s.parent_sales_label_raw||'')}</div></td>
      <td><div class="title">${esc(s.variant_title||'—')}</div><div>${tags}${[s.variant_code,s.color,s.size].filter(Boolean).join(' · ')}</div></td>
      <td><div class="num">${s.variant_sales_label_raw?esc(s.variant_sales_label_raw):'<span style="color:#8a94a6;font-size:12px;font-weight:500">细分未展示数值</span>'}</div><div style="font-size:11px;color:#6b7688">${s.variant_sales_label_raw?'系列弹窗色号卡片 · 销量排序 #':'系列销量排序 #'}${esc(s.variant_rank_in_series||1)}${s.variant_sales_label_raw?'':' · 该弹窗卡片仅颜色/价格'}</div></td>
      <td>${timeCell(s.sell_100_time)}</td>
      <td>${p?`<div class="price num">${cur(p.currency)}${fmt(p.value,0)}</div><div style="font-size:11px;color:#6b7688">${p.price_type==='lowest_ask'?'<span style="color:#c97a00">最低出价 · 细分缺货</span>':esc(p.size||'')}</div>`:'<span class="pill na">未获取</span>'}</td>
      <td>${sparkline(s.price_history, s.price_history_note)}</td>
      <td>${ovCell(o.JP)}</td><td>${ovCell(o.KR)}</td><td>${ovCell(o.HK)}</td>
    </tr>`;
  }).join('') : '<tr><td colspan="11" class="empty">没有符合条件的 SKU</td></tr>';
  document.querySelectorAll('#rows tr[data-idx]').forEach(tr=>tr.onclick=()=>openDetail(Number(tr.dataset.idx)));
  document.querySelectorAll('#rows img.rowthumb').forEach(img=>img.onclick=e=>{
    e.stopPropagation();
    document.getElementById('lbImg').src=img.dataset.full;
    document.getElementById('lbCap').textContent=img.alt+' · 得物 App 真实截图裁剪（点击空白处关闭）';
    document.getElementById('lightbox').classList.add('show');
  });
}
function lineChart(pts){
  if(!pts||pts.length<2) return '<div class="empty" style="padding:24px">暂无可绘制的近 90 天历史价格数据</div>';
  const W=880,H=240,pad={l:58,r:18,t:16,b:34};
  const vs=pts.map(p=>p.price), mn=Math.min(...vs), mx=Math.max(...vs), span=(mx-mn)||1;
  const lo=mn-span*0.12, hi=mx+span*0.12;
  const x=i=>pad.l+(i/(pts.length-1))*(W-pad.l-pad.r);
  const y=v=>pad.t+(1-(v-lo)/(hi-lo))*(H-pad.t-pad.b);
  const d=pts.map((p,i)=>`${i?'L':'M'}${x(i).toFixed(1)},${y(p.price).toFixed(1)}`).join(' ');
  const area=d+` L${x(pts.length-1).toFixed(1)},${H-pad.b} L${pad.l},${H-pad.b} Z`;
  let grid=''; for(let k=0;k<=4;k++){const val=lo+(hi-lo)*k/4, yy=y(val);
    grid+=`<line x1="${pad.l}" y1="${yy}" x2="${W-pad.r}" y2="${yy}" stroke="#edf0f5"/>
           <text x="${pad.l-8}" y="${yy+4}" text-anchor="end">¥${fmt(val)}</text>`;}
  const step=Math.max(1,Math.ceil(pts.length/7));
  let labels=''; for(let i=0;i<pts.length;i+=step) labels+=`<text x="${x(i)}" y="${H-10}" text-anchor="middle">${esc(pts[i].date||i+1)}</text>`;
  const dots=pts.map((p,i)=>`<circle cx="${x(i)}" cy="${y(p.price)}" r="3" fill="#d5304a"><title>${esc(p.date||'')}: ¥${fmt(p.price)}</title></circle>`).join('');
  return `<svg viewBox="0 0 ${W} ${H}" style="width:100%;height:auto">
    <defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#d5304a" stop-opacity=".18"/><stop offset="1" stop-color="#d5304a" stop-opacity="0"/></linearGradient></defs>
    ${grid}<path d="${area}" fill="url(#g)"/><path d="${d}" fill="none" stroke="#d5304a" stroke-width="2.2"/>${dots}${labels}</svg>`;
}
function openDetail(rank){
  const s=SKUS.find(x=>x.rank===rank); if(!s) return;
  const p=priceObj(s), o=s.overseas||{}, t=s.sell_100_time||{};
  document.getElementById('mTitle').textContent=`#${s.rank} ${s.variant_title||'细分 SKU'}`;
  document.getElementById('mSub').textContent=`所属商品 P${s.parent_rank} · ${s.parent_title||''} · ${s.parent_sales_label_raw||''}`;
  let ovRows='';
  for(const [k,n] of [['JP','日本'],['KR','韩国'],['HK','中国香港']]){
    const r=o[k]||{};
    ovRows+=`<div class="kv"><span>${n}专柜</span><span>${r.price!=null?`<b class="num">${cur(r.currency)}${fmt(r.price)}</b>`:'<span class="pill na">未获取</span>'}</span></div>
      ${r.store?`<div style="font-size:12px;color:#6b7688;margin:-2px 0 6px">来源：${r.url?`<a href="${esc(r.url)}" target="_blank">${esc(r.store)} ↗</a>`:esc(r.store)}</div>`:''}
      ${r.note?`<div style="font-size:11px;color:#c97a00;margin:-4px 0 6px">${esc(r.note)}</div>`:''}
      ${r.scope_note?`<div style="font-size:11px;color:#6b7688;margin:-4px 0 8px">口径：${esc(r.scope_note)}</div>`:''}`;
  }
  const imgs=s._evidence_imgs||[];
  const ev=imgs.length
    ? `<div class="evgrid">${imgs.map((g,i)=>`<figure class="ev"><figcaption>${esc(g.label)}</figcaption><img src="${imgSrc(DB,g)}" data-lb="${i}" alt="${esc(g.label)}" loading="lazy"/><div class="evpath">${esc(g.path)}</div></figure>`).join('')}</div>`
    : '<div class="sub">无截图证据</div>';
  const samples=(s.timeline_samples||[]).slice().reverse();
  const sampleHtml=samples.length?`<table class="mini"><thead><tr><th>真实成交细分 SKU</th><th>成交价</th><th>相对时间</th></tr></thead><tbody>${samples.map(r=>`<tr><td>${esc(r.variant||'—')}</td><td>${r.price!=null?'¥'+fmt(r.price):'—'}</td><td>${esc(r.time_raw||'—')}</td></tr>`).join('')}</tbody></table>`:'<div class="sub">无成交样本</div>';
  document.getElementById('mBody').innerHTML=`
    <div class="grid2">
      <div class="card" style="margin-top:0"><h3>细分 SKU 核心指标</h3>
        <div class="kv"><span>所属商品（销量榜 P${esc(s.parent_rank)}）</span><span>${esc(s.parent_title||'—')}</span></div>
        <div class="kv"><span>细分 SKU / 色号·尺码</span><span><b>${esc(s.variant_title||'—')}</b></span></div>
        ${s.gender?`<div class="kv"><span>适用款式</span><span>${esc(s.gender)}</span></div>`:''}
        ${s.available_sizes&&s.available_sizes.length?`<div class="kv"><span>该颜色可见尺码</span><span>${esc(s.available_sizes.join(' / '))}</span></div>`:''}
        <div class="kv"><span>细分销量（系列弹窗色号卡片）</span><span>${s.variant_sales_label_raw?esc(s.variant_sales_label_raw)+' · 系列内销量排序 #'+esc(s.variant_rank_in_series||1):'App 未展示细分销量数值 · 系列销量排序 #'+esc(s.variant_rank_in_series||1)}</span></div>
        ${s.variant_sales_note?`<div class="kv"><span>销量口径说明</span><span style="max-width:60%;text-align:right;color:#6b7688">${esc(s.variant_sales_note)}</span></div>`:''}
        ${s.size_selection_note?`<div class="kv"><span>尺码选定依据</span><span style="max-width:60%;text-align:right;color:#6b7688">${esc(s.size_selection_note)}</span></div>`:''}
        <div class="kv"><span>${p&&p.price_type==='lowest_ask'?'当前价格（最低出价 · 细分缺货）':'当前价格（细分卡片价）'}</span><span>${p?`<b class="price num">${cur(p.currency)}${fmt(p.value)}</b>`:'未获取'} ${p?esc(p.size||''):''}</span></div>
        ${p&&p.source?`<div class="kv"><span>当前价格来源</span><span style="max-width:64%;text-align:right;font-size:11px;color:#6b7688">${esc(p.source)}</span></div>`:''}
        <div class="kv"><span>最近成交价 / 发售价</span><span>${s.last_deal_price!=null?'¥'+fmt(s.last_deal_price):'—'} / ${s.release_price!=null?'¥'+fmt(s.release_price):'—'}</span></div>
        <div class="kv"><span>细分筛选生效</span><span>${s.filter_applied?'<span class="pill ok">已按该细分筛选</span>':'<span class="pill warn">未确认筛选</span>'}</span></div>
        <div class="kv"><span>卖出 100 件所需时间</span><span>${t.value!=null?`<b>${fmt(t.value,t.value<10?1:0)} ${esc(t.unit||'')}</b>`:'未获取'}</span></div>
        <div class="kv"><span>口径 / 依据</span><span style="max-width:60%;text-align:right">${esc(t.formula||'—')}</span></div>
        ${s.timeline_scope_note?`<div class="kv"><span>口径补充</span><span style="max-width:60%;text-align:right;color:#c97a00">${esc(s.timeline_scope_note)}</span></div>`:''}
        <div class="kv"><span>采样时间</span><span>${esc(s.captured_at||'—')}</span></div>
      </div>
      <div class="card" style="margin-top:0"><h3>日 / 韩 / 中国香港专柜价格（附真实来源）</h3>${ovRows}
        <div class="note">所有价格均附可点击来源链接；未检索到可信来源时保持「未获取」，不做估算或填充。</div>
      </div>
    </div>
    <div class="card"><h3>该细分 SKU 近 90 天历史价格走势（得物 App 筛选细分后采集）</h3>${lineChart(s.price_history)}
      ${s.price_history_note?`<div class="note" style="color:#c97a00">${esc(s.price_history_note)}</div>`:''}
      <div class="legend"><span><i class="dot" style="background:#d5304a"></i>得物价格</span>
      <span>成交均价：${s.avg_transaction_price!=null?'¥'+fmt(s.avg_transaction_price,2):'—'} · 想要人数：${fmt(s.want_count)}</span>
      <span>数据来源：${esc(s.price_history_source||'—')}</span></div></div>
    <div class="card"><h3>最近真实成交样本（购买记录原始 OCR）</h3>${sampleHtml}</div>
    <div class="card"><h3>采集证据（真实截图 · 点击可放大）</h3>${ev}</div>`;
  document.getElementById('overlay').classList.add('show');
  document.querySelectorAll('#mBody img[data-lb]').forEach(img=>img.onclick=()=>{
    const g=imgs[Number(img.dataset.lb)];
    document.getElementById('lbImg').src=imgSrc(DB,g);
    document.getElementById('lbCap').textContent=g.label+' · '+g.path;
    document.getElementById('lightbox').classList.add('show');
  });
}
document.getElementById('lightbox').onclick=()=>document.getElementById('lightbox').classList.remove('show');
document.getElementById('close').onclick=()=>document.getElementById('overlay').classList.remove('show');
document.getElementById('overlay').onclick=e=>{if(e.target.id==='overlay')document.getElementById('overlay').classList.remove('show');};
document.getElementById('q').oninput=render;
document.getElementById('sortBy').onchange=render;
document.getElementById('filterQuality').onchange=render;
document.getElementById('export').onclick=()=>{
  const cols=['rank','parent_rank','parent_title','variant_title','gender','size','variant_sales_label_raw','sell_100_time','current_price','price_history','overseas','captured_at'];
  const rows=[cols.join(',')];
  for(const s of filtered()){
    const t=s.sell_100_time||{},p=priceObj(s)||{},o=s.overseas||{};
    const flat=[s.rank,s.parent_rank,s.parent_title,s.variant_title,s.gender,s.size,s.variant_sales_label_raw,
      `${t.value??''} ${t.unit??''}`,`${p.value??''}${p.price_type==='lowest_ask'?'（最低出价 · 细分缺货）':''}`,(s.price_history||[]).map(x=>`${x.date}:${x.price}`).join(' | '),
      ['JP','KR','HK'].map(k=>`${k}=${o[k]?.price??''}(${o[k]?.url??''})`).join(' | '),s.captured_at];
    rows.push(flat.map(v=>`"${String(v==null?'':v).replace(/"/g,'""')}"`).join(','));
  }
  const blob=new Blob(['\ufeff'+rows.join('\n')],{type:'text/csv;charset=utf-8'});
  const a=document.createElement('a'); a.href=URL.createObjectURL(blob);
  a.download=`得物细分SKU_${META.brand||CURRENT_BRAND}_${(META.collected_at||'').slice(0,10)}.csv`; a.click();
};
document.querySelectorAll('.tab').forEach(t=>t.onclick=()=>{
  document.querySelectorAll('.tab').forEach(x=>x.classList.remove('active'));
  document.querySelectorAll('.view').forEach(x=>x.classList.remove('active'));
  t.classList.add('active'); document.getElementById('view-'+t.dataset.view).classList.add('active');
});
/* ---------- RPA console ---------- */
const API_BASE = (location.protocol.indexOf('http') === 0 && location.port === '8765')
  ? location.origin : 'http://127.0.0.1:8765';
const LS_BRANDS = 'dewu_rpa_offline_brands_v1';
const api = (p, opts={}) => {
  const {timeoutMs=8000, ...rest} = opts || {};
  const ctrl = new AbortController();
  const timer = setTimeout(()=>ctrl.abort(), timeoutMs);
  return fetch(API_BASE + '/api' + p, {
    ...rest, signal: ctrl.signal,
    headers: {'Content-Type':'application/json', Accept:'application/json', ...((rest.headers)||{})}
  }).then(async r=>{
    const txt = await r.text();
    let data = null;
    try { data = JSON.parse(txt); }
    catch(e){ throw new Error('HTTP ' + r.status + ' 非 JSON 响应（本地 RPA 服务可能未在线）'); }
    if(!r.ok || (data && data.error && data.ok !== true)) throw new Error((data && data.error) || ('HTTP ' + r.status));
    return data;
  }).catch(e=>{
    if(e && e.name === 'AbortError') throw new Error('请求超时：127.0.0.1:8765 服务未响应');
    if(e instanceof TypeError) throw new Error('无法连接本地 RPA 服务（' + API_BASE + '）');
    throw e;
  }).finally(()=>clearTimeout(timer));
};
function setFeedback(msg, ok=true){
  const el = document.getElementById('addFeedback');
  el.textContent = msg || '';
  el.style.color = ok ? 'var(--green)' : '#c97a00';
}
function saveOfflineBrands(){ try { localStorage.setItem(LS_BRANDS, JSON.stringify(BRANDS)); } catch(e){} }
function loadOfflineBrands(){
  try {
    const arr = JSON.parse(localStorage.getItem(LS_BRANDS) || '[]');
    if(Array.isArray(arr) && arr.length){
      arr.forEach(b=>{
        if(b && b.name && !BRANDS.some(x=>x.name===b.name)) BRANDS.push(b);
      });
    }
  } catch(e){}
}
const CAT = {auto:'自动识别',cosmetics:'美妆 / 色号',apparel:'服装 / 颜色×尺码'};
let lastLogLen = -1;
function renderBrands(){
  document.getElementById('brandRows').innerHTML = BRANDS.map((b,i)=>
    `<tr><td><input type="checkbox" class="bsel" data-i="${i}" ${b.enabled!==false?'checked':''}/></td>
     <td><b>${esc(b.name)}</b></td><td>${esc(CAT[b.category]||b.category)}</td>
     <td>${esc(b.top||10)} / ${esc(b.variants||10)}</td><td>${esc(b.last_run||'未采集')}</td>
     <td><button class="run-one" data-i="${i}">启动采集</button> <button class="ov-one" data-i="${i}">核验专柜价</button> <button class="danger del-one" data-i="${i}">删除</button></td></tr>`
  ).join('') || '<tr><td colspan="6" class="empty">暂无品牌，请在上方录入</td></tr>';
  document.querySelectorAll('.bsel').forEach(el=>el.onchange=()=>{
    BRANDS[Number(el.dataset.i)].enabled = el.checked;
    if(ONLINE) api('/brands',{method:'PUT',body:JSON.stringify(BRANDS)}).catch(e=>setFeedback('勾选状态同步失败：'+e.message,false));
    else saveOfflineBrands();
  });
  document.querySelectorAll('.run-one').forEach(el=>el.onclick=()=>startRun([BRANDS[Number(el.dataset.i)]]));
  document.querySelectorAll('.ov-one').forEach(el=>el.onclick=()=>startOverseas([BRANDS[Number(el.dataset.i)]]));
  document.querySelectorAll('.del-one').forEach(el=>el.onclick=()=>{
    const b=BRANDS[Number(el.dataset.i)];
    if(ONLINE){
      api('/brands?name='+encodeURIComponent(b.name),{method:'DELETE'})
        .then(r=>{ BRANDS = r.brands || BRANDS.filter(x=>x.name!==b.name); renderBrands(); })
        .catch(e=>alert('删除失败：'+e.message));
    }else{
      BRANDS = BRANDS.filter(x=>x.name!==b.name); saveOfflineBrands(); renderBrands();
    }
  });
}
function startRun(list){
  const items = (list||[]).filter(b=>b&&b.name);
  if(!items.length) return alert('请先勾选或添加要采集的品牌');
  if(!ONLINE){
    return alert('当前未连接本地 RPA 服务（127.0.0.1:8765），无法启动采集。\n请打开在线控制台：' + API_BASE + '/\n或在 dewu-rpa 目录终端运行：python3 server.py');
  }
  return api('/run',{method:'POST',body:JSON.stringify({brands:items})})
    .then(r=>{ refreshState(); setFeedback('已加入采集队列：' + (r.queued||[]).join('、')); })
    .catch(e=>alert('启动采集失败：'+e.message));
}
function startOverseas(list){
  const items = (list||[]).filter(b=>b&&b.name);
  if(!items.length) return alert('请先添加品牌');
  if(!ONLINE) return alert('当前未连接本地 RPA 服务，无法联网核验专柜价。');
  return api('/overseas',{method:'POST',body:JSON.stringify({brands:items.map(b=>b.name)})})
    .then(r=>{ refreshState(); setFeedback('已加入专柜价核验队列：' + (r.queued||[]).join('、')); })
    .catch(e=>alert('核验专柜价失败：'+e.message));
}
function renderState(s){
  const a=s.app||{}, run=s.running||{}, q=s.queue||[];
  document.getElementById('statusGrid').innerHTML =
    `<div class="stat"><div class="l">本地 RPA 服务</div><div class="v" style="color:var(--green)">在线 · 127.0.0.1:8765</div></div>
     <div class="stat"><div class="l">macOS 辅助功能权限</div><div class="v">${a.accessibility?'<span class="pill ok">已授权</span>':'<span class="pill warn">未授权</span>'}</div></div>
     <div class="stat"><div class="l">当前任务</div><div class="v">${run.brand?esc(run.brand)+' · '+esc(run.status):'空闲'}</div></div>
     <div class="stat"><div class="l">排队中</div><div class="v">${q.length} 个品牌${q.length?'：'+esc(q.join('、')):''}</div></div>`;
  document.getElementById('progressBar').style.width = run.progress != null ? run.progress+'%' : (s.jobs&&s.jobs.length?'100%':'0%');
  document.getElementById('stopRun').disabled = !run.brand;
  const logs = (s.logs||[]);
  const box=document.getElementById('logBox');
  if(logs.length !== lastLogLen){
    box.innerHTML = logs.length ? logs.map(l=>`<span class="${l.includes('错误')||l.includes('失败')||l.includes('Traceback')?'err':l.includes('完成')||l.includes('->')?'ok':'dim'}">${esc(l)}</span>`).join('\n') : '<span class="dim">暂无任务日志，添加品牌后点击「启动采集」即可运行</span>';
    box.scrollTop = box.scrollHeight; lastLogLen = logs.length;
  }
}
function renderOffline(){
  document.getElementById('offlineHint').style.display='block';
  document.getElementById('offlineHint').innerHTML =
    `当前未连接本地 RPA 服务，处于离线查看模式（品牌可临时录入，但不能启动 GUI 采集）。<br>
     已启动服务时可 <a href="${API_BASE}/" target="_blank" style="color:var(--blue)">点此打开在线控制台 ${API_BASE}/ ↗</a>；
     若服务未启动，请在终端运行 <code>cd /Users/wayne/WorkBuddy/2026-12-24-08-13-17/dewu-rpa &amp;&amp; python3 server.py</code>。
     <button id="retryApi" style="margin-left:10px;padding:4px 10px">重新连接</button>`;
  const rb=document.getElementById('retryApi'); if(rb) rb.onclick=()=>probeBackend(true);
  document.getElementById('statusGrid').innerHTML =
    `<div class="stat"><div class="l">本地 RPA 服务</div><div class="v"><span class="pill warn">未连接 · 离线模式</span></div></div>
     <div class="stat"><div class="l">服务地址</div><div class="v" style="font-size:13px">${esc(API_BASE)}</div></div>`;
  document.getElementById('stopRun').disabled = true;
}
function setOnline(ok){
  ONLINE = ok;
  document.getElementById('offlineHint').style.display = ok ? 'none' : 'block';
  if(!ok) renderOffline();
}
let seenUpdated = null, lastJobKey = null, probing = false;
function reloadFresh(){
  // Static/preview copies (file:// or another port) must navigate to the live
  // console so the rebuilt index.html with new datasets is actually loaded.
  if(location.origin === API_BASE) location.reload();
  else location.href = API_BASE + '/' + location.search;
}
function refreshState(){
  if(!ONLINE) return;
  api('/state').then(s=>{
    BRANDS = s.brands || BRANDS;
    renderBrands(); renderState(s);
    const top = (s.jobs||[])[0] || null;
    const jobKey = top ? [top.brand, top.status, top.finished_at].join('|') : '';
    const dataChanged = seenUpdated !== null && s.datasets_updated_at && s.datasets_updated_at !== seenUpdated;
    const jobDone = lastJobKey !== null && jobKey !== lastJobKey && top && top.status === 'done';
    seenUpdated = s.datasets_updated_at;
    lastJobKey = jobKey;
    if(dataChanged || jobDone) reloadFresh();
  }).catch(()=>{ setOnline(false); });
}
function probeBackend(manual=false){
  if(probing) return Promise.resolve(ONLINE);
  probing = true;
  return api('/state',{timeoutMs:5000}).then(s=>{
    const wasOffline = !ONLINE;
    setOnline(true);
    BRANDS = s.brands || BRANDS;
    if(wasOffline) lastLogLen = -1;
    renderBrands(); renderState(s);
    if(seenUpdated === null){
      seenUpdated = s.datasets_updated_at;
      const top = (s.jobs||[])[0] || null;
      lastJobKey = top ? [top.brand, top.status, top.finished_at].join('|') : '';
    }
    if(manual) setFeedback('已连接本地 RPA 服务 ' + API_BASE);
    return true;
  }).catch(()=>{ setOnline(false); return false; }).finally(()=>{ probing = false; });
}
loadOfflineBrands();
renderOffline();
function addBrandNow(){
  const btn = document.getElementById('addBrand');
  const name=document.getElementById('bName').value.trim();
  if(!name){ setFeedback('请输入品牌名称（如 Nike / 花西子）', false); document.getElementById('bName').focus(); return; }
  const b={name, category:document.getElementById('bCategory').value,
           top:Math.max(1,Number(document.getElementById('bTop').value)||10),
           variants:Math.min(10,Math.max(1,Number(document.getElementById('bVariants').value)||10)), enabled:true};
  btn.disabled = true; const oldLabel = btn.textContent; btn.textContent = '添加中…';
  const finish = ()=>{ btn.disabled = false; btn.textContent = oldLabel; };
  if(ONLINE){
    api('/brands',{method:'POST',body:JSON.stringify(b)})
      .then(r=>{
        BRANDS = r.brands || BRANDS.concat([b]);
        renderBrands(); document.getElementById('bName').value='';
        setFeedback('✓ 已添加品牌「' + b.name + '」到列表（商品前 ' + b.top + '，细分销量前 ' + b.variants + '）。可勾选后点击「启动选中品牌采集」。');
      })
      .catch(e=>{
        setOnline(false);
        setFeedback('在线添加失败：' + e.message + '（请确认服务在线，或访问 ' + API_BASE + '/）', false);
      })
      .finally(finish);
  }else{
    const idx = BRANDS.findIndex(x=>x.name===b.name);
    if(idx>=0) BRANDS[idx] = {...BRANDS[idx], ...b}; else BRANDS.push(b);
    saveOfflineBrands(); renderBrands(); document.getElementById('bName').value='';
    setFeedback('已在本页列表加入「' + b.name + '」（离线模式）。要启动真实采集，请打开在线控制台：' + API_BASE + '/', false);
    finish();
  }
}
document.getElementById('addBrand').onclick = addBrandNow;
document.getElementById('bName').addEventListener('keydown', e=>{ if(e.key==='Enter') addBrandNow(); });
document.getElementById('runSelected').onclick=()=>startRun(BRANDS.filter(b=>b.enabled!==false));
document.getElementById('stopRun').onclick=()=>{ if(ONLINE) api('/stop',{method:'POST'}).then(()=>refreshState()).catch(e=>alert('停止失败：'+e.message)); };
renderBrandBar(); selectBrand(CURRENT_BRAND); renderBrands();
probeBackend();
setInterval(()=>{ if(!ONLINE) probeBackend(); else refreshState(); }, 2000);
</script>
</body>
</html>
"""


def build_dashboard(out_path: Path | None = None, state: dict[str, Any] | None = None) -> Path:
    """Write the multi-brand dashboard HTML with all discovered datasets embedded.

    Every rebuild first runs evidence-safe automatic cleanup (WebP conversion +
    pruning unreferenced screenshots), so rerunning data collection never leaves
    stale screenshots behind or requires a separate cleanup instruction.
    """
    from .cleanup_runs import auto_cleanup
    auto_cleanup(apply=True, convert_webp=True)
    datasets = discover_datasets()
    brands = load_brands()
    # Brand chips order follows configured brands first, then any extra datasets
    ordered = {b["name"]: datasets[b["name"]] for b in brands if b.get("name") in datasets}
    for k, v in datasets.items():
        ordered.setdefault(k, v)
    from .ui_builder import _embed_evidence_images
    ordered = {k: _embed_evidence_images(v, ROOT) for k, v in ordered.items()}
    ds_json = json.dumps(ordered, ensure_ascii=False).replace("</", "<\\/")
    br_json = json.dumps(brands, ensure_ascii=False).replace("</", "<\\/")
    content = DASHBOARD_HTML.replace("__DATASETS__", ds_json).replace("__BRANDS__", br_json)
    target = out_path or (ROOT / "index.html")
    target.write_text(content, encoding="utf-8")
    return target
