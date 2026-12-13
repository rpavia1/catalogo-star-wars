/* Service Worker — Holocrón SW (Catálogo Star Wars PWA)
 * Compatible with GitHub Pages subpath hosting (uses strictly relative `./` URLs).
 */

const SHELL_CACHE = "holocron-sw-shell-v1";
const DATA_CACHE = "holocron-sw-data-v1";
const COVERS_CACHE = "holocron-sw-covers-v1";

const SHELL_FILES = [
  "./",
  "./index.html",
  "./style.css",
  "./app.js",
  "./manifest.json",
  "./holocron.ico",
  "./icons/icon-192.png",
  "./icons/icon-512.png",
];

function scopeUrl(relativePath) {
  return new URL(relativePath, self.registration.scope).toString();
}

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(SHELL_CACHE)
      .then((cache) => cache.addAll(SHELL_FILES.map((p) => scopeUrl(p))))
      .then(() => self.skipWaiting())
  );
});

self.addEventListener("activate", (event) => {
  const validCaches = new Set([SHELL_CACHE, DATA_CACHE, COVERS_CACHE]);
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(keys.filter((k) => !validCaches.has(k)).map((k) => caches.delete(k)))
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;

  const url = new URL(req.url);

  // Never intercept GitHub API or cross-origin requests (Google Fonts/Drive handled natively)
  if (url.origin !== self.location.origin) {
    return;
  }

  const scopePath = new URL(self.registration.scope).pathname;
  const relPath = url.pathname.startsWith(scopePath)
    ? url.pathname.slice(scopePath.length)
    : url.pathname;

  // 1) Dynamic JSON data (`catalog_data.json` & `read_status.json`): Network-First with cache fallback
  if (relPath === "catalog_data.json" || relPath === "read_status.json") {
    const canonicalKey = scopeUrl(`./${relPath}`);
    event.respondWith(
      fetch(req, { cache: "no-store" })
        .then((networkRes) => {
          if (networkRes && networkRes.ok) {
            const copy = networkRes.clone();
            caches.open(DATA_CACHE).then((cache) => cache.put(canonicalKey, copy));
          }
          return networkRes;
        })
        .catch(() => caches.open(DATA_CACHE).then((cache) => cache.match(canonicalKey)))
    );
    return;
  }

  // 2) Cover images (`./covers/...`): Cache-First with network fill
  if (relPath.startsWith("covers/")) {
    event.respondWith(
      caches.open(COVERS_CACHE).then((cache) =>
        cache.match(req).then((cached) => {
          if (cached) return cached;
          return fetch(req).then((networkRes) => {
            if (networkRes && networkRes.ok) {
              cache.put(req, networkRes.clone());
            }
            return networkRes;
          });
        })
      )
    );
    return;
  }

  // 3) App Shell & navigations: Stale-While-Revalidate (instant startup on tablet)
  const isNavigation = req.mode === "navigate";
  const shellKey = isNavigation ? scopeUrl("./index.html") : req;

  event.respondWith(
    caches.open(SHELL_CACHE).then((cache) =>
      cache.match(shellKey).then((cached) => {
        const networkFetch = fetch(req)
          .then((networkRes) => {
            if (networkRes && networkRes.ok) {
              cache.put(shellKey, networkRes.clone());
            }
            return networkRes;
          })
          .catch(() => cached);

        return cached || networkFetch;
      })
    )
  );
});
