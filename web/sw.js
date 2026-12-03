/* Service Worker：只缓存「应用外壳」，API 一律走网络（数据实时）
   版本变化时改 CACHE 名即可（会清理旧缓存）
   v3（v7.22）：功能分组/日期控件/API_BASE + **相对路径**（GitHub Pages 子路径也能装）
   v7（v7.40）：连不上时排查文案改为 run_server.bat（旧兼容壳 run_app_server/run_cloudflared 已删除）
   v8（v7.43）：主界面改为「深蓝+白金」浅色主题，与图文报告统一
   v9（v7.45）：顶栏迷你条（日期/口令）+ 隐藏电脑端功能 + 上次报告
   v10（v7.46）：设置卡可折叠 + 「上次结果」置顶（/api/recent）+ 报告切日加载遮罩
   v11（v7.47）：区间统计入口归位并美化 + 预生成近5日 + 端口占用可一键结束
   v12（v7.51）：新增「持仓（手动）」编辑卡 + 「数据预取」改名
   v13（v7.52）：切日链接自动带 token + 持仓可隐藏纸面项 + H 段消息面分级
   注意：SHELL 用相对路径，Pages 部署在 /<repo>/ 下时 scope 自动落在该子路径 */
const CACHE = 'reviewapp-v13';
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
