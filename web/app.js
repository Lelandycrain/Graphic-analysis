/* 复盘 APP 前端（零构建 / 零第三方依赖）
 * 结构：① 连接自检（超时 + 重试 + 状态灯） ② 任务宫格 ③ 报告 Markdown 渲染（表格/列表/涨跌色/折叠）
 * 说明：所有渲染都先 esc() 再拼 HTML，避免报告里的 < > & 破坏结构。
 */
const $ = s => document.querySelector(s);
const pad = n => String(n).padStart(2, '0');
const esc = s => String(s == null ? '' : s)
  .replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));

/* 任务元信息：图标 / 说明 / 预估耗时（不要在别处再写一套） */
const META = {
  review:      {ico:'📊', nm:'完整复盘',  ds:'官方源 + 26 因素（M/I/C/X）', est:'约 3~7 分钟', hot:true},
  review_fast: {ico:'⚡', nm:'快速复盘',  ds:'用本地缓存，跳过补数',        est:'约 1~2 分钟'},
  hist:        {ico:'🗓', nm:'历史复盘',  ds:'指定日期重跑',               est:'约 2~5 分钟'},
  weekly:      {ico:'📅', nm:'本周复盘',  ds:'周涨幅榜 + 情绪演进',        est:'约 2~4 分钟'},
  intraday:    {ico:'⏱', nm:'盘中快照',  ds:'盘中情绪 / 结构',            est:'约 30 秒'},
  prefetch_days:{ico:'🗓', nm:'预生成近5日', ds:'把最近 5 个交易日报告都生成好', est:'约 5~10 分钟'},
  dryrun:      {ico:'🧪', nm:'连通测试',  ds:'不抓数据，只验证链路',       est:'约 5 秒'}
};
const ORDER = ['review','review_fast','hist','weekly','intraday','dryrun'];
/* 11 时段（与后端 src/data/timeframe.SEGMENTS 一致）：[key, 图标+名称] */
const SEGS = [
  ['pre','🌅 盘前'],
  ['auction_live','⏱ 竞价·撮合'],
  ['auction_final','⏱ 竞价·定盘'],
  ['am','☀️ 上午'],
  ['midday','🍱 午间'],
  ['pm','🌤 下午'],
  ['tail','🔔 尾盘'],
  ['close','🌙 收盘定稿'],
  ['after','📊 盘后'],
  ['overnight','🌜 隔夜'],
  ['weekly','📅 周复盘']
];
const WD = ['周日','周一','周二','周三','周四','周五','周六'];

let KINDS = {}, FEATURES = [], TRADING = [];
let curTask = null, timer = null, ONLINE = false, probing = false;
/* 后端地址：默认同源（局域网 / 本机）；GitHub Pages 上由用户填 Cloudflare Tunnel 的 https 地址 */
let API_BASE = (localStorage.getItem('api_base') || '').replace(/\/+$/, '');
const LS_DATE = 'lastDate';       // 记住所选复盘日期（返回主界面不跳回今天）

/* ---------------- 基础 ---------------- */
const ymd = d => `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}`;
const parseYmd = s => {
  const [y, m, dd] = String(s || '').split('-').map(Number);
  return new Date(y || 1970, (m || 1) - 1, dd || 1);
};

const dateState = { value: (localStorage.getItem(LS_DATE) || ymd(new Date())) };

function setDate(v){
  if (v) dateState.value = v;
  try { localStorage.setItem(LS_DATE, dateState.value); } catch (e) {}
  const d = parseYmd(dateState.value);
  $('#date').value = dateState.value;
  $('#dateText').textContent = dateState.value;
  $('#dateWd').textContent = WD[d.getDay()];
  const md = $('#miniDate'), mw = $('#miniWd');
  if (md) md.textContent = dateState.value;
  if (mw) mw.textContent = WD[d.getDay()];
  const ss = $('#setSummary');
  if (ss) ss.textContent = dateState.value + ' · ' +
    (($('#token') && $('#token').value.trim()) ? '口令已填' : '口令未填');
  document.querySelectorAll('#dateChips .chip').forEach(c =>
    c.classList.toggle('on', c.dataset.v === dateState.value));
}

/** 交易日步进：优先用后端交易日历；缺失时退化为「跳过周末」 */
function stepDate(dir){
  if (TRADING.length){
    const cur = dateState.value.replace(/-/g, '');
    const i = TRADING.indexOf(cur);
    if (i >= 0){
      const j = Math.min(Math.max(i - dir, 0), TRADING.length - 1);
      const s = TRADING[j];
      setDate(`${s.slice(0,4)}-${s.slice(4,6)}-${s.slice(6,8)}`);
      return;
    }
  }
  const d = parseYmd(dateState.value);
  do { d.setDate(d.getDate() + dir); } while (d.getDay() === 0 || d.getDay() === 6);
  setDate(ymd(d));
}

function buildChips(){
  const today = new Date();
  const chips = [{l: '今天', v: ymd(today)}];
  const y = new Date(today); y.setDate(y.getDate() - 1);
  chips.push({l: '昨天', v: ymd(y)});
  if (TRADING.length){
    const t = TRADING[0];
    chips.push({l: '最近交易日',
                v: `${t.slice(0,4)}-${t.slice(4,6)}-${t.slice(6,8)}`});
    for (const s of TRADING){
      const d = parseYmd(`${s.slice(0,4)}-${s.slice(4,6)}-${s.slice(6,8)}`);
      if (d.getDay() === 5){ chips.push({l: '上周五', v: ymd(d)}); break; }
    }
  }
  $('#dateChips').innerHTML = chips.map(c =>
    `<button class="chip" data-v="${c.v}">${c.l}</button>`).join('');
  document.querySelectorAll('#dateChips .chip').forEach(b =>
    b.onclick = () => setDate(b.dataset.v));
  setDate(dateState.value);
}

$('#date').onchange = e => setDate(e.target.value);
$('#datePrev').onclick = () => stepDate(-1);
$('#dateNext').onclick = () => stepDate(1);
$('#dateText').onclick = () => {
  const el = $('#date');
  try { el.showPicker(); } catch (e) { el.focus(); el.click(); }
};
$('#dateWd').onclick = $('#dateText').onclick;

$('#token').value = localStorage.getItem('token') || '';
function updateTokenBadge(){
  const el = $('#miniToken');
  if (!el) return;
  const has = ($('#token').value || '').trim().length > 0;
  el.textContent = has ? '口令已填' : '口令未填';
  el.className = 'mb-token ' + (has ? 'on' : 'off');
}
$('#token').onchange = e => {
  localStorage.setItem('token', e.target.value.trim());
  updateTokenBadge();
  setDate();                                       // 同步折叠卡片的摘要文案
};
updateTokenBadge();
const miniBar = $('#miniBar');
if (miniBar){
  miniBar.onclick = () => {
    const c = $('#settingsCard');
    if (!c) return;
    if ('open' in c) c.open = true;                 // 可折叠卡片：先展开
    if (c.scrollIntoView) c.scrollIntoView({behavior: 'smooth', block: 'start'});
  };
}

/* 回到顶部 */
const fab = $('#fab');
window.addEventListener('scroll', () => {
  fab.classList.toggle('show', window.scrollY > 320);
}, {passive: true});
fab.onclick = () => window.scrollTo({top: 0, behavior: 'smooth'});

function hdrs(){
  const h = {'Content-Type':'application/json'};
  const t = $('#token').value.trim();
  if (t) h['X-Token'] = t;
  return h;
}
const dateArg = () => ($('#date').value || '').replace(/-/g,'');

/** 带超时的 fetch：默认 8 秒；跨域（Pages → 隧道）时自动拼 API_BASE */
async function api(path, opt, ms){
  const url = (/^https?:/i.test(path) ? path : (API_BASE + path));
  const ctl = ('AbortController' in window) ? new AbortController() : null;
  const t = ctl ? setTimeout(() => ctl.abort(), ms || 8000) : null;
  try{
    const r = await fetch(url, Object.assign({headers: hdrs()}, opt || {},
                                  ctl ? {signal: ctl.signal} : {}));
    let js = null;
    try { js = await r.json(); } catch(e){}
    if (!r.ok) throw new Error((js && (js.error || js.detail)) || ('HTTP ' + r.status));
    return js;
  } finally { if (t) clearTimeout(t); }
}

/** 后端地址（空 = 同源）。Pages 上填 Cloudflare Tunnel 的 https 地址 */
function setApiBase(v){
  API_BASE = String(v || '').trim().replace(/\/+$/, '');
  localStorage.setItem('api_base', API_BASE);
  setConn('wait', '连接中', API_BASE || location.host);
}

/* ---------------- 连接状态 ---------------- */
const apiHost = () => (API_BASE || location.origin).replace(/^https?:\/\//, '').replace(/\/$/, '');

function setConn(state, text, sub){
  const b = $('#connBtn');
  b.className = 'conn ' + state;
  $('#connText').textContent = text;
  if (sub !== undefined) $('#srv').textContent = sub || '—';
  ONLINE = (state === 'on');
  $('#offline').style.display = ONLINE ? 'none' : 'block';
}

/** 健康检查：最多 3 次（0 / 800 / 2000ms 退避），成功返回 health */
async function ping(tries){
  const n = tries || 3;
  for (let i = 0; i < n; i++){
    try{
      const h = await api('/api/health', null, 5000);
      setConn('on', '已连接', apiHost() + ' · Python ' + h.python);
      return h;
    }catch(e){
      if (i < n - 1) await new Promise(r => setTimeout(r, [800, 2000][i] || 2000));
    }
  }
  setConn('off', '未连接', apiHost());
  return null;
}
$('#connBtn').onclick = async () => {
  if (probing) return;
  probing = true; setConn('wait', '连接中');
  const h = await ping(2);
  probing = false;
  if (h) { await boot(true); } else { toast('仍连不上：确认后端已启动 / 地址正确'); }
};
$('#retryBtn').onclick = () => $('#connBtn').click();
$('#editHintBtn').onclick = () => {
  const cur = API_BASE || '';
  const v = prompt(
    '后端地址（留空 = 与当前网页同源）\n'
    + '· 局域网/手机APP：留空或填 http://192.168.x.x:8000\n'
    + '· GitHub Pages 外网：填 Cloudflare Tunnel 给的 https://xxx.trycloudflare.com',
    cur);
  if (v === null) return;
  setApiBase(v);
  $('#connBtn').click();
};


/* ---------------- 任务宫格（按功能分组） ---------------- */
const ICONS = {
  review: '📊', review_fast: '⚡', hist: '🗓', weekly: '📅', weekly_rank: '🏆',
  intraday: '⏱', paper_step: '📒', news_red: '📰', name_meme: '🔤',
  pool_history: '🪣', fin_metrics: '📑', dryrun: '🧪',
  backtest: '🧮', walkforward: '🔁', factor_sign: '📐', pullback: '↩️',
  first_board: '🥇', joint_rank: '🔗', attribution: '🧾', cost: '💸',
  hist_dl: '⬇️', prefetch: '📥', hithink_sync: '🛠', hithink_dump: '🗃',
  sectors: '🧩', ths_concepts: '🏷', chain: '⛓', index: '📈',
  doc_main: '📘', doc_plan: '🗂', doc_rules: '⚖️', doc_scripts: '📜',
  doc_app: '📱', doc_online: '🌐'
};

function findItem(k){
  for (const g of FEATURES) for (const it of g.items) if (it.key === k) return it;
  return null;
}

function tileHtml(it){
  const app = !!it.app;
  const cls = 'tile' + (app ? '' : ' off') + ((it.key === 'review') ? ' hot' : '');
  const badge = app ? '' : '<span class="badge">电脑端</span>';
  const ico = ICONS[it.key] || (app ? '▶' : '💻');
  return `<button class="${cls}" data-k="${it.key}" data-app="${app ? 1 : 0}">
      ${badge}<span class="ico">${ico}</span>
      <span class="nm">${esc(it.name)}</span>
      <span class="ds">${esc(it.desc || '')}</span>
      <span class="est">${esc(app ? (it.est || '') : '看命令')}</span>
    </button>`;
}

function renderTiles(){
  const showDesk = localStorage.getItem('showDesktop') === '1';
  let groups = FEATURES.length ? FEATURES : [{
    name: '复盘', hint: '手机可一键跑',
    items: ORDER.map(k => ({key: k, name: (META[k] || {}).nm || k,
                            desc: (META[k] || {}).ds, est: (META[k] || {}).est, app: true}))
  }];
  // 手机/网页跑不了的功能（app=false）默认隐藏——避免点了只弹"去电脑执行"
  const hidden = groups.reduce((n, g) => n + (g.items || []).filter(i => i.app === false).length, 0);
  if (!showDesk) {
    groups = groups.map(g => ({...g, items: (g.items || []).filter(i => i.app !== false)}))
                   .filter(g => (g.items || []).length);
  }
  let html = '';
  // 「上次结果」置顶：本机内存里最近一次**完成**的任务（跨 kind/date，重启清空）
  html += `<div class="gtitle"><b>继续上次</b><span>本机内存缓存 · 服务重启后清空</span></div>
    <div class="grid" style="margin-bottom:2px">
      <button class="tile hot" id="recentTile" data-k="__recent" data-app="1">
        <span class="ico">📌</span><span class="nm">上次结果</span>
        <span class="ds" id="recentMeta">读取中…</span><span class="est">秒开</span>
      </button>
    </div>`;
  // 工具（独立页面，不受"隐藏电脑端功能"影响）
  html += `<div class="gtitle"><b>工具</b><span>独立页面 · 手机可用</span></div>
    <div class="grid" style="margin-bottom:2px">
      <button class="tile" id="rangeTile" data-k="__range" data-app="1">
        <span class="ico">📐</span><span class="nm">区间统计</span>
        <span class="ds">行业/概念/地域/个股 × 涨跌幅·成交额</span>
        <span class="est">上证日K + 拖动选区</span>
      </button>
    </div>`;
  groups.forEach(g => {
    html += `<div class="gtitle"><b>${esc(g.name)}</b><span>${esc(g.hint || '')}</span></div>`;
    html += '<div class="grid" style="margin-bottom:2px">' +
            (g.items || []).map(tileHtml).join('') + '</div>';
  });
  if (hidden) {
    html += `<div style="margin:8px 0 4px"><button class="ghost" id="deskToggle"
      style="font-size:12px;padding:8px 12px">${showDesk ? '隐藏电脑端功能' : '显示电脑端功能（' + hidden + '）'}</button></div>`;
  }
  $('#grid').innerHTML = html;
  const recentTile = $('#recentTile');
  if (recentTile) recentTile.onclick = loadRecent;
  refreshRecentMeta();
  if ($('#deskToggle')) {
    $('#deskToggle').onclick = () => {
      localStorage.setItem('showDesktop', showDesk ? '0' : '1');
      renderTiles();
    };
  }
  document.querySelectorAll('#grid .tile').forEach(b => {
    const k = b.dataset.k;
    if (k === '__recent') return;                       // 已单独绑定
    if (k === '__range') { b.onclick = () => { location.href = 'range.html'; }; return; }
    if (k === '__latest') b.onclick = loadLatest;
    else if (b.dataset.app === '1') b.onclick = () => submit(k);
    else b.onclick = () => showCli(k);
  });
}

/** 电脑端功能：把命令显示出来（不假装能一键跑） */
function showCli(k){
  const it = findItem(k);
  if (!it){ toast('未知功能：' + k); return; }
  const cmd = (it.cli || '').replace(/\{date\}/g, dateState.value.replace(/-/g, ''));
  toast(it.name + '：需在电脑端执行');
  setTimeout(() => alert(`${it.name}\n\n${it.desc || ''}\n\n入口：${it.entry || '-'}\n命令：\n${cmd}`), 60);
}

/* ---------------- 功能介绍 ---------------- */
function renderFeatures(){
  if (!FEATURES.length) return;
  const total = FEATURES.reduce((n, g) => n + (g.items || []).length, 0);
  let html = `<div class="muted" style="margin-bottom:6px">共 ${total} 项功能 · 分 ${FEATURES.length} 组</div>`;
  FEATURES.forEach(g => {
    html += `<div class="sec-title" style="margin-top:10px">${esc(g.name)}　<span style="font-weight:400">${esc(g.hint || '')}</span></div>`;
    (g.items || []).forEach(it => {
      const cmd = it.app ? '手机可一键运行' : (it.cli || '电脑端');
      html += `<div class="fi"><span class="dot2"></span><div>
        <div class="t">${esc(it.name)}${it.app ? '' : ' <span class="pill" style="font-size:10px">电脑端</span>'}</div>
        <div class="d">${esc(it.desc || '')}</div>
        <div class="c">${esc(cmd)}</div>
      </div></div>`;
    });
  });
  $('#featBody').innerHTML = html;
}

/* 补数芯片：HEAVY（全A/全板块，按所选日期）+ 每日快照（实时项 → 服务端自动用最近交易日）
   [key, 名称, liveOnly(1=仅当日实时), 代价提示] */
const ITEM_CHIPS = [
  ['daily_snapshot', '收盘快照', 0, '全A'],
  ['valuation_snapshot', '估值快照', 0, '全A'],
  ['financial_statement', '财报三表', 0, '逐股·最慢'],
  ['corporate_action', '除复权', 0, '逐股'],
  ['stock_sector_map', '个股板块', 0, '逐股'],
  ['sector_constituent', '板块成分', 0, '全板块'],
  ['stock_fund', '个股资金Top', 1, '5档×Top100'],
  ['sector_rank', '板块涨幅', 1, '814个板块'],
  ['auction_snapshot', '竞价快照', 1, '观察集≤200'],
  ['skyrocket', '飙升榜', 1, '日榜'],
  ['anomaly', '异动原因', 1, '当日'],
  ['unlock', '限售解禁', 0, '按所选日'],
  ['holder_change', '增减持', 0, '按所选日']
];

function renderItemChips(){
  const w = $('#itemChips');
  if (!w) return;
  w.innerHTML = ITEM_CHIPS.map(([k, t, live, cost]) =>
    `<button class="chip" data-item="${k}" data-live="${live}" title="${cost}" ` +
    `style="font-size:11.5px">${t}${live ? '·实时' : ''}</button>`).join('');
  w.querySelectorAll('[data-item]').forEach(b => {
    b.onclick = async () => {
      if (!ONLINE){ toast('未连接服务器，先点右上角「连接」'); return; }
      const k = b.dataset.item;
      const live = b.dataset.live === '1';
      const tip = live
        ? '补「' + b.textContent.replace('·实时', '') + '」（仅当日实时，将写入最近交易日）？'
        : '补「' + b.textContent + '」（' + (b.title || '') + '，可能几分钟）？\n日期：' + dateState.value;
      if (!confirm(tip)) return;
      const q = live ? ('/api/backfill?items=' + encodeURIComponent(k))
                     : ('/api/backfill?items=' + encodeURIComponent(k) + '&date=' + dateArg());
      try{
        const r = await api(q, null, 15000);
        const it = (r && r.items && r.items[k]) || {};
        if (it.error){ toast('未执行：' + it.error); return; }
        toast('已开始补「' + b.textContent.replace('·实时', '') + '」…');
        pollBackfill(b);
      }catch(e){ toast('失败：' + e.message); }
    };
  });
}

/* ---------------- 11 时段芯片（用户选定；与「一键(按时段)」同一实现） ---------------- */
function renderSegs(){
  const w = $('#segChips');
  if (!w) return;
  w.innerHTML = SEGS.map(([k, t]) =>
    `<button class="chip" data-seg="${k}">${t}</button>`).join('');
  w.querySelectorAll('[data-seg]').forEach(b => {
    b.onclick = () => openReport(b.dataset.seg);
  });
}

/* ---------------- 启动 ---------------- */
/** 功能清单：优先 /api/features（含交易日历）；离线（如 GitHub Pages）退静态 features.json */
async function loadFeatures(){
  try{
    const f = await api('/api/features', null, 6000);
    FEATURES = (f && f.groups) || [];
    TRADING = (f && f.trading_days) || [];
  }catch(e){
    try{
      const r = await fetch('features.json', {cache: 'no-store'});
      const f = await r.json();
      FEATURES = (f && f.groups) || [];
      TRADING = (f && f.trading_days) || [];
      if (FEATURES.length) toast('离线模式：功能清单取自本地快照');
    }catch(e2){ FEATURES = []; TRADING = []; }
  }
}

async function boot(skipPing){
  let h = null;
  try{
    h = await ping(skipPing ? 2 : 3);
  }catch(e){ h = null; }
  if (h){
    try { KINDS = await api('/api/kinds') || {}; } catch(e){ KINDS = {}; }
  }
  await loadFeatures();          // 连不上也要有完整功能清单（离线快照）
  renderFeatures();
  buildChips();
  renderTiles();
  renderSegs();
  renderItemChips();
  renderLastReport();            // 返回主界面后可直接秒开上次报告
  loadHoldings();                // 手动持仓（网页/手机可编辑）
}

/* ---------------- 任务 ---------------- */
async function submit(kind){
  if (!ONLINE){ toast('未连接服务器，先点右上角重试'); return; }
  clearInterval(timer); curTask = null;
  $('#resultCard').style.display = 'none';
  const nm = (META[kind] || {}).nm || KINDS[kind] || kind;
  toast('已提交：' + nm + ' …');
  try{
    const r = await api('/api/tasks', {method:'POST',
      body: JSON.stringify({kind, date: dateArg()})}, 12000);
    curTask = r.id;
    showStatus(r, nm);
    timer = setInterval(poll, 2500);
    poll();
  }catch(e){ toast('提交失败：' + e.message); }
}

async function poll(){
  if (!curTask) return;
  try{
    const r = await api('/api/tasks/' + curTask + '?text=0');
    showStatus(r);
    if (r.status === 'done'){ clearInterval(timer); await loadText(); }
    else if (r.status === 'error'){ clearInterval(timer); toast('失败：' + (r.error || '')); }
  }catch(e){
    /* 轮询失败不立刻报错：网络抖动很常见，连续 3 次才提示 */
    window._pollFail = (window._pollFail || 0) + 1;
    if (window._pollFail >= 3){ clearInterval(timer); toast('轮询中断：' + e.message); }
  }
}

async function loadText(){
  try{
    const r = await api('/api/tasks/' + curTask);
    render(r.result_text || '', r);
  }catch(e){ toast('取结果失败：' + e.message); }
}

/** 最近一次结果（秒开，不用等 5~7 分钟） */
async function loadLatest(){
  if (!ONLINE){ toast('未连接服务器'); return; }
  const kind = 'review', date = dateArg();
  try{
    const r = await api(`/api/latest?kind=${kind}&date=${date}`, null, 8000);
    if (!r || !r.result_text){ toast('该日期还没有结果，先跑一次复盘'); return; }
    $('#statusCard').style.display = 'block';
    $('#statusKv').innerHTML =
      `<b>来源</b><div>缓存 · ${esc(r.date || date)} ${pill('done')}</div>` +
      `<b>产物</b><div>${esc(r.output || '—')}</div>`;
    render(r.result_text, r);
    window.scrollTo({top: 0, behavior: 'smooth'});
  }catch(e){ toast('没有缓存结果：' + e.message); }
}

/** 「上次结果」：本机内存里最近一次完成的任务（跨 kind/date，服务重启清空） */
async function refreshRecentMeta(){
  const el = $('#recentMeta');
  if (!el) return;
  if (!ONLINE){ el.textContent = '未连接服务器'; return; }
  try{
    const r = await api('/api/recent?meta=1', null, 6000);
    if (!r || r.error){ el.textContent = '还没有跑过任务'; return; }
    const t = String(r.finished || '').replace('T', ' ');
    el.textContent = `${(META[r.kind] || {}).nm || r.kind} · ${r.date} · ${t.slice(11, 16)} 完成`;
  }catch(e){ el.textContent = '还没有跑过任务'; }
}

async function loadRecent(){
  if (!ONLINE){ toast('未连接服务器'); return; }
  try{
    const r = await api('/api/recent', null, 10000);
    if (!r || !r.result_text){ toast('还没有已完成的任务，先跑一次'); return; }
    $('#statusCard').style.display = 'block';
    $('#statusKv').innerHTML =
      `<b>来源</b><div>本机内存 · ${esc((META[r.kind] || {}).nm || r.kind)} ` +
      `${esc(r.date)} ${pill('done')}</div>` +
      `<b>完成</b><div>${esc(String(r.finished || '').replace('T', ' '))}</div>` +
      `<b>产物</b><div>${esc(r.output || '—')}</div>`;
    render(r.result_text, r);
    window.scrollTo({top: 0, behavior: 'smooth'});
  }catch(e){ toast('读取失败：' + e.message); }
}

function pill(s){
  const m = {queued:['排队','run'], running:['运行中','run'],
             done:['完成','done'], error:['失败','err']};
  const [t, c] = m[s] || [s, ''];
  const spin = (s === 'running' || s === 'queued') ? '<span class="spinner"></span>' : '';
  return `<span class="pill ${c}">${spin}${t}</span>`;
}

function showStatus(r, nm){
  $('#statusCard').style.display = 'block';
  $('#statusKv').innerHTML =
    `<b>任务</b><div>${esc(nm || r.label || r.kind)} ${pill(r.status)}</div>` +
    `<b>日期</b><div>${esc(r.date || '-')}</div>` +
    `<b>开始</b><div>${esc((r.started || '').replace('T',' ')) || '—'}</div>` +
    `<b>结束</b><div>${esc((r.finished || '—').replace('T',' '))}</div>` +
    `<b>产物</b><div>${r.output ? esc(r.output + ' · ' + (r.output_size || 0) + ' 字节') : '—'}</div>` +
    (r.error ? `<b>错误</b><div style="color:var(--bad)">${esc(r.error)}</div>` : '');
}

/* ---------------- 报告渲染（安全 Markdown 子集：表格 / 列表 / 加粗 / 涨跌色 / 折叠） ---------------- */
const KEY_SEC = ['关键', '结论', '情绪', 'X1', 'X7', '结构', 'I5', 'C6', '联合', '风控', '组合体检'];

/** 行内样式：入参必须是**已转义**文本 */
function inline(s){
  s = s.replace(/\*\*(.+?)\*\*/g, '<b>$1</b>');
  s = s.replace(/`([^`]+?)`/g, '<code>$1</code>');
  s = s.replace(/(^|[\s(（:：|])([+-]\d+(?:\.\d+)?%)/g, function(_, p, n){
    return p + '<span class="' + (n.charAt(0) === '-' ? 'down' : 'up') + '">' + n + '</span>';
  });
  return s;
}

/** 拆表格行：先保护转义的 \| 再按 | 切 */
function splitRow(ln){
  const s = ln.trim().replace(/^\|/, '').replace(/\|$/, '').replace(/\\\|/g, '\u0001');
  return s.split('|').map(x => x.replace(/\u0001/g, '|').trim());
}

function tableHtml(head, rows){
  const th = head.map(c => '<th>' + inline(esc(c)) + '</th>').join('');
  const tb = rows.map(r => '<tr>' + r.map(c => '<td>' + inline(esc(c)) + '</td>').join('') + '</tr>').join('');
  return '<table class="rep-t"><thead><tr>' + th + '</tr></thead><tbody>' + tb + '</tbody></table>';
}

/** 把一个「## 段」的行数组渲染成 HTML */
function mdBlocks(lines){
  const out = [];
  const isSep = s => /^\s*\|[\s:|\-]+\|\s*$/.test(s);
  let i = 0;
  while (i < lines.length){
    const ln = lines[i];
    if (!ln.trim()) { i++; continue; }

    if (/^\s*```/.test(ln)){                       // 代码块（报告里的伪代码）
      const buf = []; i++;
      while (i < lines.length && !/^\s*```/.test(lines[i])) { buf.push(lines[i]); i++; }
      i++;
      out.push('<pre>' + esc(buf.join('\n')) + '</pre>');
      continue;
    }
    if (/^\s*\|/.test(ln) && i + 1 < lines.length && isSep(lines[i + 1])){   // 表格
      const head = splitRow(ln); const rows = []; i += 2;
      while (i < lines.length && /^\s*\|/.test(lines[i])) { rows.push(splitRow(lines[i])); i++; }
      out.push(tableHtml(head, rows));
      continue;
    }
    if (/^\s*[-*]\s+/.test(ln)){                   // 无序列表
      const items = [];
      while (i < lines.length && /^\s*[-*]\s+/.test(lines[i])){
        items.push(lines[i].replace(/^\s*[-*]\s+/, '')); i++;
      }
      out.push('<ul class="rep-ul">' + items.map(x => '<li>' + inline(esc(x)) + '</li>').join('') + '</ul>');
      continue;
    }
    if (/^\s*\d+[.)]\s+/.test(ln)){                // 有序列表
      const items = [];
      while (i < lines.length && /^\s*\d+[.)]\s+/.test(lines[i])){
        items.push(lines[i].replace(/^\s*\d+[.)]\s+/, '')); i++;
      }
      out.push('<ol class="rep-ol">' + items.map(x => '<li>' + inline(esc(x)) + '</li>').join('') + '</ol>');
      continue;
    }
    if (/^\s*###\s+/.test(ln)){                    // 小标题
      out.push('<div class="sec-title">' + inline(esc(ln.replace(/^\s*###\s+/, ''))) + '</div>');
      i++; continue;
    }
    if (/^\s*[·•]\s*/.test(ln)){                   // 报告里的「·」子条目（同花顺复盘格式）
      const items = [];
      while (i < lines.length && /^\s*[·•]\s*/.test(lines[i])){
        items.push(lines[i].replace(/^\s*[·•]\s*/, '')); i++;
      }
      out.push('<ul class="rep-ul">' + items.map(x => '<li>' + inline(esc(x)) + '</li>').join('') + '</ul>');
      continue;
    }
    if (/^\s*(⚠️|❗|注意|风险|禁止|警告)/.test(ln)){ // 风险行
      out.push('<span class="warnline">' + inline(esc(ln.trim())) + '</span>'); i++; continue;
    }
    if (/^\s*(✅|✔|√)/.test(ln)){                  // 通过行
      out.push('<span class="okline">' + inline(esc(ln.trim())) + '</span>'); i++; continue;
    }
    const lead = (ln.match(/^\s*/) || [''])[0].replace(/\t/g, '  ').length;
    if (lead > 0){                                 // 缩进行：**一行一块**（报告的 kv 行靠缩进分层）
      out.push('<div class="rep-p ind" style="padding-left:' + Math.min(lead, 8) * 6 + 'px">' +
               inline(esc(ln.trim())) + '</div>');
      i++; continue;
    }
    const buf = [ln]; i++;                         // 顶格普通段落（合并连续行）
    while (i < lines.length && lines[i].trim() && !/^\s/.test(lines[i]) &&
           !/^(\||[-*]\s|\d+[.)]\s|#{2,3}\s|```|⚠️|❗|✅|·|•)/.test(lines[i])){
      buf.push(lines[i]); i++;
    }
    out.push('<div class="rep-p">' + inline(esc(buf.join(' '))) + '</div>');
  }
  return out.join('');
}

/** 按 `## 段` 切分（代码块内的 ## 不算） */
function renderSections(txt){
  const lines = String(txt || '').split(/\r?\n/);
  const secs = []; let cur = {title: '', lines: []}; let fence = false;
  for (const ln of lines){
    if (/^\s*```/.test(ln)) fence = !fence;
    if (!fence && /^##\s+/.test(ln)){
      secs.push(cur); cur = {title: ln.replace(/^##\s+/, '').trim(), lines: []};
    } else cur.lines.push(ln);
  }
  secs.push(cur);
  return secs.filter(s => s.title || s.lines.join('').trim());
}

function render(txt, meta){
  $('#resultCard').style.display = 'block';
  const secs = renderSections(txt);
  const html = secs.map((s, i) => {
    const body = mdBlocks(s.lines);
    const open = (i === 0 || KEY_SEC.some(k => (s.title || '').indexOf(k) >= 0)) ? 'open' : '';
    const n = s.lines.filter(x => x.trim()).length;
    return '<details class="acc" ' + open + '><summary>' + esc(s.title || '概览') +
           '<span class="tag">' + n + ' 行</span></summary><div class="body">' + body + '</div></details>';
  }).join('');
  $('#summary').innerHTML = html || '<div class="muted">（报告为空）</div>';
  $('#full').textContent = txt;
  $('#resultTitle').textContent = '复盘结果' + ((meta && meta.date) ? ' · ' + meta.date : '');
}

/* ---------------- 提示条 ---------------- */
function toast(s){
  let el = document.getElementById('toast');
  if (!el){
    el = document.createElement('div');
    el.id = 'toast'; el.className = 'toast';
    document.body.appendChild(el);
  }
  el.textContent = s;
  el.classList.add('show');
  clearTimeout(window._tt);
  window._tt = setTimeout(() => el.classList.remove('show'), 2800);
  const log = $('#log');
  if (log) log.textContent = s;
}

/* ---------------- 手动持仓（写在网页/手机上） ---------------- */
let holdItems = [], holdPaper = [];

function renderHoldings(){
  const w = $('#holdRows');
  if (!w) return;
  if (!holdItems.length){
    w.innerHTML = '<div class="muted" style="font-size:12px">（还没有手动持仓）</div>';
    return;
  }
  w.innerHTML = holdItems.map((h, i) => {
    const hid = Number(h.shares) <= 0;
    const tag = hid ? '<span class="pill" style="font-size:10.5px">已隐藏</span>'
      : (h.override ? '<span class="pill" style="font-size:10.5px">手动</span>'
                    : '<span class="pill" style="font-size:10.5px">纸面</span>');
    const body = hid ? '<span class="muted">（纸面账本里有，报告不显示）</span>'
      : `<span class="muted">${esc(h.shares)} 股 @ ${esc(h.price)}</span>`;
    const act = hid ? `<button class="ghost" data-un="${i}" style="margin-left:auto;padding:4px 10px;font-size:12px">恢复</button>`
      : `<button class="ghost" data-del="${i}" style="margin-left:auto;padding:4px 10px;font-size:12px">删除</button>`;
    return `<div style="display:flex;align-items:center;gap:8px;padding:6px 0;border-bottom:1px solid var(--line)">
       <span style="font-weight:700;font-variant-numeric:tabular-nums">${esc(h.code)}</span>
       ${tag}${body}${act}</div>`;
  }).join('');
  w.querySelectorAll('[data-del]').forEach(b => {
    b.onclick = () => {
      const i = +b.dataset.del;
      if (holdItems[i].override) holdItems.splice(i, 1);      // 手动项：直接删
      else { holdItems[i].shares = 0; holdItems[i].price = 0; }  // 纸面项：标记隐藏
      renderHoldings(); holdHint('未保存');
    };
  });
  w.querySelectorAll('[data-un]').forEach(b => {
    b.onclick = () => { holdItems.splice(+b.dataset.un, 1); renderHoldings(); holdHint('未保存'); };
  });
}

function holdHint(extra){
  const el = $('#hHint');
  if (!el) return;
  const vis = holdItems.filter(x => Number(x.shares) > 0).length;
  const hid = holdItems.length - vis;
  el.textContent = `纸面 ${holdPaper.length} 只 ｜ 显示 ${vis} 只` +
    (hid ? ` ｜ 隐藏 ${hid} 只` : '') + (extra ? ' ｜ ' + extra : '');
  const s = $('#hSummary');
  if (s) s.textContent = vis ? ('显示 ' + vis + ' 只') : '点开编辑';
}

async function loadHoldings(){
  if (!ONLINE) return;
  try{
    const r = await api('/api/holdings', null, 8000);
    holdPaper = r.paper || [];
    // 合并视图（纸面 + 手动覆盖）；override=true 表示来自手动
    const vis = (r.merged || []).map(x => ({code: x.code, shares: x.shares,
                                             price: x.avg_cost,
                                             date: x.last_date || '',
                                             override: !!x.override}));
    // 隐藏项（shares<=0）不在 merged 里，单独从 manual 补回来，便于「恢复」
    const hid = (r.manual || []).filter(x => Number(x.shares) <= 0)
      .map(x => ({code: x.code, shares: 0, price: 0, date: x.date || '',
                  override: true, hidden: true}));
    holdItems = vis.concat(hid);
    renderHoldings();
    holdHint('来源 ' + (r.source || '-'));
  }catch(e){ /* 离线时静默 */ }
}

function addHolding(){
  const code = ($('#hCode').value || '').replace(/\D/g, '');
  const shares = parseInt($('#hShares').value || '0', 10);
  const price = parseFloat($('#hCost').value || '0');
  if (code.length !== 6){ toast('代码需要 6 位数字'); return; }
  if (!(shares > 0)){ toast('股数要大于 0'); return; }
  if (!(price > 0)){ toast('成本价要大于 0'); return; }
  const i = holdItems.findIndex(x => x.code === code);
  const item = {code, shares, price, date: dateState.value.replace(/-/g, ''), override: true};
  if (i >= 0) holdItems[i] = item; else holdItems.push(item);
  $('#hCode').value = ''; $('#hShares').value = ''; $('#hCost').value = '';
  renderHoldings(); holdHint('未保存');
}

async function saveHoldings(){
  if (!ONLINE){ toast('未连接服务器'); return; }
  try{
    const payload = holdItems.map(x => ({code: x.code, shares: Number(x.shares) || 0,
                                         price: Number(x.price) || 0, date: x.date || ''}));
    const r = await api('/api/holdings', {method: 'POST',
      body: JSON.stringify({items: payload})}, 12000);
    if (r && r.ok){
      toast('已保存（报告已失效，下次打开将重新生成）');
      const vis = (r.merged || []).map(x => ({code: x.code, shares: x.shares,
                                               price: x.avg_cost, date: x.last_date || '',
                                               override: !!x.override}));
      const hid = (r.manual || []).filter(x => Number(x.shares) <= 0)
        .map(x => ({code: x.code, shares: 0, price: 0, date: x.date || '',
                    override: true, hidden: true}));
      holdItems = vis.concat(hid);
      renderHoldings(); holdHint('已保存 · 来源 ' + (r.source || '-'));
    } else {
      toast('保存失败：' + ((r && r.error) || '未知错误'));
    }
  }catch(e){ toast('保存失败：' + e.message); }
}


const LS_LAST = 'lastReport';

function reportUrl(phase){
  const p = (phase || 'auto');
  // 「一键（按时段）」= 此刻的行情 → 必须用**今天**，不能用界面上保存的历史日期
  const dt = (p === 'auto') ? ymd(new Date()) : (dateArg() || ymd(new Date()));
  const q = new URLSearchParams({phase: p, date: dt});
  const t = ($('#token') && $('#token').value || '').trim();
  if (t) q.set('token', t);
  return (API_BASE || '') + '/report?' + q.toString();
}

/** 记住"上次打开的报告"，用于返回主界面后秒开（不重新生成） */
function saveLastReport(url){
  try { localStorage.setItem(LS_LAST, JSON.stringify({u: url, ts: Date.now()})); } catch (e) {}
}

function renderLastReport(){
  const w = $('#lastReportWrap');
  if (!w) return;
  let o = null;
  try { o = JSON.parse(localStorage.getItem(LS_LAST) || 'null'); } catch (e) {}
  if (!o || !o.u) { w.innerHTML = ''; return; }
  const d = new Date(o.ts);
  const hh = pad(d.getHours()) + ':' + pad(d.getMinutes());
  const ph = (new URLSearchParams((o.u.split('?')[1] || ''))).get('phase') || 'auto';
  w.innerHTML = '<button class="ghost" id="lastRep" style="width:100%;text-align:left">' +
    '📄 上次报告（' + esc(ph) + ' · ' + hh + '）<span class="muted" style="float:right">秒开</span></button>';
  $('#lastRep').onclick = () => {
    location.href = o.u + (o.u.indexOf('cached=1') < 0 ? '&cached=1' : '');
  };
}

function openReport(phase, cached){
  const p = (phase || 'auto');
  window.__lastSeg = p;            // 供「⬇ 导出 HTML」沿用同一时段
  if (p === 'auto'){
    setDate(ymd(new Date()));      // 一键按时段 = 今天，把界面日期同步到今日
  }
  const hint = $('#reportHint');
  const base = reportUrl(p);
  const url = cached ? base + '&cached=1' : base;
  if (!ONLINE){ toast('未连接后端，先点右上角「连接」'); }
  if (hint) hint.textContent = cached
    ? '正在打开上次报告…'
    : '正在生成…（首次 30~120 秒；10 分钟内重复打开会秒开。要最新数据可加 fresh=1）';
  if (!cached) saveLastReport(base);
  // WebView 里 window.open 常被拦 → 同标签页跳转（安卓返回键可回）
  location.href = url;
}

document.querySelectorAll('[data-report]').forEach(b => {
  b.addEventListener('click', () => openReport(b.dataset.report));
});
const pfb = $('#prefetchBtn');
if (pfb){
  pfb.onclick = () => submit('prefetch_days');    // 后台生成近 5 日，切日即可秒开
}
/* 补数进度：轮询 /api/backfill?status=1；按钮显示"补数中…Ns"，完成后 toast 汇总 */
async function pollBackfill(btn){
  const old = btn.textContent;
  btn.disabled = true;
  for (let i = 0; i < 150; i++){                 // 最多约 5 分钟
    let s = null;
    try { s = await api('/api/backfill?status=1', null, 8000); } catch (e) { }
    if (s){
      if (s.running){
        btn.textContent = '⏳ 补数中…' + (i * 2) + 's';
      } else {
        const l = s.last || {};
        let msg;
        if (s.error){
          msg = '补数失败：' + s.error;
        } else if (l.items && typeof l.items === 'object'){
          const l2 = l.items;
          const errs = Object.keys(l2).filter(k => l2[k] && l2[k].error);
          const parts = Object.keys(l2).filter(k => l2[k] && l2[k].rows !== undefined)
            .map(k => k + ' ' + l2[k].rows);
          msg = '补数完成' + (parts.length ? (' · ' + parts.join(' / ')) : '') +
                (errs.length ? (' ｜ 失败：' + errs.join(',') +
                                '（' + (l2[errs[0]].error || '') + '）') : '');
        } else if (l.done !== undefined){
          msg = '补数完成 · done ' + (l.done || 0) + ' / skipped ' + (l.skipped || 0) +
                ' / failed ' + (l.failed || 0) + (l.segment ? '（' + l.segment + '）' : '');
        } else {
          msg = '补数完成';
        }
        toast(msg);
        btn.textContent = old; btn.disabled = false;
        return;
      }
    }
    await new Promise(r => setTimeout(r, 2000));
  }
  btn.textContent = old; btn.disabled = false;
  toast('补数仍在进行，稍后再点「手动补数」可查看进度');
}

const hb = $('#historyBtn');
if (hb){
  hb.onclick = async () => {
    if (!ONLINE){ toast('未连接服务器，先点右上角「连接」'); return; }
    const v = prompt('补最近几个交易日的数据？（1~120，建议 5~30）', '5');
    if (v === null) return;
    const n = Math.max(1, Math.min(120, parseInt(v, 10) || 5));
    try{
      await api('/api/backfill?days=' + n, null, 12000);
      toast('已开始补历史 ' + n + ' 个交易日（后台，可能较久）…');
      pollBackfill(hb);
    }catch(e){ toast('补历史失败：' + e.message); }
  };
}
const bfb = $('#backfillBtn');
if (bfb){
  bfb.onclick = async () => {
    if (!ONLINE){ toast('未连接服务器，先点右上角「连接」'); return; }
    try{
      const r = await api('/api/backfill?days=1', null, 10000);
      toast(r && r.running
        ? ('补数进行中（' + (r.segment || 'auto') + '）…')
        : '已开始补数（按当前时段）…');
      pollBackfill(bfb);
    }catch(e){ toast('补数失败：' + e.message); }
  };
}

/* ⬇ 导出单文件 HTML：数据已内嵌（无外部依赖），离线/微信可直接打开 */
const exb = $('#exportBtn');
if (exb){
  exb.onclick = () => {
    if (!ONLINE){ toast('未连接服务器，先点右上角「连接」'); return; }
    const seg = window.__lastSeg || 'auto';
    const url = reportUrl(seg) + '&fresh=1&download=1';
    toast('正在生成并导出（首次约 30~60 秒）…');
    window.location.href = url;
  };
}


const hAddBtn = $('#hAdd');
if (hAddBtn) hAddBtn.onclick = addHolding;
const hSaveBtn = $('#hSave');
if (hSaveBtn) hSaveBtn.onclick = saveHoldings;
const hClearBtn = $('#hClear');
if (hClearBtn) hClearBtn.onclick = () => {
  holdItems = [];                       // 清空手动 = 只保留纸面
  renderHoldings();
  saveHoldings();                       // 直接落盘，避免"看起来清了但没保存"
};
const hImportBtn = $('#hImport');
if (hImportBtn) hImportBtn.onclick = () => {
  holdItems = holdPaper.map(x => ({code: x.code, shares: x.shares,
                                   price: x.avg_cost, date: x.last_date || '',
                                   override: true}));
  renderHoldings(); holdHint('未保存（来自纸面持仓）');
};

/* ---------------- PWA（自动更新：新 SW 接管后刷新一次） ---------------- */
if ('serviceWorker' in navigator){
  window.addEventListener('load', () => {
    const hadController = !!navigator.serviceWorker.controller;
    navigator.serviceWorker.register('sw.js').then(reg => {
      reg.update().catch(() => {});                 // 主动检查新版本（改完页面立即生效）
    }).catch(() => {});
    let reloaded = false;
    navigator.serviceWorker.addEventListener('controllerchange', () => {
      if (!hadController || reloaded) return;       // 首次安装不刷新
      reloaded = true;
      location.reload();
    });
  });
}

/* 启动 */
boot();
