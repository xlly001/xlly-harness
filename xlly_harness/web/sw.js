// [2026-10-01 fix] 缓存策略重整。
//
// 旧实现两个坑：
//   1) 版本号常年 xlly-v1 不变 + 页面也走 cache-first —— 改过的 html
//      永远命中旧缓存，用户看不到新页面、新入口（今天加「定时」页时就
//      踩到了）。
//   2) 任何请求失败都 catch 回 index.html —— css/js/xhr 断网时会拿到
//      一坨 HTML，报错很难懂。
//
// 现在：静态资源 cache-first（快），页面 network-first（新），
// 断网兜底只对导航请求生效。
const CACHE = 'xlly-v2';
const SHELL = [
  '/',
  '/index.html',
  '/events.html',
  '/workflows.html',
  '/traces.html',
  '/schedule.html',
  '/static/manage.html',
  '/static/style.css',
  '/static/app.js',
  '/static/common.js',
  '/static/markdown.js',
  '/static/notify.js',
  '/static/manifest.json',
];

const ASSET_RE = /\.(css|js|json|svg|png|jpg|jpeg|webp|gif|ico|woff2?|ttf)$/i;

self.addEventListener('install', (e) => {
  self.skipWaiting();
  e.waitUntil(
    caches.open(CACHE).then(c => c.addAll(SHELL).catch(() => {}))
  );
});

self.addEventListener('activate', (e) => {
  e.waitUntil(
    caches.keys().then(keys =>
      Promise.all(keys.filter(k => k !== CACHE).map(k => caches.delete(k)))
    ).then(() => self.clients.claim())
  );
});

self.addEventListener('fetch', (e) => {
  const url = new URL(e.request.url);
  // 只处理同源 GET
  if (e.request.method !== 'GET' || url.origin !== location.origin) return;
  // API 请求走网络，不进缓存
  if (url.pathname.startsWith('/v1/') || url.pathname.startsWith('/api/')) return;

  // 静态资源：cache-first
  if (ASSET_RE.test(url.pathname)) {
    e.respondWith(
      caches.match(e.request).then(cached => {
        if (cached) return cached;
        return fetch(e.request).then(resp => {
          if (resp && resp.status === 200 && resp.type === 'basic') {
            const copy = resp.clone();
            caches.open(CACHE).then(c => c.put(e.request, copy)).catch(() => {});
          }
          return resp;
        });
      })
    );
    return;
  }

  // 页面：network-first，断网才吃缓存；导航失败兜底首页
  e.respondWith(
    fetch(e.request).then(resp => {
      if (resp && resp.status === 200 && resp.type === 'basic') {
        const copy = resp.clone();
        caches.open(CACHE).then(c => c.put(e.request, copy)).catch(() => {});
      }
      return resp;
    }).catch(() =>
      caches.match(e.request).then(cached =>
        cached || (e.request.mode === 'navigate' ? caches.match('/index.html') : undefined)
      )
    )
  );
});

self.addEventListener('message', (e) => {
  const data = e.data || {};
  if (data.type === 'notify') {
    self.registration.showNotification(data.title || 'XLLY', {
      body: data.body || '',
      icon: 'data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAxOTIgMTkyIj48cmVjdCB3aWR0aD0iMTkyIiBoZWlnaHQ9IjE5MiIgcng9IjM4IiBmaWxsPSIjMGExMDBhIi8+PHRleHQgeD0iOTYiIHk9IjEyMiIgZm9udC1zaXplPSI5NiIgdGV4dC1hbmNob3I9Im1pZGRsZSI+8J+QiTwvdGV4dD48L3N2Zz4="',
      badge: 'data:image/svg+xml;base64,PHN2ZyB4bWxucz0iaHR0cDovL3d3dy53My5vcmcvMjAwMC9zdmciIHZpZXdCb3g9IjAgMCAxOTIgMTkyIj48cmVjdCB3aWR0aD0iMTkyIiBoZWlnaHQ9IjE5MiIgcng9IjM4IiBmaWxsPSIjMGExMDBhIi8+PHRleHQgeD0iOTYiIHk9IjEyMiIgZm9udC1zaXplPSI5NiIgdGV4dC1hbmNob3I9Im1pZGRsZSI+8J+QiTwvdGV4dD48L3N2Zz4="',
      tag: data.tag || 'xlly',
      renotify: true,
      vibrate: [80],
    });
  }
});

self.addEventListener('notificationclick', (e) => {
  e.notification.close();
  e.waitUntil(
    self.clients.matchAll({type: 'window'}).then(list => {
      for (const c of list) {
        if (c.url.includes(location.origin)) return c.focus();
      }
      return self.clients.openWindow('/');
    })
  );
});
