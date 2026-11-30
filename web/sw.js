/* Service Worker：只缓存「应用外壳」，API 一律走网络（数据实时）
   版本变化时改 CACHE 名即可（会清理旧缓存）
   v2（v7.03）：UI 重写（状态栏/宫格/报告表格渲染）→ 必须 bump，否则手机仍用旧外壳 */
const CACHE = 'reviewapp-v2';
const SHELL = [
  '/', '/index.html', '/static/app.js',
  '/manifest.json', '/icon-192.png', '/icon-512.png'
];

self.addEventListener('install', e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener('activate', e => {
  e.waitUntil(
    caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', e => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET') return;               // 提交任务不缓存
  if (url.pathname.startsWith('/api/')) return;          // API 直连
  e.respondWith(
    caches.match(e.request).then(hit => hit || fetch(e.request).then(resp => {
      // 静态资源顺手缓存（同源）
      if (resp.ok && url.origin === location.origin) {
        const cp = resp.clone();
        caches.open(CACHE).then(c => c.put(e.request, cp));
      }
      return resp;
    }).catch(() => caches.match('/index.html')))
  );
});
