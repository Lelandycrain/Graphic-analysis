/* Service Worker：只缓存「应用外壳」，API 一律走网络（数据实时）
   版本变化时改 CACHE 名即可（会清理旧缓存）
   v3（v7.22）：功能分组/日期控件/API_BASE + **相对路径**（GitHub Pages 子路径也能装）
   注意：SHELL 用相对路径，Pages 部署在 /<repo>/ 下时 scope 自动落在该子路径 */
const CACHE = 'reviewapp-v6';
const SHELL = [
  './', './index.html', './app.js', './features.json',
  './manifest.json', './icon-192.png', './icon-512.png'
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
  if (url.pathname.indexOf('/api/') >= 0) return;        // API 直连（含跨域隧道）
  if (url.pathname.indexOf('/report') >= 0) return;      // 图文报告：必须实时生成，不缓存
  e.respondWith(
    caches.match(e.request).then(hit => hit || fetch(e.request).then(resp => {
      // 静态资源顺手缓存（同源）
      if (resp.ok && url.origin === location.origin) {
        const cp = resp.clone();
        caches.open(CACHE).then(c => c.put(e.request, cp));
      }
      return resp;
    }).catch(() => caches.match('./index.html')))
  );
});
