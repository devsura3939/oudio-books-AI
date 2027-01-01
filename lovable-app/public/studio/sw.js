/* EngBot service worker — instant re-open + offline shell.
 *
 * Works at ANY base path (FastAPI at "/", GitHub Pages at "/repo/", …): every URL is derived
 * from the worker's own scope.
 *
 * Strategy
 *  - HTML navigations ............. network-first (4 s budget) -> cached shell when offline
 *  - static/*?v=<10-hex hash> ..... cache-first   (URL changes whenever content changes)
 *  - static/* (anything else) ..... stale-while-revalidate (hand-bumped ?v= tokens can be stale)
 *  - CDN libs & fonts ............. stale-while-revalidate
 *  - /api/*, audio, Range, non-GET,
 *    other origins (Supabase, AI) .. never touched — straight to the network
 *
 * Bump CACHE_VERSION to drop every old cache on the next visit.
 */
if (typeof importScripts==='function') importScripts('static/audio-transfer.js?v=70');
const CACHE_VERSION = 'engbot-v1.59.0-r70';
const SHELL_CACHE = `${CACHE_VERSION}-shell`;
const ASSET_CACHE = `${CACHE_VERSION}-assets`;
const CDN_CACHE = `${CACHE_VERSION}-cdn`;

const MAX_ASSET_CACHE_ENTRIES = 60;
const MAX_CDN_CACHE_ENTRIES = 45;
const CACHE_LIMITS = {
  [ASSET_CACHE]: MAX_ASSET_CACHE_ENTRIES,
  [CDN_CACHE]: MAX_CDN_CACHE_ENTRIES,
};

const SCOPE_URL = self.registration.scope;               // e.g. https://host/  or  https://host/repo/
const BASE_PATH = new URL(SCOPE_URL).pathname;           // e.g. /              or  /repo/
const rel = (p) => new URL(p, SCOPE_URL).href;

const PLAYER_URLS = ['static/offline.html', 'static/offline-audio.css', 'static/offline-audio.js', 'static/audio-transfer.js'].map(rel);
const SHELL_URLS = [
  ...PLAYER_URLS,
  SCOPE_URL,
  rel('manifest.webmanifest'),
  rel('static/icons/icon-192.png'),
  rel('static/icons/icon-512.png'),
  rel('static/icons/apple-touch-icon.png'),
];

const CDN_HOSTS = new Set([
  'cdnjs.cloudflare.com',
  'cdn.jsdelivr.net',
  'unpkg.com',
  'cdn.tailwindcss.com',
  'fonts.googleapis.com',
  'fonts.gstatic.com',
]);

const NAV_TIMEOUT_MS = 4000;
const CONTENT_HASH = /^[0-9a-f]{10}$/;

self.addEventListener('install', (event) => {
  event.waitUntil(
    (async () => {
      const cache = await caches.open(SHELL_CACHE);
      // Tolerant precache: one missing file must not break installation.
      await Promise.all(
        SHELL_URLS.map((u) => cache.add(new Request(u, { cache: 'reload' })).catch(() => undefined))
      );
      await self.skipWaiting();
    })()
  );
});

self.addEventListener('activate', (event) => {
  event.waitUntil(
    (async () => {
      const keep = new Set([SHELL_CACHE, ASSET_CACHE, CDN_CACHE]);
      const keys = await caches.keys();
      await Promise.all(keys.filter((k) => !keep.has(k)).map((k) => caches.delete(k)));
      await Promise.all(
        Object.entries(CACHE_LIMITS).map(async ([name, limit]) => {
          try {
            const c = await caches.open(name);
            await pruneCacheEntries(c, limit);
          } catch (_) { /* ignore */ }
        })
      );
      if (self.registration.navigationPreload) {
        try { await self.registration.navigationPreload.enable(); } catch (_) { /* ignore */ }
      }
      await self.clients.claim();
    })()
  );
});

self.addEventListener('message', (event) => {
  if (event.data === 'SKIP_WAITING') self.skipWaiting();
});

function isCacheable(response) {
  return response && (response.ok || response.type === 'opaque');
}

function isBackendPath(pathname) {
  const relPath = pathname.startsWith(BASE_PATH) ? pathname.slice(BASE_PATH.length) : pathname.replace(/^\/+/, '');
  return /^(?:api|rest|auth|storage|realtime|functions)(?:\/|$)/i.test(relPath);
}

function isAuthCallbackUrl(url) {
  return ['code', 'token_hash', 'access_token', 'refresh_token', 'type'].some((k) => url.searchParams.has(k));
}

async function networkFirstNavigation(event) {
  const cache = await caches.open(SHELL_CACHE);
  try {
    const preload = event.preloadResponse ? await event.preloadResponse : null;
    const network = preload ? Promise.resolve(preload) : fetch(event.request);
    const response = await Promise.race([
      network,
      new Promise((_, reject) => setTimeout(() => reject(new Error('nav-timeout')), NAV_TIMEOUT_MS)),
    ]);
    const reqUrl = new URL(event.request.url);
    const contentType = (response && response.headers && response.headers.get('content-type')) || '';
    if (response && response.ok && contentType.includes('text/html') && !isAuthCallbackUrl(reqUrl)) {
      cache.put(SCOPE_URL, response.clone());
    }
    return response;
  } catch (_) {
    const cached = (await cache.match(SCOPE_URL)) || (await caches.match(SCOPE_URL));
    if (cached) {
      // The OS may still report Wi-Fi as online after the internet connection drops.
      // Let the shell check the local account before opening the offline player.
      const url = new URL(event.request.url);
      if (url.pathname === BASE_PATH && (!url.search || url.search === '?source=pwa') &&
          await cache.match(PLAYER_URLS[0])) {
        const html = await cached.text();
        const headers = new Headers(cached.headers);
        for (const name of ['content-length','content-encoding','etag']) headers.delete(name);
        return new Response(html.replace('/*cachedNavigation*/false','true'), {headers});
      }
      return cached;
    }
    return new Response(
      '<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">' +
        '<title>EngBot offline</title><body style="font-family:system-ui;background:#070911;color:#e6e9f2;' +
        'display:grid;place-items:center;min-height:100vh;margin:0;text-align:center">' +
        '<div><h1>You are offline</h1><p>Reconnect and reload to open EngBot.</p></div></body>',
      { status: 503, headers: { 'Content-Type': 'text/html; charset=utf-8' } }
    );
  }
}

async function evictOldVersions(cache, request) {
  // Hashed asset URLs: drop older copies of the same file so phones don't hoard them.
  const target = new URL(request.url);
  const keys = await cache.keys();
  await Promise.all(
    keys
      .filter((k) => {
        const u = new URL(k.url);
        return u.origin === target.origin && u.pathname === target.pathname && u.href !== target.href;
      })
      .map((k) => cache.delete(k))
  );
}

async function pruneCacheEntries(cache, maxEntries) {
  if (!maxEntries || maxEntries <= 0) return;
  const keys = await cache.keys();
  if (keys.length <= maxEntries) return;
  const excess = keys.slice(0, keys.length - maxEntries);
  await Promise.all(excess.map((k) => cache.delete(k)));
}

async function cacheFirst(request, cacheName) {
  const cache = await caches.open(cacheName);
  const hit = await cache.match(request);
  if (hit) return hit;
  const response = await fetch(request);
  if (isCacheable(response)) {
    await cache.put(request, response.clone());
    evictOldVersions(cache, request).catch(() => undefined);
    const limit = CACHE_LIMITS[cacheName];
    if (limit) pruneCacheEntries(cache, limit).catch(() => undefined);
  }
  return response;
}

async function staleWhileRevalidate(request, cacheName) {
  const cache = await caches.open(cacheName);
  const hit = await cache.match(request);
  const refresh = fetch(request)
    .then(async (response) => {
      if (isCacheable(response)) {
        await cache.put(request, response.clone());
        if (cacheName === ASSET_CACHE) {
          evictOldVersions(cache, request).catch(() => undefined);
        }
        const limit = CACHE_LIMITS[cacheName];
        if (limit) pruneCacheEntries(cache, limit).catch(() => undefined);
      }
      return response;
    })
    .catch(() => undefined);
  return hit || (await refresh) || Response.error();
}

self.addEventListener('fetch', (event) => {
  const { request } = event;
  if (request.method !== 'GET') return;
  if (request.headers.has('range')) return; // audio / media streaming stays on the network

  const url = new URL(request.url);
  const sameOrigin = url.origin === self.location.origin;
  const inScope = sameOrigin && url.pathname.startsWith(BASE_PATH);
  const isApi = sameOrigin && isBackendPath(url.pathname);

  // Never intercept Supabase REST/Auth/Storage/Realtime or backend API calls on any origin.
  if (isApi || /^\/(?:rest|auth|storage|realtime|functions)\/v\d+\//i.test(url.pathname)) return;

  // Notification links select a recording via a fragment in the cached player.
  url.hash = '';
  if (PLAYER_URLS.includes(url.href)) {
    event.respondWith(caches.open(SHELL_CACHE).then(async cache => {
      const hit = await cache.match(request);
      if (hit) return hit;
      const response = await fetch(request);
      if (response.ok) await cache.put(request, response.clone());
      return response;
    }));
    return;
  }
  if (request.mode === 'navigate') {
    if (inScope && !isApi) event.respondWith(networkFirstNavigation(event));
    return;
  }

  if (sameOrigin) {
    if (!inScope || isApi) return;
    if (url.pathname === BASE_PATH + 'sw.js') return;
    if (url.pathname.startsWith(BASE_PATH + 'static/')) {
      const hashed = CONTENT_HASH.test(url.searchParams.get('v') || '');
      event.respondWith(hashed ? cacheFirst(request, ASSET_CACHE) : staleWhileRevalidate(request, ASSET_CACHE));
    } else if (url.pathname === BASE_PATH + 'manifest.webmanifest') {
      event.respondWith(staleWhileRevalidate(request, SHELL_CACHE));
    }
    return;
  }

  if (CDN_HOSTS.has(url.hostname)) {
    event.respondWith(staleWhileRevalidate(request, CDN_CACHE));
  }
  // Everything else (Supabase, TTS/AI providers, …) goes straight to the network.
});
