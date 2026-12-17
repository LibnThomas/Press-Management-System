/* Press Management System - service worker (version {{ version }}).
   When the app can't be reached - the computer that runs it is off or restarting, its internet is down,
   or the Cloudflare tunnel isn't running - pages show the app's own "can't reach the system" page
   (templates/offline.html) instead of the browser's or Cloudflare's error page. That page tries again
   by itself and opens the real page as soon as the app answers.
   Pages and data always come from the server; only that page and the logo are kept on the device. */
const CACHE = "press-{{ version }}";
const OFFLINE_URL = "/offline/";
const KEEP = [OFFLINE_URL, "{{ logo_url|escapejs }}"];
// what Cloudflare answers when it can't reach the app: bad gateway, time-outs, 52x, 530 (tunnel down)
const UNREACHABLE = [502, 503, 504, 520, 521, 522, 523, 524, 525, 526, 527, 530];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE)
    .then((cache) => Promise.all(KEEP.map((url) => cache.add(new Request(url, { cache: "reload" })).catch(() => null))))
    .then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((k) => k.startsWith("press-") && k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

function unreachablePage() {
  return caches.match(OFFLINE_URL, { ignoreSearch: true }).then((page) => page || new Response(
    "<!DOCTYPE html><meta charset='utf-8'><meta name='viewport' content='width=device-width, initial-scale=1'>" +
    "<title>Can't reach the system</title><p style='font:16px system-ui, sans-serif; text-align:center; margin-top:30vh'>" +
    "The system can't be reached right now. <a href=''>Try again</a></p>",
    { status: 503, headers: { "Content-Type": "text/html; charset=utf-8" } }));
}

self.addEventListener("fetch", (event) => {
  const req = event.request;
  if (req.method !== "GET") return;
  const url = new URL(req.url);
  if (url.origin !== self.location.origin) return;
  if (req.mode === "navigate") {  // pages: always from the app; its own page when the app doesn't answer
    event.respondWith(fetch(req)
      .then((resp) => (UNREACHABLE.includes(resp.status) ? unreachablePage() : resp))
      .catch(unreachablePage));
    return;
  }
  if (KEEP.includes(url.pathname + url.search) && url.pathname !== OFFLINE_URL) {  // the logo: the kept copy when offline
    event.respondWith(fetch(req)
      .then((resp) => (UNREACHABLE.includes(resp.status) ? caches.match(req).then((hit) => hit || resp) : resp))
      .catch(() => caches.match(req)));
  }
});
