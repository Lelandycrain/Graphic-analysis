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
  dryrun:      {ico:'🧪', nm:'连通测试',  ds:'不抓数据，只验证链路',       est:'约 5 秒'}
};
const ORDER = ['review','review_fast','hist','weekly','intraday','dryrun'];

let KINDS = {}, curTask = null, timer = null, ONLINE = false, probing = false;

/* ---------------- 基础 ---------------- */
(function initDate(){
  const d = new Date(Date.now() - new Date().getTimezoneOffset() * 60000);
  $('#date').value = `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}`;
})();
$('#token').value = localStorage.getItem('token') || '';
$('#token').onchange = e => localStorage.setItem('token', e.target.value.trim());

function hdrs(){
  const h = {'Content-Type':'application/json'};
  const t = $('#token').value.trim();
  if (t) h['X-Token'] = t;
  return h;
}
const dateArg = () => ($('#date').value || '').replace(/-/g,'');

/** 带超时的 fetch：默认 8 秒，避免"卡住不动"被误认为已连接 */
async function api(path, opt, ms){
  const ctl = ('AbortController' in window) ? new AbortController() : null;
  const t = ctl ? setTimeout(() => ctl.abort(), ms || 8000) : null;
  try{
    const r = await fetch(path, Object.assign({headers: hdrs()}, opt || {},
                                  ctl ? {signal: ctl.signal} : {}));
    let js = null;
    try { js = await r.json(); } catch(e){}
    if (!r.ok) throw new Error((js && (js.error || js.detail)) || ('HTTP ' + r.status));
    return js;
  } finally { if (t) clearTimeout(t); }
}

/* ---------------- 连接状态 ---------------- */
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
      setConn('on', '已连接', location.host + ' · Python ' + h.python);
      return h;
    }catch(e){
      if (i < n - 1) await new Promise(r => setTimeout(r, [800, 2000][i] || 2000));
    }
  }
  setConn('off', '未连接', location.host);
  return null;
}
$('#connBtn').onclick = async () => {
  if (probing) return;
  probing = true; setConn('wait', '连接中');
  const h = await ping(2);
  probing = false;
  if (h) { await boot(true); } else { toast('仍连不上：确认电脑已运行 app_server.py'); }
};
$('#retryBtn').onclick = () => $('#connBtn').click();
$('#editHintBtn').onclick = () => alert(
  'APP 版：长按页面（或按菜单键）→ 输入 http://电脑IP:8000/\n' +
  '浏览器/PWA：直接在地址栏改\n\n' +
  '电脑 IP 查看：启动 app_server.py 时会打印「手机访问」地址');


/* ---------------- 任务宫格 ---------------- */
function renderTiles(){
  const ks = (Object.keys(KINDS).length ? ORDER.filter(k => KINDS[k]) : ORDER);
  $('#grid').innerHTML = ks.map(k => {
    const m = META[k] || {ico:'▶', nm:(KINDS[k] || k), ds:'', est:''};
    return `<button class="tile ${m.hot ? 'hot' : ''}" data-k="${k}">
      <span class="ico">${m.ico}</span>
      <span class="nm">${esc(m.nm)}</span>
      <span class="ds">${esc(m.ds)}</span>
      <span class="est">${esc(m.est)}</span>
    </button>`;
  }).join('') + `<button class="tile" id="latestTile">
      <span class="ico">🗂</span>
      <span class="nm">最近结果</span>
      <span class="ds">读缓存，秒开（不重跑）</span>
      <span class="est">即时</span>
    </button>`;
  document.querySelectorAll('#grid .tile').forEach(b => b.onclick = () => submit(b.dataset.k));
  const lt = $('#latestTile');
  if (lt) lt.onclick = loadLatest;
}

/* ---------------- 启动 ---------------- */
async function boot(skipPing){
  try{
    const h = await ping(skipPing ? 2 : 3);
    if (!h) { renderTiles(); return; }
    KINDS = await api('/api/kinds');
    renderTiles();
  }catch(e){
    setConn('off', '未连接', location.host);
    renderTiles();
  }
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

/* ---------------- PWA ---------------- */
if ('serviceWorker' in navigator){
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').catch(() => {});
  });
}

/* 启动 */
boot();
