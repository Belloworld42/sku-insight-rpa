"""Generate a self-contained, offline interactive HTML dashboard for variant-level SKU data."""
from __future__ import annotations

import base64
import html
import io
import json
from pathlib import Path
from typing import Any

from PIL import Image

EVIDENCE_LABELS = {
    "series_popup_shot": "系列弹窗（按销量排序）",
    "sheet_open_shot": "最近购买弹层（打开时）",
    "sheet_filtered_shot": "最近购买弹层（筛选后）",
    "chart_shot": "价格趋势折线图",
    "timeline_tail_shot": "购买记录末条 / 100 条标注",
    "color_shot": "颜色选择",
    "chip_shot": "尺码 / 规格选择",
}
EVIDENCE_ORDER = list(EVIDENCE_LABELS)

HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8"/>
<meta name="viewport" content="width=device-width, initial-scale=1"/>
<title>细分 SKU 情报台 · __BRAND__</title>
<style>
:root{
  --bg:#f5f6f8; --panel:#ffffff; --line:#e5e8ee; --text:#1b2230; --muted:#6b7688;
  --accent:#d5304a; --accent-soft:#fdecef; --blue:#2f6fed; --green:#15996b; --amber:#c97a00;
  --shadow:0 1px 3px rgba(20,30,50,.06),0 8px 24px rgba(20,30,50,.04);
}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:14px/1.55 -apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei",sans-serif}
.wrap{max-width:1460px;margin:0 auto;padding:28px 26px 60px}
header{display:flex;justify-content:space-between;align-items:flex-start;gap:20px;flex-wrap:wrap;margin-bottom:22px}
h1{margin:0 0 6px;font-size:25px;letter-spacing:-.3px}
.sub{color:var(--muted);font-size:13px}
.badge{display:inline-flex;align-items:center;gap:6px;padding:4px 10px;border-radius:999px;background:var(--accent-soft);color:var(--accent);font-weight:600;font-size:12px}
.meta{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:10px 14px;font-size:12px;color:var(--muted);box-shadow:var(--shadow)}
.meta b{color:var(--text)}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:14px;margin-bottom:20px}
.kpi{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px 18px;box-shadow:var(--shadow)}
.kpi .lbl{font-size:12px;color:var(--muted)}
.kpi .val{font-size:26px;font-weight:700;margin-top:4px;letter-spacing:-.5px}
.kpi .hint{font-size:11px;color:var(--muted);margin-top:2px}
.toolbar{display:flex;gap:10px;flex-wrap:wrap;align-items:center;background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:12px 14px;box-shadow:var(--shadow);margin-bottom:16px}
input,select,button{font:inherit;border:1px solid var(--line);border-radius:9px;background:#fff;color:var(--text);padding:8px 12px;outline:none}
input:focus,select:focus{border-color:var(--accent);box-shadow:0 0 0 3px rgba(213,48,74,.1)}
input[type=search]{min-width:240px;flex:1}
button{cursor:pointer;transition:.15s}
button:hover{background:#fafbfc;border-color:#cfd6e2}
button.primary{background:var(--accent);border-color:var(--accent);color:#fff;font-weight:600}
button.primary:hover{background:#bf2740}
.count{margin-left:auto;color:var(--muted);font-size:12px}
table{width:100%;border-collapse:collapse;background:var(--panel);border:1px solid var(--line);border-radius:14px;overflow:hidden;box-shadow:var(--shadow)}
th{text-align:left;font-size:12px;color:var(--muted);font-weight:600;background:#fafbfc;padding:12px 12px;border-bottom:1px solid var(--line);white-space:nowrap}
td{padding:11px 12px;border-bottom:1px solid #f0f2f6;vertical-align:middle}
tr:last-child td{border-bottom:0}
tbody tr{cursor:pointer;transition:background .12s}
tbody tr:hover{background:#fdf7f8}
.rank{width:34px;height:34px;border-radius:9px;display:inline-flex;align-items:center;justify-content:center;font-weight:700;background:#f1f3f7;color:var(--muted)}
.rank.top{background:var(--accent);color:#fff}
.parent{font-size:12px;color:#6b7688;max-width:250px;line-height:1.35}
.title{font-weight:600;max-width:230px;line-height:1.4}
.code{font-size:11px;color:var(--muted);font-family:ui-monospace,SFMono-Regular,Menlo,monospace;margin-top:3px}
.num{font-variant-numeric:tabular-nums;font-weight:600}
.price{color:var(--accent);font-size:15px}
.pill{display:inline-block;padding:2px 8px;border-radius:6px;font-size:11px;font-weight:600;white-space:nowrap}
.pill.ok{background:#e8f7f1;color:var(--green)} .pill.warn{background:#fff4e3;color:var(--amber)} .pill.na{background:#f0f2f5;color:#8a94a4}
.spark{width:96px;height:30px;display:block}
.rowthumb{width:56px;height:62px;object-fit:contain;border:1px solid var(--line);border-radius:8px;background:#fff;cursor:zoom-in;display:block;transition:.15s}
.rowthumb:hover{border-color:var(--accent);transform:scale(1.04)}
.empty{padding:48px;text-align:center;color:var(--muted)}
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
</style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <div style="display:flex;align-items:center;gap:10px"><h1>目标 App 细分 SKU 销量与价格情报台</h1><span class="badge" id="brandBadge"></span></div>
      <div class="sub">粒度：色号 / 规格级细分 SKU · 数据来源：本机目标电商 App 真实界面采集 + 联网公开专柜价格检索 · 未获取项如实留空</div>
    </div>
    <div class="meta" id="metaBox"></div>
  </header>

  <div class="kpis" id="kpis"></div>

  <div class="toolbar">
    <input type="search" id="q" placeholder="搜索商品 / 色号 / 货号 / 来源..."/>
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
      <th style="width:76px">细分主图</th><th>#</th><th>所属商品（销量榜）</th><th>细分 SKU / 色号</th><th>细分销量（目标 App 原始展示）</th>
      <th>卖出 100 件所需时间</th><th>当前价格</th><th>近 90 天历史价格走势</th><th>日本专柜</th><th>韩国专柜</th><th>中国香港专柜</th>
    </tr></thead>
    <tbody id="rows"></tbody>
  </table>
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

<script id="dataset" type="application/json">__DATA__</script>
<script>
const DB = JSON.parse(document.getElementById('dataset').textContent);
const SKUS = DB.skus || [];
const META = DB.meta || {};
const IMGS = DB._img_registry || {};
const imgSrc = g => (IMGS[g.src] && IMGS[g.src].src) || g.src;
const fmt = (v,d=0)=> v==null ? '—' : Number(v).toLocaleString('zh-CN',{maximumFractionDigits:d,minimumFractionDigits:d});
const esc = s => String(s==null?'':s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const cur = c => ({CNY:'¥',JPY:'¥',KRW:'₩',HKD:'HK$'}[c]||(c||'')+' ');

document.getElementById('brandBadge').textContent = META.brand || '全部';
document.getElementById('metaBox').innerHTML =
  `采集时间：<b>${esc(META.collected_at||'—')}</b><br>排名口径：${esc(META.ranking||'—')}`;

function priceObj(s){ return s.current_price && s.current_price.value != null ? s.current_price : null; }
function hoursOf(t){ if(!t||t.value==null) return null; const u=(t.unit||'').toLowerCase();
  if(u.includes('小时')||u.includes('hour')||u==='h') return t.value;
  if(u.includes('天')||u.includes('day')||u==='d') return t.value*24;
  if(u.includes('分钟')||u.includes('min')) return t.value/60;
  if(u.includes('秒')||u.includes('sec')) return t.value/3600;
  return t.value; }
function overseasCount(s){ const o=s.overseas||{}; return ['JP','KR','HK'].filter(k=>o[k]&&o[k].price!=null).length; }

function kpiCard(lbl,val,hint){return `<div class="kpi"><div class="lbl">${lbl}</div><div class="val">${val}</div><div class="hint">${hint||''}</div></div>`;}
(function renderKpis(){
  const vol = SKUS.filter(s=>s.variant_sales_count!=null).sort((a,b)=>b.variant_sales_count-a.variant_sales_count)[0];
  const ov = SKUS.reduce((a,s)=>a+overseasCount(s),0);
  const exact = SKUS.filter(s=>(s.sell_100_time||{}).method==='app_variant_exact').length;
  document.getElementById('kpis').innerHTML =
    kpiCard('细分 SKU 数', SKUS.length, '来自销量前 '+new Set(SKUS.map(s=>s.parent_rank)).size+' 个商品') +
    kpiCard('最高细分销量', vol&&vol.variant_sales_count!=null?fmt(vol.variant_sales_count):'—', vol?esc((vol.variant_title||'').slice(0,20)):'服装类 App 未展示细分销量数值') +
    kpiCard('精确 100 条口径', exact+' / '+SKUS.length, '色号筛选后明确标注100条') +
    kpiCard('海外来源核验', ov+' / '+(SKUS.length*3), '日本 / 韩国 / 中国香港');
})();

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
  return `<div class="num">${fmt(t.value, t.value<10?1:0)} ${esc(t.unit||'')}</div><span class="pill ${exact?'ok':'warn'}">${exact?'色号筛选精确值':'末条参考'}</span>`;
}
function filtered(){
  const q=document.getElementById('q').value.trim().toLowerCase();
  const qa=document.getElementById('filterQuality').value;
  let list=SKUS.filter(s=>{
    if(q){ const blob=[s.parent_title,s.variant_title,s.variant_code,s.canonical,s.style_code,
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
    return `<tr data-idx="${esc(s.rank)}">
      <td>${s._thumb?`<img class="rowthumb" src="${s._thumb}" alt="${esc(s.variant_title||'细分 SKU')} 主图" data-full="${s._thumb}"/>`:'<span class="pill na">无图</span>'}</td>
      <td><span class="rank ${s.rank<=3?'top':''}">${esc(s.rank)}</span></td>
      <td><div class="parent">P${esc(s.parent_rank)} · ${esc(s.parent_title||'—')}</div><div class="code">${esc(s.parent_sales_label_raw||'')}</div></td>
      <td><div class="title">${esc(s.variant_title||'—')}</div><div class="code">${esc([s.variant_code,s.size].filter(Boolean).join(' · '))}</div></td>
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
    document.getElementById('lbCap').textContent=img.alt+' · 目标电商 App 真实截图裁剪（点击空白处关闭）';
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
    ? `<div class="evgrid">${imgs.map((g,i)=>`<figure class="ev"><figcaption>${esc(g.label)}</figcaption><img src="${imgSrc(g)}" data-lb="${i}" alt="${esc(g.label)}" loading="lazy"/><div class="evpath">${esc(g.path)}</div></figure>`).join('')}</div>`
    : '<div class="sub">无截图证据</div>';
  const samples=(s.timeline_samples||[]).slice().reverse();
  const sampleHtml=samples.length?`<table class="mini"><thead><tr><th>真实成交细分 SKU</th><th>成交价</th><th>相对时间</th></tr></thead><tbody>${samples.map(r=>`<tr><td>${esc(r.variant||'—')}</td><td>${r.price!=null?'¥'+fmt(r.price):'—'}</td><td>${esc(r.time_raw||'—')}</td></tr>`).join('')}</tbody></table>`:'<div class="sub">无成交样本</div>';
  document.getElementById('mBody').innerHTML=`
    <div class="grid2">
      <div class="card" style="margin-top:0"><h3>细分 SKU 核心指标</h3>
        <div class="kv"><span>所属商品（销量榜 P${esc(s.parent_rank)}）</span><span>${esc(s.parent_title||'—')}</span></div>
        <div class="kv"><span>细分 SKU / 色号</span><span><b>${esc(s.variant_title||'—')}</b></span></div>
        <div class="kv"><span>细分销量（系列弹窗色号卡片）</span><span>${s.variant_sales_label_raw?esc(s.variant_sales_label_raw)+' · 系列内销量排序 #'+esc(s.variant_rank_in_series||1):'App 未展示细分销量数值 · 系列销量排序 #'+esc(s.variant_rank_in_series||1)}</span></div>
        ${s.variant_sales_note?`<div class="kv"><span>销量口径说明</span><span style="max-width:60%;text-align:right;color:#6b7688">${esc(s.variant_sales_note)}</span></div>`:''}
        ${s.size_selection_note?`<div class="kv"><span>尺码选定依据</span><span style="max-width:60%;text-align:right;color:#6b7688">${esc(s.size_selection_note)}</span></div>`:''}
        <div class="kv"><span>${p&&p.price_type==='lowest_ask'?'当前价格（最低出价 · 细分缺货）':'当前价格（细分卡片价）'}</span><span>${p?`<b class="price num">${cur(p.currency)}${fmt(p.value)}</b>`:'未获取'} ${p?esc(p.size||''):''}</span></div>
        ${p&&p.source?`<div class="kv"><span>当前价格来源</span><span style="max-width:64%;text-align:right;font-size:11px;color:#6b7688">${esc(p.source)}</span></div>`:''}
        <div class="kv"><span>最近成交价 / 发售价</span><span>${s.last_deal_price!=null?'¥'+fmt(s.last_deal_price):'—'} / ${s.release_price!=null?'¥'+fmt(s.release_price):'—'}</span></div>
        <div class="kv"><span>色号筛选生效</span><span>${s.filter_applied?'<span class="pill ok">已按该细分筛选</span>':'<span class="pill warn">未确认筛选</span>'}</span></div>
        <div class="kv"><span>卖出 100 件所需时间</span><span>${t.value!=null?`<b>${fmt(t.value,t.value<10?1:0)} ${esc(t.unit||'')}</b>`:'未获取'}</span></div>
        <div class="kv"><span>口径 / 依据</span><span style="max-width:60%;text-align:right">${esc(t.formula||'—')}</span></div>
        ${s.timeline_scope_note?`<div class="kv"><span>口径补充</span><span style="max-width:60%;text-align:right;color:#c97a00">${esc(s.timeline_scope_note)}</span></div>`:''}
        <div class="kv"><span>采样时间</span><span>${esc(s.captured_at||'—')}</span></div>
      </div>
      <div class="card" style="margin-top:0"><h3>日 / 韩 / 中国香港专柜价格（附真实来源）</h3>${ovRows}
        <div class="note">所有价格均附可点击来源链接；未检索到可信来源时保持「未获取」，不做估算或填充。</div>
      </div>
    </div>
    <div class="card"><h3>该细分 SKU 近 90 天历史价格走势（目标电商 App 筛选色号后采集）</h3>${lineChart(s.price_history)}
      ${s.price_history_note?`<div class="note" style="color:#c97a00">${esc(s.price_history_note)}</div>`:''}
      <div class="legend"><span><i class="dot" style="background:#d5304a"></i>目标 App 价格</span>
      <span>成交均价：${s.avg_transaction_price!=null?'¥'+fmt(s.avg_transaction_price,2):'—'} · 想要人数：${fmt(s.want_count)}</span>
      <span>数据来源：${esc(s.price_history_source||'—')}</span></div></div>
    <div class="card"><h3>最近真实成交样本（购买记录原始 OCR）</h3>${sampleHtml}</div>
    <div class="card"><h3>采集证据（真实截图 · 点击可放大）</h3>${ev}</div>`;
  document.getElementById('overlay').classList.add('show');
  document.querySelectorAll('#mBody img[data-lb]').forEach(img=>img.onclick=()=>{
    const g=imgs[Number(img.dataset.lb)];
    document.getElementById('lbImg').src=imgSrc(g);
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
  const cols=['rank','parent_rank','parent_title','variant_title','variant_code','variant_sales_label_raw','sell_100_time','current_price','price_history','overseas','captured_at'];
  const rows=[cols.join(',')];
  for(const s of filtered()){
    const t=s.sell_100_time||{},p=priceObj(s)||{},o=s.overseas||{};
    const flat=[s.rank,s.parent_rank,s.parent_title,s.variant_title,s.variant_code,s.variant_sales_label_raw,
      `${t.value??''} ${t.unit??''}`,`${p.value??''}${p.price_type==='lowest_ask'?'（最低出价 · 细分缺货）':''}`,(s.price_history||[]).map(x=>`${x.date}:${x.price}`).join(' | '),
      ['JP','KR','HK'].map(k=>`${k}=${o[k]?.price??''}(${o[k]?.url??''})`).join(' | '),s.captured_at];
    rows.push(flat.map(v=>`"${String(v==null?'':v).replace(/"/g,'""')}"`).join(','));
  }
  const blob=new Blob(['\ufeff'+rows.join('\n')],{type:'text/csv;charset=utf-8'});
  const a=document.createElement('a'); a.href=URL.createObjectURL(blob);
  a.download=`细分SKU_${META.brand||'SKU'}_${(META.collected_at||'').slice(0,10)}.csv`; a.click();
};
render();
</script>
</body>
</html>
"""


_THUMB_CACHE: dict[str, dict[str, str]] = {}
_THUMB_SIG: tuple = ()


def _thumb_map() -> dict[str, dict[str, str]]:
    """Cached {brand: {rank: data-uri}} of genuine variant product thumbnails.

    Cache refreshes automatically when any dataset file changes (important for the
    long-running local console that rebuilds HTML after each RPA job).
    """
    global _THUMB_SIG
    from .core import DATA
    sig = tuple((p.name, p.stat().st_mtime) for p in sorted(DATA.glob("*_variant_data.json")))
    if not _THUMB_CACHE or sig != _THUMB_SIG:
        from .thumbnails import build_thumbs
        _THUMB_CACHE.clear()
        for brand, items in build_thumbs().items():
            _THUMB_CACHE[brand] = {x["rank"]: x["src"] for x in items}
        _THUMB_SIG = sig
    return _THUMB_CACHE


def _evidence_index(root: Path) -> dict[str, list[Path]]:
    """Basename index of runs/evidence/ so WebP-hard-linked evidence is always found."""
    from collections import defaultdict
    idx: dict[str, list[Path]] = defaultdict(list)
    ev = root / "runs" / "evidence"
    if ev.is_dir():
        for p in ev.rglob("*"):
            if p.is_file() and p.suffix.lower() in (".png", ".jpg", ".jpeg", ".webp"):
                idx[p.name.lower()].append(p)
    return idx


def _resolve_evidence_path(rel: str, root: Path, ev_idx: dict[str, list[Path]]) -> Path | None:
    p = Path(rel)
    candidates = [p if p.is_absolute() else root / p]
    if p.suffix.lower() != ".webp":
        candidates.append(candidates[0].with_suffix(".webp"))
    for name in {p.name.lower(), (p.stem + ".webp").lower()}:
        candidates.extend(ev_idx.get(name, ()))
    for c in candidates:
        if c.is_file():
            return c
    return None


def _embed_evidence_images(data: dict[str, Any], root: Path, max_width: int = 800,
                           quality: int = 68) -> dict[str, Any]:
    """Return a copy of `data` with evidence screenshots embedded once via an image registry.

    Embedding (rather than relative file paths) makes screenshots previewable both in
    offline file:// reports and through the built-in local HTTP console, which only
    serves index.html and JSON APIs. A registry avoids repeating the same base64
    screenshot (e.g. one series popup shared by 10 sub-SKUs) ten times over.
    """
    import hashlib
    registry: dict[str, dict[str, str]] = {}
    brand = str(data.get("meta", {}).get("brand", ""))
    tmap = _thumb_map().get(brand, {})
    ev_idx = _evidence_index(root)
    out = {**data, "skus": [], "_img_registry": registry}
    for s in data.get("skus", []):
        ev = s.get("evidence") or {}
        imgs: list[dict[str, str]] = []
        mixed_scope = bool(s.get("evidence_scope_warning"))
        for key in EVIDENCE_ORDER + [k for k in ev if k not in EVIDENCE_ORDER]:
            rel = ev.get(key)
            if not rel or not isinstance(rel, str):
                continue
            p = _resolve_evidence_path(rel, root, ev_idx)
            if p is None:
                continue
            k = str(p)
            img_id = "img_" + hashlib.sha1(k.encode("utf-8")).hexdigest()[:14]
            if img_id not in registry:
                try:
                    im = Image.open(p).convert("RGB")
                    if im.width > max_width:
                        im.thumbnail((max_width, int(max_width * 2)), Image.LANCZOS)
                    buf = io.BytesIO()
                    im.save(buf, format="JPEG", quality=quality, optimize=True)
                    registry[img_id] = {
                        "label": EVIDENCE_LABELS.get(key, key),
                        "path": rel,
                        "src": "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii"),
                    }
                except Exception:
                    continue
            label = EVIDENCE_LABELS.get(key, key)
            if mixed_scope and key in ("sheet_filtered_shot", "chart_shot", "timeline_tail_shot"):
                label += "（未筛选·全色号混合口径，未采纳）"
            imgs.append({
                "label": label,
                "key": key,
                "path": rel,
                "src": img_id,
            })
        out["skus"].append({**s, "_evidence_imgs": imgs, "_thumb": tmap.get(str(s.get("rank")), "")})
    return out


def build_html(data: dict[str, Any], out_path: Path, root: Path | None = None) -> Path:
    from .core import ROOT
    payload_data = _embed_evidence_images(data, root or ROOT)
    payload = json.dumps(payload_data, ensure_ascii=False).replace("</", "<\\/")
    brand = html.escape(str(data.get("meta", {}).get("brand", "")))
    content = HTML_TEMPLATE.replace("__DATA__", payload).replace("__BRAND__", brand)
    out_path.write_text(content, encoding="utf-8")
    return out_path
