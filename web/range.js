/* 区间统计：上证日K 背景 + 双把手区间滑块 + 四维度榜单（零依赖 canvas） */
const $ = s => document.querySelector(s);
const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g,
  c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const API_BASE = (localStorage.getItem('api_base') || '').replace(/\/+$/, '');
const api = async (p, ms) => {
  const ctl = ('AbortController' in window) ? new AbortController() : null;
  const t = ctl ? setTimeout(() => ctl.abort(), ms || 60000) : null;
  try {
    const r = await fetch(API_BASE + p, ctl ? {signal: ctl.signal} : {});
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || ('HTTP ' + r.status));
    return j;
  } finally { if (t) clearTimeout(t); }
};

const DIMS = [['industry','行业'],['concept','概念'],['region','地域'],['stock','个股']];
let K = [];          // 上证日K {date,open,high,low,close}
let L = 0, R = 0;    // 选中区间（下标闭区间）
let dim = 'industry', by = 'pct';
let timer = null;

/* ---------------- 图表 ---------------- */
function drawChart(){
  const cv = $('#kline');
  const dpr = window.devicePixelRatio || 1;
  const w = cv.clientWidth, h = cv.clientHeight;
  cv.width = w * dpr; cv.height = h * dpr;
  const g = cv.getContext('2d');
  g.setTransform(dpr, 0, 0, dpr, 0, 0);
  g.clearRect(0, 0, w, h);
  if (!K.length){
    g.fillStyle = '#8b93a7'; g.font = '13px sans-serif';
    g.fillText('指数日K不可用（后端未取到上证数据）', 12, h / 2);
    return;
  }
  const padL = 6, padR = 52, padT = 8, padB = 16;
  const lo = Math.min(...K.map(x => x.low ?? x.close));
  const hi = Math.max(...K.map(x => x.high ?? x.close));
  const span = Math.max(hi - lo, 1e-6);
  const n = K.length;
  const X = i => padL + (w - padL - padR) * (n <= 1 ? 0 : i / (n - 1));
  const Y = v => padT + (h - padT - padB) * (1 - (v - lo) / span);
  const bw = Math.max(1, Math.min(5, (w - padL - padR) / Math.max(n, 1) * 0.7));

  g.fillStyle = 'rgba(74,124,255,.12)';                 // 选中区间底色
  g.fillRect(X(L), padT, Math.max(1, X(R) - X(L)), h - padT - padB);

  for (let i = 0; i < n; i++){
    const k = K[i], o = k.open ?? k.close, c = k.close;
    const hh = k.high ?? c, ll = k.low ?? c, up = c >= o;
    g.strokeStyle = g.fillStyle = up ? '#ff5b5b' : '#16c784';
    g.beginPath(); g.moveTo(X(i), Y(hh)); g.lineTo(X(i), Y(ll)); g.stroke();
    const y1 = Y(Math.max(o, c)), y2 = Y(Math.min(o, c));
    g.fillRect(X(i) - bw / 2, y1, bw, Math.max(1, y2 - y1));
  }
  g.fillStyle = '#6b7387'; g.font = '11px sans-serif';
  g.fillText(hi.toFixed(0), w - padR + 6, padT + 10);
  g.fillText(lo.toFixed(0), w - padR + 6, h - padB);
}

/* ---------------- 双把手滑块 ---------------- */
function layoutHandles(){
  const sl = $('#slider'), w = sl.clientWidth, n = Math.max(K.length - 1, 1);
  const xL = n ? (L / n) * (w - 18) : 0, xR = n ? (R / n) * (w - 18) : 0;
  $('#hL').style.left = xL + 'px';
  $('#hR').style.left = xR + 'px';
  $('#sel').style.left = (xL + 18) + 'px';
  $('#sel').style.width = Math.max(0, xR - xL) + 'px';
}

function idxFromX(clientX){
  const sl = $('#slider'), rc = sl.getBoundingClientRect();
  const w = sl.clientWidth - 18, n = Math.max(K.length - 1, 1);
  let i = Math.round(((clientX - rc.left - 9) / Math.max(w, 1)) * n);
  return Math.min(Math.max(i, 0), Math.max(K.length - 1, 0));
}

let dragging = null;
function bindDrag(){
  const sl = $('#slider');
  const down = el => e => { dragging = el; sl.setPointerCapture?.(e.pointerId); move(e); };
  const move = e => {
    if (!dragging) return;
    const i = idxFromX(e.clientX);
    if (dragging === 'L') L = Math.min(i, R); else R = Math.max(i, L);
    layoutHandles(); drawChart(); queueFetch();
  };
  const up = () => { dragging = null; };
  $('#hL').addEventListener('pointerdown', down('L'));
  $('#hR').addEventListener('pointerdown', down('R'));
  sl.addEventListener('pointermove', move);
  window.addEventListener('pointerup', up);
  window.addEventListener('pointercancel', up);
  sl.addEventListener('pointerdown', e => {
    if (e.target.classList.contains('h')) return;
    const i = idxFromX(e.clientX);
    if (Math.abs(i - L) <= Math.abs(i - R)) L = Math.min(i, R); else R = Math.max(i, L);
    layoutHandles(); drawChart(); queueFetch();
  });
}


/* ---------------- 榜单 ---------------- */
function renderTabs(){
  $('#tabs').innerHTML = DIMS.map(([k, n]) =>
    `<button class="tab ${k === dim ? 'on' : ''}" data-dim="${k}">${n}</button>`).join('');
  document.querySelectorAll('#tabs .tab').forEach(b => b.onclick = () => {
    dim = b.dataset.dim; renderTabs(); fetchRange();
  });
}

function fmtPct(v){
  if (v == null) return '<span class="muted">—</span>';
  const s = (v * 100).toFixed(2) + '%';
  return `<span class="${v >= 0 ? 'pct-up' : 'pct-down'}">${v >= 0 ? '+' : ''}${s}</span>`;
}

function renderRows(items){
  $('#colName').textContent = dim === 'stock'
    ? '个股' : (DIMS.find(d => d[0] === dim) || [, ''])[1];
  if (!items.length){
    $('#tbody').innerHTML = '<tr><td colspan="5" class="muted">该区间没有数据</td></tr>';
    return;
  }
  $('#tbody').innerHTML = items.map((x, i) => {
    const nm = dim === 'stock'
      ? `${esc(x.name)}<span class="muted"> ${esc(x.code)}</span>` : esc(x.name);
    const n = dim === 'stock' ? (x.n_days + ' 天') : (x.n_members ?? x.n);
    return `<tr><td>${i + 1}</td><td>${nm}</td>
      <td class="num">${fmtPct(x.pct)}</td>
      <td class="num">${x.amount_yi == null ? '—' : x.amount_yi.toLocaleString()}</td>
      <td class="num">${n ?? '—'}</td></tr>`;
  }).join('');
}

let seq = 0;
async function fetchRange(){
  if (!K.length) return;
  const start = K[L].date, end = K[R].date;
  $('#dStart').textContent = start;
  $('#dEnd').textContent = end;
  $('#dDays').textContent = R - L + 1;
  const i0 = K[L].close, i1 = K[R].close;
  $('#dIdx').innerHTML = fmtPct(i0 ? i1 / i0 - 1 : 0);
  const my = ++seq;
  $('#tbody').innerHTML = '<tr><td colspan="5" class="muted">计算中…</td></tr>';
  try {
    const r = await api(`/api/range?start=${start}&end=${end}&dim=${dim}&by=${by}&top=100`);
    if (my !== seq) return;               // 拖动过快：丢弃过期响应
    const m = r.meta || {};
    $('#meta').textContent =
      `共 ${m.total ?? 0} ${dim === 'stock' ? '只' : '个'}｜显示前 ${m.returned ?? 0}`
      + `｜涨跌幅样本覆盖 ${((m.coverage?.ratio ?? 0) * 100).toFixed(0)}%`;
    renderRows(r.items || []);
  } catch (e) {
    if (my !== seq) return;
    $('#tbody').innerHTML = `<tr><td colspan="5" class="muted">请求失败：${esc(e.message)}</td></tr>`;
  }
}

function queueFetch(){
  clearTimeout(timer);
  timer = setTimeout(fetchRange, 220);    // 拖动防抖
}

/* ---------------- 启动 ---------------- */
async function boot(){
  try {
    const info = await api('/api/range_info', 20000);
    $('#panelHint').textContent = info.exists
      ? `${info.start} ~ ${info.end}｜${info.n_codes} 只`
      : '尚无面板：先运行 py run.py range_build';
  } catch (e) { $('#panelHint').textContent = '后端未连接'; }

  try {
    const idx = await api('/api/index_daily', 120000);
    K = (idx.items || []).filter(x => x.close != null);
  } catch (e) { K = []; }

  if (K.length){ R = K.length - 1; L = Math.max(0, R - 40); }
  renderTabs();
  drawChart();
  layoutHandles();
  bindDrag();
  window.addEventListener('resize', () => { drawChart(); layoutHandles(); });
  await fetchRange();
}

document.querySelectorAll('.sub .tab').forEach(b => b.onclick = () => {
  by = b.dataset.by;
  document.querySelectorAll('.sub .tab').forEach(x => x.classList.toggle('on', x === b));
  fetchRange();
});

boot();
