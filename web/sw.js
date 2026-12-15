/* JalSanket Offline-First Service Worker (PWA) */
const SHELL_CACHE = "jalsanket-shell-v3ui";
const API_CACHE = "jalsanket-api-v3";

const SHELL_ASSETS = [
  "/",
  "/manifest.webmanifest",
  "/static/css/styles.css?v=v3ui",
  "/static/assets/leaflet/leaflet.css",
  "/static/assets/leaflet/leaflet.js",
  "/static/data/regional-map.json",
  "/static/js/learn_data.js?v=v2",
  "/static/js/app.js?v=v3ui",
  "/static/data/fallback_snapshot.json",
  "/static/assets/icon-192.png"
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches.open(SHELL_CACHE).then((cache) => cache.addAll(SHELL_ASSETS).catch(() => null))
  );
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches.keys().then((keys) =>
      Promise.all(
        keys
          .filter((k) => k.startsWith("jalsanket-") && k !== SHELL_CACHE && k !== API_CACHE)
          .map((k) => caches.delete(k))
      )
    )
  );
  self.clients.claim();
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  if (req.headers.get("Authorization")) return;

  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;

  // Keep operator data, auth, and private records strictly out of persistent browser caches.
  if (url.pathname.startsWith("/api/")) {
    if (!/^\/api\/(stations|metrics|station\/[\w-]+\/(live|replay))$/.test(url.pathname)) return;
    event.respondWith(
      fetch(req)
        .then((res) => {
          const cc = (res.headers.get("Cache-Control") || "").toLowerCase();
          if (res.ok && !cc.includes("no-store") && !cc.includes("private")) {
            const copy = res.clone();
            caches.open(API_CACHE).then((cache) => cache.put(req, copy));
          }
          return res;
        })
        .catch(async () => {
          const cached = await caches.match(req);
          if (cached) {
            const headers = new Headers(cached.headers);
            headers.set("X-JalSanket-Offline", "1");
            return new Response(cached.body, {
              status: cached.status,
              statusText: cached.statusText,
              headers
            });
          }
          return new Response(
            JSON.stringify({ detail: "Offline and no cached API response available." }),
            { status: 503, headers: { "Content-Type": "application/json", "X-JalSanket-Offline": "1" } }
          );
        })
    );
    return;
  }

  // Stale-while-revalidate for approved public shell paths only
  const isApprovedShell =
    url.pathname === "/" ||
    url.pathname === "/demo" ||
    url.pathname === "/manifest.webmanifest" ||
    url.pathname.startsWith("/static/");
  if (!isApprovedShell) return;

  event.respondWith(
    caches.match(req).then((cached) => {
      const fetchPromise = fetch(req)
        .then((res) => {
          const cc = (res.headers.get("Cache-Control") || "").toLowerCase();
          if (res.ok && !cc.includes("no-store") && !cc.includes("private")) {
            const copy = res.clone();
            caches.open(SHELL_CACHE).then((cache) => cache.put(req, copy));
          }
          return res;
        })
        .catch(() => cached);
      return cached || fetchPromise;
    })
  );
});
