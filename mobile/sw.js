"use strict";

/* BackTrace Mobile v1.0.4 — offline cache-first service worker. */

const CACHE_NAME = "backtrace-mobile-v1.0.4-r1";
const PRECACHE_ASSETS = [
  "./",
  "./index.html",
  "./styles.css",
  "./theme.js",
  "./demo-data.js",
  "./engine.js",
  "./store.js",
  "./app.js",
  "./manifest.webmanifest",
  "./sw.js",
  "./icons/icon.svg",
  "./icons/icon-192.png",
  "./icons/icon-512.png",
  "./icons/icon-maskable.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil(
    caches
      .open(CACHE_NAME)
      .then((cache) => cache.addAll(PRECACHE_ASSETS))
  );
});

self.addEventListener("message", (event) => {
  if (event.data && event.data.type === "SKIP_WAITING") {
    event.waitUntil(self.skipWaiting());
  }
});

self.addEventListener("activate", (event) => {
  event.waitUntil(
    caches
      .keys()
      .then((keys) =>
        Promise.all(
          keys
            .filter((key) => key.startsWith("backtrace-mobile-") && key !== CACHE_NAME)
            .map((key) => caches.delete(key))
        )
      )
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;

  let reqUrl;
  try {
    reqUrl = new URL(req.url);
  } catch (_err) {
    return;
  }

  /* Cache only same-origin static assets; let paired PC API calls hit the network. */
  if (reqUrl.origin !== self.location.origin) return;
  if (reqUrl.pathname.includes("/api/") || reqUrl.pathname.endsWith("/pair")) return;

  const scope = new URL(self.registration.scope);
  if (!reqUrl.pathname.startsWith(scope.pathname)) return;
  const requestedPath = reqUrl.origin + reqUrl.pathname;
  const cacheable = PRECACHE_ASSETS.some((asset) => new URL(asset, scope).href === requestedPath);
  if (!cacheable && req.mode !== "navigate") return;

  event.respondWith(
    caches.open(CACHE_NAME).then((cache) =>
      cache.match(req, { ignoreSearch: true }).then((cached) => {
        if (cached) return cached;
        return fetch(req).catch(() => {
          if (req.mode === "navigate") return cache.match("./index.html");
          return new Response("Offline", { status: 503, statusText: "Offline" });
        });
      })
    )
  );
});
