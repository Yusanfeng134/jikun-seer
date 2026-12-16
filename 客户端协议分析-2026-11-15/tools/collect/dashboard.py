"""管理后台 v3：概览(多账号卡片) / 运行监控 / 埋点分析 / 对局记录(筛选+导出) / 方案对比 / 对手 / BP / 时段 / 授权 / 设置。"""

from __future__ import annotations

import csv
import glob
import io
import json
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
sys.path.insert(0, _HERE)

import paths                                # noqa: E402
import telemetry                            # noqa: E402

try:                                        # 埋点模块缺失时后台仍可启动（新页面降级）
    import telemetry_session as tel_session
except Exception:                           # noqa: BLE001
    tel_session = None

LIVE_DIR = os.path.join(paths.PKTCAP, "telemetry")


def load_live():
    """读取各账号实时心跳。"""
    out = []
    for f in glob.glob(os.path.join(LIVE_DIR, "live_*.json")):
        try:
            d = json.load(open(f, encoding="utf-8"))
        except Exception:                        # noqa: BLE001
            continue
        age = time.time() - float(d.get("ts") or 0)
        d["age"] = round(age, 1)
        d["online"] = age < 20
        qs = float(d.get("queue_start") or 0)
        d["queue_sec"] = round(time.time() - qs, 0) if qs and not d.get("in_battle") else 0
        st = float(d.get("started") or 0)
        d["uptime_min"] = round((time.time() - st) / 60, 1) if st else 0
        out.append(d)
    out.sort(key=lambda x: -x.get("uid", 0))
    return out


def account_stats():
    """按账号聚合战绩。"""
    try:
        ms = telemetry.load_matches(limit=5000)
    except Exception:                            # noqa: BLE001
        ms = []
    agg = {}
    for m in ms:
        uid = str(m.get("my_uid") or "?")
        a = agg.setdefault(uid, {"uid": uid, "total": 0, "win": 0, "lose": 0,
                                 "draw": 0, "rounds": 0, "inner": 0})
        a["total"] += 1
        r = m.get("result")
        if r in ("win", "lose", "draw"):
            a[r] += 1
        rv = m.get("rounds")
        a["rounds"] += (rv if isinstance(rv, (int, float))
                        else (len(rv) if isinstance(rv, list) else 0))
        if m.get("inner"):
            a["inner"] += 1
    for a in agg.values():
        a["rate"] = round(100.0 * a["win"] / a["total"], 1) if a["total"] else 0.0
        a["avg_rounds"] = round(a["rounds"] / a["total"], 1) if a["total"] else 0.0
    return sorted(agg.values(), key=lambda x: -x["total"])


PAGE = """<!DOCTYPE html><html lang="zh"><head><meta charset="utf-8">
<title>sanfeng 管理后台</title><style>
*{box-sizing:border-box}body{margin:0;font:14px/1.5 "Microsoft YaHei",sans-serif;
background:#0d141c;color:#cfdcea}
#app{display:flex;min-height:100vh}
#nav{width:170px;background:#0b1119;padding:14px 8px;flex:none}
#nav .logo{color:#63b3ff;font-weight:700;font-size:16px;padding:6px 10px 14px}
#nav a{display:block;color:#7b93ab;text-decoration:none;padding:9px 12px;border-radius:6px;margin:2px 0}
#nav a.active,#nav a:hover{background:#16232f;color:#4a9eff}
#main{flex:1;padding:18px 22px;min-width:0}
h1{font-size:19px;margin:0 0 14px}
.cards{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:14px}
.card{background:#111b26;border-radius:10px;padding:12px 16px;min-width:120px}
.card .k{color:#7b93ab;font-size:12px}.card .v{font-size:22px;font-weight:700;color:#fff}
.panel{background:#111b26;border-radius:10px;padding:14px;margin-bottom:14px;overflow:auto}
.panel h3{margin:0 0 10px;font-size:14px;color:#cfdcea}
table{width:100%;border-collapse:collapse;font-size:13px}
th,td{padding:6px 8px;text-align:left;border-bottom:1px solid #1d2c3a;white-space:nowrap}
th{color:#7b93ab;font-weight:400}
tr:hover td{background:#16232f}
.on{color:#4fd47a}.off{color:#ff7d7d}
.hide{display:none}
input,select,button{background:#16232f;color:#cfdcea;border:1px solid #1d2c3a;
border-radius:6px;padding:5px 8px;font:inherit}
button{cursor:pointer}button:hover{border-color:#4a9eff}
.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:10px}
.tag{background:#1d2c3a;border-radius:4px;padding:1px 6px;font-size:12px;color:#7b93ab}
</style></head><body><div id="app">
<div id="nav">
  <div class="logo">sanfeng</div>
  <a href="#" data-v="overview" class="active">概览</a>
  <a href="#" data-v="live">运行监控</a>
  <a href="#" data-v="tel">埋点分析</a>
  <a href="#" data-v="matches">对局记录</a>
  <a href="#" data-v="schemes">方案对比</a>
  <a href="#" data-v="opponents">对手分析</a>
  <a href="#" data-v="bp">BP 记录</a>
  <a href="#" data-v="hours">时段分布</a>
  <a href="#" data-v="license">授权管理</a>
  <a href="#" data-v="settings">设置</a>
</div>
<div id="main"><h1 id="title">概览</h1>
<div id="v-overview">
  <div class="cards" id="cards"></div>
  <div class="panel"><h3>最近 14 天趋势（对局数 / 胜率）</h3><div id="trend"></div></div>
<div class="panel"><h3>账号（多开）</h3><table id="tb-acc"></table></div>
  <div class="panel"><h3>最近对局</h3><div class="scroll"><table id="tb-recent"></table></div></div>
</div>
<div id="v-live" class="hide">
  <div class="panel"><h3>远程控制</h3>
    <div class="row">
      <button onclick="ctl('stop')">停止（打完本局）</button>
      <button onclick="ctl('ping')">测试连通</button>
      <span id="ctl-msg" class="tag"></span>
    </div>
    <p style="color:#7b93ab;font-size:12px">命令通过 control.json 下发，对战进程每 2 秒轮询。</p>
  </div>
  <div class="panel"><h3>实时状态</h3><table id="tb-live"></table></div>
</div>
<div id="v-tel" class="hide">
  <div class="cards" id="tel-cards"></div>
  <div class="panel"><h3>阶段耗时（客户端优化）</h3><table id="tb-tel-stage"></table></div>
  <div class="panel"><h3>轮询健康度 / 密钥质量</h3><table id="tb-tel-poll"></table></div>
  <div class="panel"><h3>网络命令（发送 / 接收）</h3><table id="tb-tel-cmd"></table></div>
  <div class="panel"><h3>风险与异常（疑似禁赛 / 失败原因）</h3><table id="tb-tel-risk"></table></div>
  <div class="panel"><h3>最近会话（实时）</h3><table id="tb-tel-live"></table></div>
  <div class="panel"><h3>会话列表（点击行查看事件明细）</h3>
    <div class="row"><button onclick="loadTel()">刷新</button><span id="tel-msg" class="tag"></span></div>
    <table id="tb-tel-sessions"></table></div>
  <div class="panel"><h3>事件明细 <span id="tel-detail-name" class="tag"></span></h3>
    <div style="max-height:420px;overflow:auto"><table id="tb-tel-events"></table></div></div>
</div>
<div id="v-matches" class="hide">
  <div class="row">
    <select id="f-acc"><option value="">全部账号</option></select>
    <select id="f-mode"><option value="">全部模式</option><option>3v3</option><option>6v6</option></select>
    <select id="f-res"><option value="">全部结果</option><option>win</option><option>lose</option><option>draw</option></select>
    <input id="f-date" placeholder="日期 20261119" size="12">
    <button id="btn-export">导出 CSV</button>
    <span id="m-count" class="tag"></span>
  </div>
  <div class="panel"><table id="tb-matches"></table></div>
</div>
<div id="v-schemes" class="hide">
  <div class="panel"><h3>方案战绩对比</h3><table id="tb-scheme"></table></div>
  <div class="panel"><h3>方案 × 对手（前 40 行）</h3><table id="tb-scheme-opp"></table></div>
</div>
<div id="v-opponents" class="hide">
  <div class="panel"><h3>危险对手（对我们胜率 ≤40%）</h3><table id="tb-danger"></table></div>
  <div class="panel"><h3>对手分析（按遭遇次数）</h3><table id="tb-opp"></table></div>
</div>
<div id="v-bp" class="hide">
  <div class="panel"><h3>首发分布（胜率）</h3><table id="tb-bp-first"></table></div>
  <div class="panel"><h3>禁选分布</h3><table id="tb-bp-ban"></table></div>
  <div class="panel"><h3>BP 记录（禁选 / 首发）</h3><table id="tb-bp"></table></div>
</div>
<div id="v-hours" class="hide"><div class="panel"><h3>时段分布（小时）</h3><div id="hours"></div></div></div>
<div id="v-license" class="hide">
  <div class="cards" id="lic-cards"></div>
  <div class="panel"><h3>到期提醒（7 天内 / 已过期）</h3><table id="tb-lic-remind"></table></div>
<div class="panel"><h3>按客户分组</h3><table id="tb-lic-cust"></table></div>
<div class="panel"><h3>卡密台账 <button onclick="copyAll()" style="float:right">全部复制</button><button onclick="window.location='/api/licenses.csv'" style="float:right;margin-right:8px">导出 CSV</button></h3><div class="row">
  <input id="lic-q" placeholder="搜索 激活码/客户/机器码/米米号" size="28" oninput="renderLicense()">
  <select id="lic-st" onchange="renderLicense()">
    <option value="">全部状态</option><option>正常</option><option>即将到期</option><option>已过期</option>
  </select>
  <span id="lic-count" class="tag"></span>
</div><table id="tb-lic"></table></div>
</div>
<div id="v-settings" class="hide"><div class="panel"><h3>运行设置</h3>
<div class="row" id="set-form"></div>
<button id="btn-save">保存配置</button> <span id="set-msg" class="tag"></span></div></div>
</div></div>
<script>
const $=id=>document.getElementById(id);
const V=['overview','live','tel','matches','schemes','opponents','bp','hours','license','settings'];
const T={overview:'概览',live:'运行监控',tel:'埋点分析',matches:'对局记录',schemes:'方案对比',opponents:'对手分析',
         bp:'BP 记录',hours:'时段分布',license:'授权管理',settings:'设置'};
let DATA={ms:[],live:[],acc:[]};
document.querySelectorAll('#nav a').forEach(a=>a.onclick=e=>{e.preventDefault();
  V.forEach(v=>$('v-'+v).classList.add('hide'));
  document.querySelectorAll('#nav a').forEach(x=>x.classList.remove('active'));
  a.classList.add('active');$('v-'+a.dataset.v).classList.remove('hide');
  $('title').textContent=T[a.dataset.v];});
function h(tag,rows,cols){let s='<tr>'+cols.map(c=>'<th>'+c+'</th>').join('')+'</tr>';
  (rows||[]).forEach(r=>{s+='<tr>'+r.map(c=>'<td>'+c+'</td>').join('')+'</tr>'});
  $(tag).innerHTML=s||'<tr><td style="color:#7b93ab">暂无数据</td></tr>';}
function fmt(ts){if(!ts)return '-';const d=new Date(ts*1000);if(isNaN(d))return ts;
  return d.toLocaleString('zh-CN',{month:'2-digit',day:'2-digit',hour:'2-digit',minute:'2-digit'});}
let TEL={sum:null,sessions:[],live:[]};
function telFmt(v){return (v===null||v===undefined||v==='')?'-':v;}
async function loadTel(){
  try{
    TEL.sum=await (await fetch('/api/tel_summary')).json();
    TEL.sessions=await (await fetch('/api/tel_sessions')).json();
    TEL.live=await (await fetch('/api/tel_live')).json();
    renderTel();
  }catch(e){if($('tel-msg'))$('tel-msg').textContent='加载失败: '+e;}
}
function renderTel(){
  const s=TEL.sum||{},ms=s.matches||{},key=s.key||{},poll=s.poll||{},gd=s.guards||{};
  const cards=[['会话数',telFmt(s.sessions)],['事件数',telFmt(s.events)],
    ['失败会话',telFmt(s.failure_sessions)],['风险事件',telFmt(gd.total)],
    ['密钥命中率',(key.avg_rate===null||key.avg_rate===undefined)?'-':(key.avg_rate*100).toFixed(1)+'%'],
    ['匹配局数',telFmt(ms.total)],['匹配胜率',(ms.rate===null||ms.rate===undefined)?'-':ms.rate+'%'],
    ['决策记录',telFmt(s.decisions)],['状态快照',telFmt(s.snapshots)]];
  $('tel-cards').innerHTML=cards.map(([k,v])=>'<div class="card"><div class="k">'+k+
    '</div><div class="v">'+v+'</div></div>').join('');
  const st=Object.entries(s.stages||{});
  h('tb-tel-stage',st.map(([n,a])=>[n,telFmt(a.count),a.ok+'/'+a.fail,
    telFmt(a.avg_ms),telFmt(a.p95_max),telFmt(a.max_ms),a.error||'-']),
    ['阶段','次数','成功/失败','平均ms','p95ms','最大ms','失败原因']);
  const pollRows=[['轮询会话',telFmt(poll.sessions)],['总窗口(s)',telFmt(poll.seconds)],
    ['45137 发送',telFmt(poll.sent_45137)],['45139 发送',telFmt(poll.sent_45139)],
    ['收包字节',telFmt(poll.rx_bytes)],['收帧',telFmt(poll.rx_frames)],
    ['间隔 p95 均/最大',(poll.p95_avg===null||poll.p95_avg===undefined?'-':poll.p95_avg)+
      ' / '+(poll.p95_max===null||poll.p95_max===undefined?'-':poll.p95_max)+' ms'],
    ['断线会话',telFmt(poll.disconnects)],
    ['密钥会话',telFmt(key.sessions)],
    ['命中率 均/最低',(key.avg_rate===null||key.avg_rate===undefined?'-':
      (key.avg_rate*100).toFixed(1)+'%')+' / '+(key.min_rate===null||key.min_rate===undefined?'-':
      (key.min_rate*100).toFixed(1)+'%')],
    ['密钥耗时 均/最大',(key.avg_elapsed_ms===null||key.avg_elapsed_ms===undefined?'-':
      key.avg_elapsed_ms)+' / '+(key.max_elapsed_ms===null||key.max_elapsed_ms===undefined?'-':
      key.max_elapsed_ms)+' ms']];
  h('tb-tel-poll',pollRows,['指标','值']);
  const cmds={};
  Object.entries(s.net_sent||{}).forEach(([c,n])=>{cmds[c]=cmds[c]||{s:0,r:0};cmds[c].s+=n;});
  Object.entries(s.net_recv||{}).forEach(([c,n])=>{cmds[c]=cmds[c]||{s:0,r:0};cmds[c].r+=n;});
  h('tb-tel-cmd',Object.entries(cmds).sort((a,b)=>(b[1].s+b[1].r)-(a[1].s+a[1].r))
    .map(([c,o])=>[c,o.s,o.r]),['命令','发送','接收']);
  const risk=[];
  (gd.reasons||[]).forEach(([r,n])=>risk.push(['<span style="color:#ff7d7d">风险</span>',r,n]));
  (s.failure_reasons||[]).forEach(([r,n])=>risk.push(['<span style="color:#d0b45a">失败</span>',r,n]));
  h('tb-tel-risk',risk,['类型','原因','次数']);
  h('tb-tel-live',(TEL.live||[]).map(x=>[x.client,x.session_id,
    x.status==='running'?'<span class="on">进行中</span>':'<span class="off">刚结束</span>',
    x.age_s+'s',x.events,(x.last?(x.last.stage+'.'+x.last.event):'-')]),
    ['客户端','会话','状态','静默','事件','最后事件']);
  const rows=(TEL.sessions||[]);
  let rowsHtml='<tr>'+['文件','客户端','开始','时长s','事件','状态','风险','密钥命中率','轮询p95','收包','匹配','决策']
    .map(c=>'<th>'+c+'</th>').join('')+'</tr>';
  rows.forEach(r=>{
    const m=r.match||{};
    const result=m.won===true?'胜':(m.won===false?'负':'-');
    rowsHtml+='<tr style="cursor:pointer" onclick="showTelSession(\\''+r.file+'\\')">'
      +'<td>'+r.file+'</td><td>'+r.client+'</td><td>'+r.started+'</td>'
      +'<td>'+telFmt(r.duration_s)+'</td><td>'+r.events+'</td>'
      +'<td>'+(r.ended?(r.ok?'<span class="on">正常</span>':'<span class="off">异常</span>'):
        '<span class="on">进行中</span>')+'</td>'
      +'<td>'+(r.guard_count||'')+'</td>'
      +'<td>'+(r.key_rate===null||r.key_rate===undefined?'-':(r.key_rate*100).toFixed(1)+'%')+'</td>'
      +'<td>'+telFmt(r.poll_p95)+'</td><td>'+telFmt(r.rx_bytes)+'</td>'
      +'<td>'+result+'/'+(m.rounds||0)+'</td><td>'+r.decisions+'</td></tr>';
  });
  $('tb-tel-sessions').innerHTML=rowsHtml;
  const navT=[...document.querySelectorAll('#nav a')].find(a=>a.dataset.v==='tel');
  if(navT){const n=(gd.total||0);
    navT.innerHTML='埋点分析'+(n?' <span style="background:#ff7d7d;color:#04121f;'+
      'border-radius:9px;padding:0 6px;font-size:11px">'+n+'</span>':'');}
}
async function showTelSession(file){
  try{
    $('tel-detail-name').textContent=file;
    const d=await (await fetch('/api/tel_session?file='+encodeURIComponent(file))).json();
    if(d.error){h('tb-tel-events',[[d.error]],['错误']);return;}
    const rows=(d.events||[]).map(e=>[e.ts,e.stage,e.event,e.level||'',
      JSON.stringify(e.data||{}).slice(0,200)]);
    h('tb-tel-events',rows,['ts','阶段','事件','级别','data']);
    if($('tel-msg'))$('tel-msg').textContent='事件 '+d.events_shown+' / '+d.events_total;
  }catch(e){h('tb-tel-events',[['加载失败: '+e]],['错误']);}
}
function renderTrend(){
  const days=14, now=new Date(), buckets=[];
  for(let i=days-1;i>=0;i--){
    const d=new Date(now.getTime()-i*86400000);
    buckets.push({label:(d.getMonth()+1)+'/'+d.getDate(),k:d.toISOString().slice(0,10),
                  n:0,w:0});
  }
  const idx={};buckets.forEach((b,i)=>idx[b.k]=i);
  (DATA.ms||[]).forEach(m=>{
    const k=new Date(m.ts).toISOString().slice(0,10);
    if(k in idx){const b=buckets[idx[k]];b.n++;if(m.result==='win')b.w++;}
  });
  const W=640,H=170,pad=28;
  const maxN=Math.max(1,...buckets.map(b=>b.n));
  const bw=(W-pad*2)/days;
  let bars='',pts=[];
  buckets.forEach((b,i)=>{
    const h=(b.n/maxN)*(H-pad*2);
    const x=pad+i*bw+2, y=H-pad-h;
    bars+='<rect x="'+x+'" y="'+y+'" width="'+(bw-4)+'" height="'+h+
      '" rx="2" fill="#3f8cff" opacity="0.75"><title>'+b.label+' 对局 '+b.n+'</title></rect>';
    const rate=b.n?b.w/b.n:0;
    pts.push([pad+i*bw+bw/2, H-pad-rate*(H-pad*2)]);
  });
  const line=pts.map((p,i)=>(i?'L':'M')+p[0].toFixed(1)+' '+p[1].toFixed(1)).join(' ');
  let labels='';
  buckets.forEach((b,i)=>{ if(i%2===0)
    labels+='<text x="'+(pad+i*bw+bw/2)+'" y="'+(H-8)+'" fill="#7b93ab" font-size="9" '+
      'text-anchor="middle">'+b.label+'</text>';});
  $('trend').innerHTML='<svg width="'+W+'" height="'+H+'">'+bars+
    '<path d="'+line+'" fill="none" stroke="#4fd47a" stroke-width="1.6"/>'+
    labels+
    '<text x="'+pad+'" y="'+(pad-10)+'" fill="#7b93ab" font-size="10">柱=对局数 线=胜率</text></svg>';
}
function renderCards(){
  const s=DATA.sum,acc=DATA.acc;
  const cards=[['总局数',s.total],['胜率',(s.rate||0).toFixed(1)+'%'],
    ['胜/负',s.win+' / '+s.lose],['平均回合',(s.avg_rounds||0).toFixed(1)],
    ['账号数',acc.length],['在线',DATA.live.filter(x=>x.online).length]];
  $('cards').innerHTML=cards.map(([k,v])=>'<div class="card"><div class="k">'+k+'</div><div class="v">'+v+'</div></div>').join('');
}
function renderAcc(){
  h('tb-acc',DATA.acc.map(a=>[a.uid,a.total,a.win+'/'+a.lose,'<b style="color:'+
    (a.rate>=50?'#4fd47a':'#ff7d7d')+'">'+a.rate+'%</b>',a.avg_rounds,a.inner]),['账号','局数','胜/负','胜率','平均回合','内配']);
}
function renderRecent(){
  h('tb-recent',DATA.ms.slice(0,20).map(m=>[fmt(m.ts),m.mode||'',m.my_uid||'',
    m.opp_uid||'',m.scheme||'-',m.result||'',m.rounds||0]),['时间','模式','账号','对手','方案','结果','回合']);
}
function renderLive(){
  h('tb-live',DATA.live.map(x=>[
    x.uid,'<span class="'+(x.online?'on':'off')+'">'+(x.online?'在线':'离线')+'</span>',
    x.mode||'',x.state||'',x.in_battle?'对战中':'排队',Math.round(x.queue_sec||0)+'s',
    (x.uptime_min||0)+'min',x.age+'s']),['账号','状态','模式','阶段','战斗','排队','运行','心跳']);
}
function matchRows(){
  const fa=$('f-acc').value,fm=$('f-mode').value,fr=$('f-res').value,fd=$('f-date').value;
  return DATA.ms.filter(m=>(!fa||String(m.my_uid)===fa)&&(!fm||m.mode===fm)&&
    (!fr||m.result===fr)&&(!fd||String(m.ts).replace(/-/g,'').startsWith?false:false||
      new Date(m.ts).toISOString().slice(0,10).replace(/-/g,'')===fd));
}
function renderMatches(){
  const rows=matchRows();
  $('m-count').textContent='共 '+rows.length+' 局';
  h('tb-matches',rows.slice(0,300).map(m=>[fmt(m.ts),m.mode,m.my_uid,m.opp_uid,
    m.scheme||'-',m.result,m.rounds,m.inner?'内配':'']),['时间','模式','账号','对手','方案','结果','回合','']);
}
function renderSchemes(){
  const g={};
  DATA.ms.forEach(m=>{const k=m.scheme||'(未记录)';
    const o=g[k]||(g[k]={n:0,w:0,l:0,d:0,r:0,inner:0,m3:0,m6:0});
    o.n++;o.r+=(typeof m.rounds==='number'?m.rounds:0);
    if(m.result==='win')o.w++;else if(m.result==='lose')o.l++;else if(m.result==='draw')o.d++;
    if(m.inner)o.inner++;
    if(m.mode==='3v3')o.m3++;else if(m.mode==='6v6')o.m6++;});
  const rows=Object.entries(g).sort((a,b)=>b[1].n-a[1].n).map(([k,o])=>{
    const rate=o.n?(100*o.w/o.n):0;
    return [k,o.n,o.w+'/'+o.l+'/'+o.d,
      '<b style="color:'+(rate>=50?'#4fd47a':'#ff7d7d')+'">'+rate.toFixed(1)+'%</b>',
      o.n?(o.r/o.n).toFixed(1):'-',o.m3,o.m6,o.inner];});
  h('tb-scheme',rows,['方案','局数','胜/负/平','胜率','平均回合','3v3','6v6','内配']);
  // 方案 × 对手
  const c={};
  DATA.ms.forEach(m=>{const k=(m.scheme||'-')+'|'+(m.opp_uid||0);
    const o=c[k]||(c[k]={s:m.scheme||'-',u:m.opp_uid||0,n:0,w:0});
    o.n++;if(m.result==='win')o.w++;});
  const cr=Object.values(c).filter(o=>o.u).sort((a,b)=>b.n-a.n).slice(0,40)
    .map(o=>[o.s,o.u,o.n,o.w,o.n?(100*o.w/o.n).toFixed(0)+'%':'-']);
  h('tb-scheme-opp',cr,['方案','对手uid','遭遇','胜','胜率']);
}
async function renderDangers(){
  try{
    const rows=await (await fetch('/api/dangers')).json();
    const d=(rows||[]).filter(x=>x.danger);
    h('tb-danger',d.map(x=>[x.uid,x.wins+'/'+x.losses,x.rate+'%',
      '<span class="tag">'+(x.lineup||[]).slice(0,4).join(' / ')+'</span>']),
      ['对手uid','胜/负','胜率','历史阵容（BP 会优先禁）']);
  }catch(e){}
}
function renderOpp(){
  const g={};DATA.ms.forEach(m=>{const k=String(m.opp_uid||0);
    const o=g[k]||(g[k]={uid:k,n:0,w:0,l:0});o.n++;
    if(m.result==='win')o.w++;if(m.result==='lose')o.l++;});
  h('tb-opp',Object.values(g).sort((a,b)=>b.n-a.n).slice(0,50).map(o=>
    [o.uid,o.n,o.w,o.l,o.n?(100*o.w/o.n).toFixed(0)+'%':'-']),['对手uid','遭遇','胜','负','胜率']);
}
function renderBP(){
  // 首发分布
  const f={},b={};
  DATA.ms.forEach(m=>{const bp=m.bp||{};
    const s2=(bp.stage2_names||[]).filter(x=>x&&x[0]!=='#');
    const pick=s2[0]||((bp.stage2||[]).filter(x=>x)[0]?'槽'+(bp.stage2||[]).filter(x=>x)[0]:'');
    if(pick){const o=f[pick]||(f[pick]={n:0,w:0,r:0});o.n++;
      if(m.result==='win')o.w++;o.r+=(typeof m.rounds==='number'?m.rounds:0);}
    const bans=(bp.stage1_names||[]).filter(x=>x&&x[0]!=='#');
    if(!bans.length){const raw=(bp.stage1||[]).filter(x=>x);
      raw.forEach(x=>{const k='槽'+x;b[k]=(b[k]||0)+1});}
    else bans.forEach(x=>{b[x]=(b[x]||0)+1});});
  const fr=Object.entries(f).sort((a,b2)=>b2[1].n-a[1].n).map(([k,o])=>
    [k,o.n,o.w,o.n?(100*o.w/o.n).toFixed(1)+'%':'-',o.n?(o.r/o.n).toFixed(1):'-']);
  h('tb-bp-first',fr,['首发精灵','次数','胜','胜率','平均回合']);
  const br=Object.entries(b).sort((a,b2)=>b2[1]-a[1]).map(([k,n])=>[k,n]);
  h('tb-bp-ban',br,['被禁精灵/槽位','次数']);

  h('tb-bp',DATA.ms.filter(m=>m.bp).slice(0,60).map(m=>[fmt(m.ts),
    ((m.bp.stage1||[]).filter(x=>x).join(',')||'-'),((m.bp.stage2||[]).filter(x=>x)[0]||'-'),
    m.opp_uid,m.result]),['时间','禁选','首发','对手','结果']);
}
function renderHours(){
  const c=Array(24).fill(0);
  DATA.ms.forEach(m=>{const d=new Date(m.ts);if(!isNaN(d))c[d.getHours()]++});
  const mx=Math.max(1,...c);
  $('hours').innerHTML=c.map((n,i)=>'<div style="display:flex;align-items:center;gap:8px;margin:2px 0">'+
    '<span style="width:40px;color:#7b93ab">'+String(i).padStart(2,'0')+'时</span>'+
    '<div style="background:#4a9eff;height:12px;width:'+(n/mx*420)+'px;border-radius:3px"></div>'+
    '<span style="color:#7b93ab">'+n+'</span></div>').join('');
}
let LIC={list:[],stats:{}};
function renderLicense(){
  const stt=LIC.stats||{};
  $('lic-cards').innerHTML=[['总数',stt.total||0],['正常',stt.active||0],
    ['即将到期',stt.soon||0],['已过期',stt.expired||0],['绑机',stt.bound||0]]
    .map(([k,v])=>'<div class="card"><div class="k">'+k+'</div><div class="v">'+v+'</div></div>').join('');
  const color=s=>({'正常':'#4fd47a','即将到期':'#d0b45a','已过期':'#ff7d7d'})[s]||'#7b93ab';
  const q=($('lic-q')?$('lic-q').value:'').trim().toLowerCase();
  const st=($('lic-st')?$('lic-st').value:'');
  const rows=(LIC.list||[]).filter(x=>{
    if(st&&x.status!==st) return false;
    if(!q) return true;
    return [x.code,x.masked,x.customer,x.machine,x.uid,x.note]
      .some(v=>String(v||'').toLowerCase().includes(q));
  });
  if($('lic-count'))$('lic-count').textContent='显示 '+rows.length+' / '+((LIC.list||[]).length);
  h('tb-lic',rows.map(x=>['<span title="'+x.code+'">'+
    (x.masked||x.code)+'</span> <button onclick="copyCode(this.dataset.code)" data-code="'+x.code+'">复制</button>',
    x.customer||'-',
    x.machine||'未绑定',x.uid||'-',x.expire_str,
    x.days_left+' 天','<span style="color:'+color(x.status)+'">'+x.status+'</span>',
    x.note||'']),['激活码','客户','机器码','米米号','到期','剩余','状态','备注']);
}
function copyText(t){
  if(navigator.clipboard&&navigator.clipboard.writeText){
    navigator.clipboard.writeText(t).then(()=>toast('已复制'),()=>fallbackCopy(t));
  }else{fallbackCopy(t);}
}
function fallbackCopy(t){
  const ta=document.createElement('textarea');ta.value=t;ta.style.position='fixed';
  ta.style.opacity='0';document.body.appendChild(ta);ta.select();
  try{document.execCommand('copy');toast('已复制');}catch(e){toast('复制失败');}
  document.body.removeChild(ta);
}
function toast(msg){
  let d=document.getElementById('toast');
  if(!d){d=document.createElement('div');d.id='toast';
    d.style.cssText='position:fixed;right:20px;bottom:20px;background:#4a9eff;color:#04121f;'+
      'padding:8px 14px;border-radius:8px;font-size:13px;z-index:99;transition:opacity .3s';
    document.body.appendChild(d);}
  d.textContent=msg;d.style.opacity='1';
  clearTimeout(d._t);d._t=setTimeout(()=>{d.style.opacity='0'},1200);
}
function copyCode(code){copyText(code);}
function copyAll(){
  const codes=(LIC.list||[]).map(x=>x.code).filter(Boolean);
  if(!codes.length){toast('没有可复制的激活码');return;}
  copyText(codes.join(String.fromCharCode(10)));
}
async function ctl(action){
  const r=await fetch('/api/control',{method:'POST',body:JSON.stringify({action})});
  const j=await r.json();
  $('ctl-msg').textContent=j.ok?('已下发: '+action):('失败: '+j.error);
}
function renderRemind(){
  const list=(LIC.list||[]);
  const soon=list.filter(x=>x.status==='即将到期'||x.status==='已过期')
                 .sort((a,b)=>a.days_left-b.days_left);
  const n=soon.length;
  const navA=[...document.querySelectorAll('#nav a')].find(a=>a.dataset.v==='license');
  if(navA) navA.innerHTML='授权管理'+(n?' <span style="background:#ff7d7d;color:#04121f;'+
    'border-radius:9px;padding:0 6px;font-size:11px">'+n+'</span>':'');
  h('tb-lic-remind',soon.map(x=>{
    const c=x.status==='已过期'?'#ff7d7d':(x.days_left<=3?'#ff7d7d':'#d0b45a');
    return [x.masked||x.code,x.customer||'-',x.expire_str,
      '<b style="color:'+c+'">'+x.days_left+' 天</b>',x.status,
      '<button onclick="copyCode(this.dataset.code)" data-code="'+x.code+'">复制</button>'];
  }),['激活码','客户','到期日','剩余','状态','操作']);
}
function renderCustomers(){
  const g={};
  (LIC.list||[]).forEach(x=>{
    const k=x.customer||'(未填客户)';
    const o=g[k]||(g[k]={n:0,ok:0,soon:0,exp:0,days:0,last:0,min:1e9});
    o.n++;
    o.days+=Number(x.days||0);
    if(Number(x.created||0)>o.last)o.last=Number(x.created||0);
    if(x.status==='正常')o.ok++;
    else if(x.status==='即将到期')o.soon++;
    else o.exp++;
    if(x.days_left<o.min)o.min=x.days_left;
  });
  const entries=Object.entries(g).sort((a,b)=>b[1].days-a[1].days)
    .map(([k,o])=>[k,o.n,o.days,o.ok,o.soon,o.exp,
      o.last?new Date(o.last*1000).toLocaleDateString('zh-CN'):'-',
      o.min===1e9?'-':o.min+' 天']);
  h('tb-lic-cust',entries,['客户','卡数','累计天数','正常','即将到期','已过期','最近开通','最近到期']);
}
async function loadLicense(){LIC=await (await fetch('/api/licenses')).json();renderLicense();renderRemind();renderCustomers();}
let CFG={};
const FIELDS=[['interval_ms','出招间隔ms'],['jitter','抖动比例'],
  ['long_pause_p','长停顿概率'],['lobby_wait','大厅停留秒'],
  ['rest_every','每N局休息'],['rest_minutes','休息分钟'],
  ['queue_timeout_sec','排队超时秒']];
async function loadCfg(){CFG=await (await fetch('/api/config')).json();renderSettings();}
function renderSettings(){
  $('set-form').innerHTML=FIELDS.map(([k,label])=>
    '<label style="color:#7b93ab">'+label+'<br><input id="c-'+k+'" value="'+
    (CFG[k]!==undefined?CFG[k]:'')+'" size="8"></label>').join('');
}
async function saveCfg(){
  const body={};FIELDS.forEach(([k])=>{const v=$('c-'+k).value;
    if(v!=='')body[k]=isNaN(Number(v))?v:Number(v)});
  const r=await fetch('/api/config',{method:'POST',body:JSON.stringify(body)});
  CFG=await r.json();$('set-msg').textContent='已保存 ✓';renderSettings();
}
async function load(){
  DATA.sum=await (await fetch('/api/summary')).json();
  DATA.ms=await (await fetch('/api/matches')).json();
  DATA.live=await (await fetch('/api/live')).json();
  DATA.acc=await (await fetch('/api/accounts')).json();
  const sel=$('f-acc');const cur=sel.value;
  sel.innerHTML='<option value="">全部账号</option>'+DATA.acc.map(a=>
    '<option value="'+a.uid+'">'+a.uid+'</option>').join('');
  sel.value=cur;
  renderCards();renderTrend();renderAcc();renderRecent();renderLive();renderMatches();
  renderSchemes();loadLicense();renderOpp();renderDangers();renderBP();renderHours();loadCfg();
  loadTel();
}
$('f-acc').onchange=renderMatches;$('f-mode').onchange=renderMatches;
$('f-res').onchange=renderMatches;$('f-date').oninput=renderMatches;
$('btn-export').onclick=()=>{window.location='/api/export.csv'};
$('btn-save').onclick=saveCfg;
load();setInterval(load,10000);
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    def _send(self, code, body, ctype="application/json; charset=utf-8"):
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):                           # noqa: N802
        return self.do_GET()

    def do_GET(self):                            # noqa: N802
        _url = urlparse(self.path)
        p = _url.path
        qs = parse_qs(_url.query)
        if p in ("/", "/index.html"):
            return self._send(200, PAGE, "text/html; charset=utf-8")
        # ---- 埋点分析（客户端统一埋点 session_*.jsonl，见 telemetry_session.py）----
        if p.startswith("/api/tel"):
            if tel_session is None:
                return self._send(200, json.dumps(
                    {"error": "telemetry_session 模块不可用（后台其他功能不受影响）"},
                    ensure_ascii=False))
        if p == "/api/tel_summary":
            try:
                return self._send(200, json.dumps(tel_session.summary(),
                                                  ensure_ascii=False))
            except Exception as e:               # noqa: BLE001
                return self._send(200, json.dumps({"error": str(e)}))
        if p == "/api/tel_sessions":
            try:
                return self._send(200, json.dumps(tel_session.sessions(limit=100),
                                                  ensure_ascii=False))
            except Exception as e:               # noqa: BLE001
                return self._send(200, json.dumps({"error": str(e)}))
        if p == "/api/tel_session":
            f = (qs.get("file") or [""])[0]
            try:
                return self._send(200, json.dumps(tel_session.session_detail(f),
                                                  ensure_ascii=False))
            except Exception as e:               # noqa: BLE001
                return self._send(200, json.dumps({"error": str(e)}))
        if p == "/api/tel_live":
            try:
                return self._send(200, json.dumps(tel_session.live(),
                                                  ensure_ascii=False))
            except Exception as e:               # noqa: BLE001
                return self._send(200, json.dumps({"error": str(e)}))
        if p == "/api/tel_export.csv":
            try:
                data = tel_session.export_csv().encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/csv; charset=utf-8")
                self.send_header("Content-Disposition",
                                 "attachment; filename=telemetry_sessions.csv")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                return self.wfile.write(data)
            except Exception as e:               # noqa: BLE001
                return self._send(200, json.dumps({"error": str(e)}))
        if p == "/api/summary":
            try:
                return self._send(200, json.dumps(telemetry.summary(), ensure_ascii=False))
            except Exception as e:               # noqa: BLE001
                return self._send(200, json.dumps({"error": str(e)}))
        if p == "/api/matches":
            try:
                return self._send(200, json.dumps(telemetry.load_matches(limit=5000),
                                                  ensure_ascii=False))
            except Exception as e:               # noqa: BLE001
                return self._send(200, json.dumps({"error": str(e)}))
        if p == "/api/config":
            try:
                import config as runtime_cfg
                if self.command == "POST":
                    n = int(self.headers.get("Content-Length") or 0)
                    patch = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
                    return self._send(200, json.dumps(runtime_cfg.save(patch),
                                                      ensure_ascii=False))
                return self._send(200, json.dumps(runtime_cfg.load(force=True),
                                                  ensure_ascii=False))
            except Exception as e:               # noqa: BLE001
                return self._send(200, json.dumps({"error": str(e)}))
        if p == "/api/licenses":
            try:
                import licenses as lic_mod
                return self._send(200, json.dumps(
                    {"list": lic_mod.list_ledger(), "stats": lic_mod.stats()},
                    ensure_ascii=False))
            except Exception as e:               # noqa: BLE001
                return self._send(200, json.dumps({"error": str(e), "list": [],
                                                   "stats": {}}))
        if p == "/api/licenses.csv":
            try:
                import licenses as lic_mod
                buf = io.StringIO()
                wr = csv.writer(buf)
                wr.writerow(["激活码", "客户", "机器码", "米米号", "功能",
                             "到期日", "剩余天数", "状态", "备注"])
                for x in lic_mod.list_ledger():
                    wr.writerow([x.get("code"), x.get("customer"), x.get("machine"),
                                 x.get("uid"), x.get("features"), x.get("expire_str"),
                                 x.get("days_left"), x.get("status"), x.get("note")])
                data = ("\ufeff" + buf.getvalue()).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/csv; charset=utf-8")
                self.send_header("Content-Disposition",
                                 "attachment; filename=licenses.csv")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                return self.wfile.write(data)
            except Exception as e:               # noqa: BLE001
                return self._send(200, json.dumps({"error": str(e)}))
        if p == "/api/control":
            try:
                import control as ctl
                action = "status"
                if self.command == "POST":
                    n = int(self.headers.get("Content-Length") or 0)
                    req = json.loads(self.rfile.read(n).decode("utf-8") or "{}")
                    action = req.get("action") or "status"
                    if action != "status":
                        ctl.send(action, req.get("note") or "")
                return self._send(200, json.dumps(
                    {"ok": True, "action": action, "last": ctl.read()},
                    ensure_ascii=False))
            except Exception as e:               # noqa: BLE001
                return self._send(200, json.dumps({"ok": False, "error": str(e)}))
        if p == "/api/dangers":
            try:
                import opp_profile
                prof = opp_profile._load_raw()
                rows = []
                for uid, rec in prof.items():
                    w = int(rec.get("wins") or 0)
                    l = int(rec.get("losses") or 0)
                    n = w + l
                    rows.append({"uid": uid, "wins": w, "losses": l,
                                 "rate": round(100.0 * w / n, 1) if n else None,
                                 "danger": (n >= 2 and w / n <= 0.4),
                                 "lineup": rec.get("lineup") or []})
                rows.sort(key=lambda x: (x["rate"] if x["rate"] is not None else 999))
                return self._send(200, json.dumps(rows, ensure_ascii=False))
            except Exception as e:               # noqa: BLE001
                return self._send(200, json.dumps({"error": str(e)}))
        if p == "/api/live":
            return self._send(200, json.dumps(load_live(), ensure_ascii=False))
        if p == "/api/accounts":
            return self._send(200, json.dumps(account_stats(), ensure_ascii=False))
        if p == "/api/export.csv":
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(["时间", "模式", "账号", "对手", "方案", "结果", "回合", "内配"])
            for m in telemetry.load_matches(limit=5000):
                w.writerow([m.get("ts"), m.get("mode"), m.get("my_uid"),
                            m.get("opp_uid"), m.get("scheme", ""),
                            m.get("result", ""), m.get("rounds", 0),
                            "是" if m.get("inner") else ""])
            data = ("\ufeff" + buf.getvalue()).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/csv; charset=utf-8")
            self.send_header("Content-Disposition", "attachment; filename=matches.csv")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            return self.wfile.write(data)
        return self._send(404, json.dumps({"error": "not found"}))

    def log_message(self, *_a):
        pass


def main(argv=None):
    argv = argv or sys.argv[1:]
    port = 8765
    for i, a in enumerate(argv):
        if a == "--port" and i + 1 < len(argv):
            port = int(argv[i + 1])
    srv = HTTPServer(("127.0.0.1", port), Handler)
    print("管理后台 v3: http://127.0.0.1:%d" % port, flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
