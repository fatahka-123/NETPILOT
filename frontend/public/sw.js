// NetPilot app: works offline for the basic screens, and shows notifications (plan reminders, payments, outages).
// API calls and signed-in data always go to the network — nothing private is stored here.
const CACHE = "netpilot-shell-v3";
const SHELL = ["/offline.html", "/icon.svg", "/brand/netpilot-mark.png", "/icons/icon-192.png", "/icons/badge-96.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((k) => k !== CACHE).map((k) => caches.delete(k))))
    .then(() => self.clients.claim()));
});

self.addEventListener("fetch", (e) => {
  const req = e.request;
  const url = new URL(req.url);
  if (req.method !== "GET" || url.origin !== self.location.origin || url.pathname.startsWith("/api/")) return;
  if (req.mode === "navigate") {
    // Pages: always fresh from the network; the offline page only when there's no connection.
    e.respondWith(fetch(req).catch(() => caches.match("/offline.html")));
    return;
  }
  if (url.pathname.startsWith("/_next/static/") || url.pathname.startsWith("/icons/")) {
    // Build files never change once published: keep a copy so the app opens fast.
    e.respondWith(caches.match(req).then((hit) => hit || fetch(req).then((res) => {
      if (res.ok) { const copy = res.clone(); caches.open(CACHE).then((c) => c.put(req, copy)); }
      return res;
    })));
  }
});

self.addEventListener("push", (e) => {
  let d = { title: "NetPilot", body: "", url: "/app" };
  try { d = { ...d, ...(e.data ? e.data.json() : {}) }; } catch (_) { d.body = e.data ? e.data.text() : ""; }
  e.waitUntil(self.registration.showNotification(d.title, {
    body: d.body, icon: "/icons/icon-192.png", badge: "/icons/badge-96.png", data: { url: d.url || "/app" },
  }));
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const target = new URL((e.notification.data && e.notification.data.url) || "/app", self.location.origin);
  if (target.origin !== self.location.origin) return; // only ever open NetPilot's own pages
  e.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((wins) => {
    for (const w of wins) { if ("focus" in w) { w.navigate(target.href); return w.focus(); } }
    return self.clients.openWindow(target.href);
  }));
});
