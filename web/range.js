/* 区间统计：指数日K（拖拽框选/单击设端点）+ 快捷区间 + 四维度榜单（零依赖） */
const $ = s => document.querySelector(s);
const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g,
  c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const API_BASE = (localStorage.getItem('api_base') || '').replace(/\/+$/, '');
const api = async (p, ms) => {
  const ctl = ('AbortController' in window) ? new AbortController() : null;
  const t = ctl ? setTimeout(() => ctl.abort(), ms || 90000) : null;
  try {
    const r = await fetch(API_BASE + p, ctl ? {signal: ctl.signal} : {});
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || ('HTTP ' + r.status));
    return j;
  } finally { if (t) clearTimeout(t); }
};

const DIMS = [['industry','行业'],['concept','概念'],['region','地域'],['stock','个股']];
const BY_KEY = {amount:'amount_yi', days:'n_days'};
let K = [], L = 0, R = 0;
let dim = 'industry', by = 'pct', dir = 'desc';
let timer = null, seq = 0, lastItems = [], lastMeta = {};
const drag = {on:false, a:null, b:null, moved:false, waitEnd:false};

const dstr = i => K[i] ? K[i].date : '';

function drawChart(){
  const cv = $('#kline'); if (!cv) return;
  const dpr = window.devicePixelRatio || 1;
  const w = cv.clientWidth || 800, h = cv.clientHeight || 250;
  cv.width = w * dpr; cv.height = h * dpr;
  const g = cv.getContext('2d');
  g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, w, h);
  if (!K.length){
    g.fillStyle = '#8b93a7'; g.font = '13px sans-serif';
    g.fillText('指数日K不可用（后端未取到上证数据）', 12, h / 2); return;
  }
  const padL = 6, padR = 56, padT = 10, padB = 18;
  const lo = Math.min(...K.map(x => x.low ?? x.close));
  const hi = Math.max(...K.map(x => x.high ?? x.close));
  const span = Math.max(hi - lo, 1e-6), n = K.length;
  const X = i => padL + (w - padL - padR) * (n <= 1 ? 0 : i / (n - 1));
  const Y = v => padT + (h - padT - padB) * (1 - (v - lo) / span);
  const bw = Math.max(1, Math.min(5, (w - padL - padR) / Math.max(n, 1) * 0.7));

  // 已选区间底色
  g.fillStyle = 'rgba(56,120,200,.12)';
  g.fillRect(X(L), padT, Math.max(1, X(R) - X(L)), h - padT - padB);
  // 拖拽预览
  if (drag.on && drag.b != null){
    const a = Math.min(drag.a, drag.b), b = Math.max(drag.a, drag.b);
    g.fillStyle = 'rgba(184,134,11,.20)';
    g.fillRect(X(a), padT, Math.max(1, X(b) - X(a)), h - padT - padB);
  }
  // K线
  for (let i = 0; i < n; i++){
    const k = K[i], o = k.open ?? k.close, c = k.close;
    const hh = k.high ?? c, ll = k.low ?? c, up = c >= o;
    g.strokeStyle = g.fillStyle = up ? '#d92b2b' : '#128a5b';
    g.beginPath(); g.moveTo(X(i), Y(hh)); g.lineTo(X(i), Y(ll)); g.stroke();
    const y1 = Y(Math.max(o, c)), y2 = Y(Math.min(o, c));
    g.fillRect(X(i) - bw / 2, y1, bw, Math.max(1, y2 - y1));
  }
  // 刻度 + X轴日期
  g.fillStyle = '#8792a6'; g.font = '10px sans-serif'; g.textAlign = 'left';
  g.fillText(hi.toFixed(0), w - padR + 6, padT + 8);
  g.fillText(lo.toFixed(0), w - padR + 6, h - padB);
  g.textAlign = 'center';
  const step = Math.max(1, Math.ceil(n / 7));
  for (let i = 0; i < n; i += step) g.fillText(K[i].date.slice(5), X(i), h - 5);
}

/* ---------- 在K线上拖拽 / 单击 ---------- */
function idxFromX(clientX){
  const cv = $('#kline'), rc = cv.getBoundingClientRect();
  const padL = 6, padR = 56, w = rc.width, n = Math.max(K.length - 1, 1);
  let i = Math.round((clientX - rc.left - padL) / Math.max(w - padL - padR, 1) * n);
  return Math.min(Math.max(i, 0), K.length - 1);
}
function setRange(a, b, resort){
  if (!K.length) return;
  a = Math.max(0, Math.min(a, K.length - 1)); b = Math.max(0, Math.min(b, K.length - 1));
  L = Math.min(a, b); R = Math.max(a, b);
  $('#d1').value = dstr(L); $('#d2').value = dstr(R);
  drawChart();
  if (resort !== false) fetchRange();
}
function bindChart(){
  const cv = $('#kline');
  cv.addEventListener('pointerdown', e => {
    if (!K.length) return;
    cv.setPointerCapture?.(e.pointerId);
    drag.on = true; drag.moved = false;
    drag.a = idxFromX(e.clientX); drag.b = drag.a; drawChart();
  });
  cv.addEventListener('pointermove', e => {
    if (!drag.on) return;
    const i = idxFromX(e.clientX);
    if (i !== drag.b) drag.moved = true;
    drag.b = i; drawChart();
  });
  const finish = () => {
    if (!drag.on) return;
    drag.on = false;
    const a = Math.min(drag.a, drag.b ?? drag.a), b = Math.max(drag.a, drag.b ?? drag.a);
    drag.b = null;
    if (a === b){                       // 单击：第一次设起点，第二次设终点
      if (!drag.waitEnd){ setRange(a, R < a ? a : Math.max(a, R), false); drag.waitEnd = true;
        $('#kHint').textContent = '已设起始日 ' + dstr(a) + '，再次单击一根K线设结束日'; }
      else { setRange(a, b, true); drag.waitEnd = false; $('#kHint').textContent = ''; }
    } else { setRange(a, b, true); drag.waitEnd = false; $('#kHint').textContent = ''; }
  };
  cv.addEventListener('pointerup', finish);
  window.addEventListener('pointercancel', finish);
}

/* ---------- 快捷区间 ---------- */
function quickRange(code){
  if (!K.length) return;
  const n = K.length;
  if (code === 0){                    // 本月
    const ym = K[n - 1].date.slice(0, 7);
    const i0 = Math.max(0, K.findIndex(k => k.date.slice(0, 7) === ym)); setRange(i0, n - 1);
    return;
  }
  if (code === -1){                   // 上月
    const last = K[n - 1].date.slice(0, 7);
    const prev = K.map(k => k.date.slice(0, 7)).filter(m => m < last);
    const pm = prev[prev.length - 1]; if (!pm) return;
    const i0 = K.findIndex(k => k.date.slice(0, 7) === pm);
    let i1 = i0; while (i1 + 1 < n && K[i1 + 1].date.slice(0, 7) === pm) i1++;
    setRange(i0, i1); return;
  }
  setRange(Math.max(0, n - code), n - 1);
}

/* ---------- 榜单渲染 ---------- */
function renderTabs(){
  $('#tabs').innerHTML = DIMS.map(([k, n]) =>
    `<button class="tab ${k === dim ? 'on' : ''}" data-dim="${k}">${n}</button>`).join('');
  document.querySelectorAll('#tabs .tab').forEach(b => b.onclick = () => {
    dim = b.dataset.dim; renderTabs(); fetchRange();
  });
}
function fmtPct(v){
  if (v == null) return '<span class="muted">—</span>';
  const cls = v >= 0 ? 'pct-up' : 'pct-down';
  return `<span class="${cls}">${v >= 0 ? '+' : ''}${(v * 100).toFixed(2)}%</span>`;
}
function fmtYi(v){
  if (v == null) return '<span class="muted">—</span>';
  const a = Math.abs(v);
  if (a >= 1) return v.toFixed(2) + '亿';
  if (a >= 1e-4) return (v * 1e4).toFixed(0) + '万';
  return v.toFixed(2);
}
function fmtNum(v, d){
  if (v == null) return '<span class="muted">—</span>';
  return v.toFixed(d == null ? 1 : d);
}
function renderSummary(items){
  const ok = items.filter(x => x.pct != null);
  const up = ok.filter(x => x.pct > 0).length, dn = ok.filter(x => x.pct < 0).length;
  const avg = ok.length ? ok.reduce((s, x) => s + x.pct, 0) / ok.length : null;
  const lbl = ($('#sortBy').selectedOptions[0] || {}).text || by;
  $('#summary').innerHTML =
    `<span>对象 <b>${items.length}</b></span>` +
    `<span>区间 <b>${$('#dStart').textContent} ~ ${$('#dEnd').textContent}</b></span>` +
    `<span>上涨 <b class="pct-up">${up}</b> / 下跌 <b class="pct-down">${dn}</b></span>` +
    `<span>平均涨跌幅 <b>${avg == null ? '—' : (avg >= 0 ? '+' : '') + (avg * 100).toFixed(2) + '%'}</b></span>` +
    `<span>排序 <b>${esc(lbl)} ${dir === 'desc' ? '↓' : '↑'}</b></span>`;
}
function renderRows(items){
  $('#colName').textContent = dim === 'stock' ? '个股' :
    (DIMS.find(d => d[0] === dim) || [, ''])[1];
  if (!items.length){
    $('#tbody').innerHTML = '<tr><td colspan="8" class="muted">该区间没有数据</td></tr>';
    renderSummary([]); return;
  }
  const maxPct = Math.max(1e-9, ...items.map(x => Math.abs(x.pct || 0)));
  const maxAmt = Math.max(1e-9, ...items.map(x => Math.abs(x.amount_yi || 0)));
  $('#tbody').innerHTML = items.slice(0, 300).map((x, i) => {
    const nm = dim === 'stock'
      ? `${esc(x.name)}<span class="muted"> ${esc(x.code)}</span>` : esc(x.name);
    const w = Math.min(100, Math.abs(x.pct || 0) / maxPct * 100);
    const aw = Math.min(100, Math.abs(x.amount_yi || 0) / maxAmt * 100);
    const bc = (x.pct || 0) >= 0 ? 'var(--up)' : 'var(--down)';
    const amp = x.amp == null ? '<span class="muted">—</span>'
      : `<span class="${x.amp > 5 ? 'warn5' : ''}">${x.amp.toFixed(2)}%</span>`;
    const days = dim === 'stock' ? (x.n_days ?? '—') : (x.n_members ?? x.n ?? '—');
    return `<tr>
      <td class="muted">${i + 1}</td>
      <td class="name">${nm}</td>
      <td class="num"><div class="bar-cell"><span>${fmtPct(x.pct)}</span>
        <span class="mini"><i style="width:${w}%;background:${bc}"></i></span></div></td>
      <td class="num"><div class="bar-cell"><span>${fmtYi(x.amount_yi)}</span>
        <span class="mini"><i style="width:${aw}%;background:#9fb6d4"></i></span></div></td>
      <td class="num">${amp}</td>
      <td class="num">${fmtNum(x.strength)}</td>
      <td class="num">${x.flow == null ? '<span class="muted">—</span>'
        : `<span class="${x.flow >= 0 ? 'pct-up' : 'pct-down'}">${x.flow > 0 ? '+' : ''}${x.flow.toFixed(1)}亿</span>`}</td>
      <td class="num muted">${days}</td>
    </tr>`;
  }).join('');
  renderSummary(items);
}

/* ---------- 取数 + 前端排序 ---------- */
let cur = 0;
function sortClient(items){
  const k = BY_KEY[by] || by;
  const arr = items.slice();
  arr.sort((a, b) => {
    const va = a[k], vb = b[k];
    if (va == null && vb == null) return 0;
    if (va == null) return 1;
    if (vb == null) return -1;
    return dir === 'desc' ? vb - va : va - vb;
  });
  return arr;
}
async function fetchRange(){
  if (!K.length) return;
  const start = dstr(L), end = dstr(R);
  $('#dStart').textContent = start; $('#dEnd').textContent = end;
  $('#dDays').textContent = (R - L + 1);
  const i0 = K[L].close, i1 = K[R].close;
  $('#dIdx').innerHTML = fmtPct(i0 ? i1 / i0 - 1 : 0);
  const my = ++cur;
  try {
    const r = await api(`/api/range?start=${start}&end=${end}&dim=${dim}&by=${by}&top=200`);
    if (my !== cur) return;
    lastItems = r.items || []; lastMeta = r.meta || {};
    const m = lastMeta;
    $('#meta').textContent =
      `共 ${m.total ?? 0} ${dim === 'stock' ? '只' : '个'}｜显示 ${m.returned ?? 0}`
      + `｜涨跌幅覆盖 ${((m.coverage?.ratio ?? 0) * 100).toFixed(0)}%`
      + (m.amp_supported === false ? '｜振幅 N/A（板块无日K）' : '');
    renderRows(sortClient(lastItems));
  } catch (e) {
    if (my !== cur) return;
    $('#tbody').innerHTML = `<tr><td colspan="8" class="muted">请求失败：${esc(e.message)}</td></tr>`;
  }
}
function queueFetch(){ clearTimeout(timer); timer = setTimeout(fetchRange, 220); }

/* ---------- 导出（单文件、数据内嵌） ---------- */
function exportHtml(){
  if (!K.length) return;
  const url = `${API_BASE}/api/range_export?start=${dstr(L)}&end=${dstr(R)}`
            + `&dim=${dim}&by=${by}&dir=${dir}&top=200`;
  $('#btnExport').textContent = '⏳ 导出中…';
  window.location.href = url;
  setTimeout(() => { $('#btnExport').textContent = '⬇ 导出'; }, 4000);
}

/* ---------- 启动 ---------- */
async function boot(){
  try {
    const info = await api('/api/range_info', 20000);
    $('#panelHint').textContent = info.exists
      ? `${info.start} ~ ${info.end}｜${info.n_codes} 只`
      : '尚无面板：先运行 py run.py range_build';
  } catch (e) { $('#panelHint').textContent = '后端未连接'; }

  try {
    const idx = await api('/api/index_daily', 180000);
    K = (idx.items || []).filter(x => x.close != null);
  } catch (e) { K = []; }

  if (K.length){ R = K.length - 1; L = Math.max(0, R - 4); }
  renderTabs(); drawChart(); bindChart();

  document.querySelectorAll('.qb').forEach(b => b.onclick = () =>
    quickRange(parseInt(b.dataset.d, 10)));
  ['d1','d2'].forEach(id => $('#' + id).onchange = () => {
    const i = K.findIndex(k => k.date === $('#' + id).value);
    if (i >= 0) setRange(id === 'd1' ? i : L, id === 'd2' ? i : R);
  });
  $('#sortBy').onchange = e => { by = e.target.value; fetchRange(); };
  $('#sortDir').onchange = e => { dir = e.target.value; renderRows(sortClient(lastItems)); };
  document.querySelectorAll('th.sortable').forEach(th => th.onclick = () => {
    const s = th.dataset.s;
    if (by === s) dir = dir === 'desc' ? 'asc' : 'desc';
    else { by = s; dir = 'desc'; }
    $('#sortBy').value = s; $('#sortDir').value = dir;
    document.querySelectorAll('th .arw').forEach(a => a.textContent = '');
    th.querySelector('.arw').textContent = dir === 'desc' ? '▼' : '▲';
    renderRows(sortClient(lastItems));
  });
  $('#btnExport').onclick = exportHtml;
  window.addEventListener('resize', () => drawChart());
  await fetchRange();
}
boot();


