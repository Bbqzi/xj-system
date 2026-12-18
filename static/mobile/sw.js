const version = 'field-v3',
  assets = ['index.html', 'mobile.js', 'zip.js', 'app.webmanifest', '192.png', '512.png'];
self.oninstall = (e) =>
  e.waitUntil(
    caches
      .open(version)
      .then((c) => c.addAll(assets))
      .then(() => self.skipWaiting()),
  );
self.onactivate = (e) =>
  e.waitUntil(
    (async () => {
      for (const key of await caches.keys())
        if (key.startsWith('field-') && key !== version) await caches.delete(key);
      await clients.claim();
    })(),
  );
self.onfetch = (e) => {
  const url = new URL(e.request.url);
  if (
    e.request.method !== 'GET' ||
    !assets.some((a) => new URL(a, self.registration.scope).href === url.origin + url.pathname)
  )
    return;
  e.respondWith(
    (async () => {
      const c = await caches.open(version),
        key = url.origin + url.pathname;
      try {
        const r = await fetch(e.request, { cache: 'no-cache' });
        if (r.ok) {
          await c.put(key, r.clone());
          return r;
        }
      } catch {}
      return (await c.match(key)) || Response.error();
    })(),
  );
};
