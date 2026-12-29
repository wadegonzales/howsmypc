// Keeps a copy of the dashboard on your phone, so it still opens and can say
// "off" when the PC is off. Screen pictures and status are never cached.
const CACHE = "rusuban-2";
const SHELL = ["/", "/style.css", "/app.js", "/manifest.webmanifest", "/icon-192.png",
  "/fonts/kaku-400.woff2", "/fonts/kaku-500.woff2", "/fonts/kaku-700.woff2", "/fonts/mincho-500.woff2", "/fonts/mark.woff2"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});
self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});
self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== location.origin || url.pathname.startsWith("/api/")) return;
  // Answer from the copy right away, and refresh it in the background for next time.
  e.respondWith(caches.open(CACHE).then(async (cache) => {
    const key = e.request.mode === "navigate" ? "/" : e.request;
    const saved = await cache.match(key);
    const fresh = fetch(e.request).then((res) => { if (res.ok) cache.put(key, res.clone()); return res; });
    if (saved) { e.waitUntil(fresh.catch(() => {})); return saved; }
    return fresh;
  }));
});
