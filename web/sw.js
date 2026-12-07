/* Service Worker：只缓存「应用外壳」，API / 报告一律走网络（数据实时）
   v14（2026-12-06）：**HTML/JS/CSS 改为网络优先**（改了页面立即生效；断网才用缓存）
      + 版本号变更自动清旧缓存 + 新 SW 接管后页面自动刷新一次
   注意：SHELL 用相对路径，Pages 部署在 /<repo>/ 下时 scope 自动落在该子路径 */
const CACHE = 'reviewapp-v15';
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

/* 外壳文档（页面 / js / css / json）→ 网络优先：保证改完立刻看到 */
const isShellDoc = u => u.pathname === '/' || u.pathname.endsWith('/') ||
  /\.(?:html|js|css|json)$/i.test(u.pathname);

self.addEventListener('fetch', e => {
  const url = new URL(e.request.url);
  if (e.request.method !== 'GET') return;               // 提交任务不缓存
  if (url.pathname.indexOf('/api/') >= 0) return;        // API 直连（含跨域隧道）
  if (url.pathname.indexOf('/report') >= 0) return;      // 图文报告：实时生成，不缓存

  if (isShellDoc(url)) {
    e.respondWith((async () => {
      try {
        const resp = await fetch(e.request, { cache: 'no-store' });
        if (resp && resp.ok && url.origin === location.origin) {
          const c = await caches.open(CACHE);
          c.put(e.request, resp.clone());
        }
        return resp;
      } catch (err) {                                     // 断网才回退缓存
        const hit = (await caches.match(e.request)) || (await caches.match('./index.html'));
        if (hit) return hit;
        throw err;
      }
    })());
    return;
  }

  // 图标等其它资源：缓存优先 + 首次拉取后缓存
  e.respondWith(
    caches.match(e.request).then(hit => hit || fetch(e.request).then(resp => {
      if (resp.ok && url.origin === location.origin) {
        const cp = resp.clone();
        caches.open(CACHE).then(c => c.put(e.request, cp));
      }
      return resp;
    }).catch(() => caches.match('./index.html')))
  );
});

