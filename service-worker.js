const VERSION = 'v4';
const SHELL_CACHE = `style-studio-shell-${VERSION}`;
const RUNTIME_CACHE = 'style-studio-runtime-v1';
const SHELL = [
  './', 'index.html', 'styles.css', 'theme.js', 'app.js', 'community.js',
  'model-loader.js', 'tiled-render.js', 'python-worker.js', 'image_pipeline.py',
  'pwa.js', 'manifest.webmanifest', 'icons/icon.svg',
  'icons/icon-192.png', 'icons/icon-512.png',
];
const shellPaths = new Set(SHELL.map(path => new URL(path, self.registration.scope).pathname));

self.addEventListener('install', event => {
  event.waitUntil(caches.open(SHELL_CACHE).then(cache => cache.addAll(
    SHELL.map(path => new Request(new URL(path, self.registration.scope), { cache: 'no-store' }))
  )));
  self.skipWaiting();
});

self.addEventListener('activate', event => {
  event.waitUntil((async () => {
    const names = await caches.keys();
    await Promise.all(names.filter(name => name.startsWith('style-studio-') &&
      ![SHELL_CACHE, RUNTIME_CACHE].includes(name)).map(name => caches.delete(name)));
    await self.clients.claim();
  })());
});

function isRuntimeAsset(url) {
  if (url.origin === self.location.origin) {
    return url.pathname.startsWith(new URL('models/', self.registration.scope).pathname);
  }
  if (url.origin !== 'https://cdn.jsdelivr.net') return false;
  return url.pathname.startsWith('/pyodide/v0.27.7/full/') ||
    url.pathname.startsWith('/npm/@tensorflow/tfjs@4.22.0/');
}

self.addEventListener('fetch', event => {
  const request = event.request;
  if (request.method !== 'GET') return;
  const url = new URL(request.url);
  if (url.origin === self.location.origin && url.pathname.startsWith(new URL('api/', self.registration.scope).pathname)) return;

  if (request.mode === 'navigate') {
    event.respondWith((async () => {
      try {
        const response = await fetch(request, { cache: 'no-store' });
        if (response.ok) {
          try {
            const cache = await caches.open(SHELL_CACHE);
            await cache.put(new URL('index.html', self.registration.scope), response.clone());
          } catch (error) { console.warn('Could not refresh offline page:', error); }
        }
        return response;
      } catch {
        const cached = await caches.match(new URL('index.html', self.registration.scope));
        if (cached) return cached;
        throw new Error('Offline page unavailable');
      }
    })());
    return;
  }

  if (url.origin === self.location.origin && shellPaths.has(url.pathname)) {
    event.respondWith((async () => {
      try {
        const response = await fetch(request, { cache: 'no-store' });
        if (response.ok) {
          try {
            const cache = await caches.open(SHELL_CACHE);
            await cache.put(request, response.clone());
          } catch (error) { console.warn('Could not refresh offline asset:', error); }
        }
        return response;
      } catch {
        const cached = await caches.match(request);
        if (cached) return cached;
        throw new Error('Offline asset unavailable');
      }
    })());
    return;
  }

  if (isRuntimeAsset(url)) {
    event.respondWith((async () => {
      const cache = await caches.open(RUNTIME_CACHE);
      const cached = await cache.match(request);
      if (cached) return cached;
      const response = await fetch(request);
      if (response.ok || response.type === 'opaque') {
        try { await cache.put(request, response.clone()); } catch (error) {
          console.warn('Could not cache runtime asset:', error);
        }
      }
      return response;
    })());
  }
});
