/* 复盘 APP 前端逻辑（零构建、无第三方库） */
const $ = s => document.querySelector(s);
const pad = n => String(n).padStart(2, '0');
(function initDate(){
  const d = new Date(Date.now() - new Date().getTimezoneOffset() * 60000);
  $('#date').value = `${d.getFullYear()}-${pad(d.getMonth()+1)}-${pad(d.getDate())}`;
})();
$('#token').value = localStorage.getItem('token') || '';
$('#token').onchange = e => localStorage.setItem('token', e.target.value.trim());

let KINDS = {}, curTask = null, timer = null;
const ORDER = ['review','review_fast','hist','weekly','intraday','dryrun'];

function hdrs(){
  const h = {'Content-Type':'application/json'};
  const t = $('#token').value.trim();
  if (t) h['X-Token'] = t;
  return h;
}
const dateArg = () => ($('#date').value || '').replace(/-/g,'');

async function api(path, opt){
  const r = await fetch(path, Object.assign({headers: hdrs()}, opt || {}));
  let js = null;
  try { js = await r.json(); } catch(e){}
  if (!r.ok) throw new Error((js && (js.error || js.detail)) || ('HTTP ' + r.status));
  return js;
}

async function boot(){
  try{
    const h = await api('/api/health');
    $('#hint').textContent = '已连接 · Python ' + h.python + (h.token ? ' · 需口令' : '');
    KINDS = await api('/api/kinds');
    $('#btns').innerHTML = ORDER.filter(k => KINDS[k])
      .map(k => `<button data-k="${k}" class="${k==='review'?'primary':''}">${KINDS[k]}</button>`)
      .join('');
    document.querySelectorAll('#btns button').forEach(b => b.onclick = () => submit(b.dataset.k));
  }catch(e){
    $('#hint').textContent = '未连接：' + e.message;
  }
}

async function submit(kind){
  clearInterval(timer); curTask = null;
  $('#resultCard').style.display = 'none';
  toast('已提交：' + (KINDS[kind] || kind) + ' …');
  try{
    const r = await api('/api/tasks', {method:'POST',
      body: JSON.stringify({kind, date: dateArg()})});
    curTask = r.id;
    showStatus(r);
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
  }catch(e){ toast('轮询失败：' + e.message); }
}

async function loadText(){
  try{
    const r = await api('/api/tasks/' + curTask);
    render(r.result_text || '');
  }catch(e){ toast('取结果失败：' + e.message); }
}

function pill(s){
  const m = {queued:['排队','run'], running:['运行中','run'],
             done:['完成','done'], error:['失败','err']};
  const [t, c] = m[s] || [s, ''];
  return `<span class="pill ${c}">${t}</span>`;
}

function showStatus(r){
  $('#statusCard').style.display = 'block';
  $('#statusKv').innerHTML =
    `<b>任务</b><div>${r.label || r.kind} ${pill(r.status)}</div>` +
    `<b>日期</b><div>${r.date || '-'}</div>` +
    `<b>开始</b><div>${(r.started || '').replace('T',' ')}</div>` +
    `<b>结束</b><div>${(r.finished || '—').replace('T',' ')}</div>` +
    `<b>产物</b><div>${r.output ? (r.output + ' · ' + (r.output_size||0) + ' 字节') : '—'}</div>` +
    (r.error ? `<b>错误</b><div style="color:var(--bad)">${r.error}</div>` : '');
}

/* 报告 → 「## 段」；关键信息段做摘要卡片，全文折叠 */
function render(txt){
  $('#resultCard').style.display = 'block';
  const lines = txt.split('\n');
  const secs = [];
  let cur = {title:'', lines:[]};
  for (const ln of lines){
    if (/^##\s+/.test(ln)){ secs.push(cur); cur = {title: ln.replace(/^##\s+/,''), lines: []}; }
    else cur.lines.push(ln);
  }
  secs.push(cur);
  const withTitle = secs.filter(s => s.title);
  const key = withTitle.find(s => s.title.includes('关键信息')) || withTitle[0] || {lines:[]};
  const rows = key.lines.filter(x => x.trim()).slice(0, 14);
  $('#summary').innerHTML = rows.length
    ? rows.map(x => `<div class="sec"><div>${esc(x.trim().replace(/^\*\*(.+?)\*\*/,'$1'))}</div></div>`).join('')
    : '<div class="muted">（无摘要，见完整报告）</div>';
  const warn = txt.split('\n').filter(x => x.trim().startsWith('⚠️')).slice(0, 5);
  if (warn.length){
    $('#summary').innerHTML += `<div class="sec"><div style="color:var(--warn)">${esc(warn.join('\n'))}</div></div>`;
  }
  $('#full').textContent = txt;
}

function esc(s){ return s.replace(/[&<>]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;'}[c])); }
function toast(s){ $('#log').textContent = s; }

/* PWA：注册 Service Worker（只在 http/https 下生效） */
if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/sw.js').catch(() => {});
  });
}

boot();
