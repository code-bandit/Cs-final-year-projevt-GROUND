// GROUND web app service worker (D-035): shows outlook alarms pushed by the server, opens the app on tap.
self.addEventListener("push", (event) => {
  let d = {};
  try { d = event.data ? event.data.json() : {}; } catch (e) { d = { title: "GROUND", body: event.data && event.data.text() }; }
  event.waitUntil(self.registration.showNotification(d.title || "GROUND", {
    body: d.body || "", data: d.data || {}, icon: "/app/icon-192.png", badge: "/app/icon-192.png",
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  event.waitUntil((async () => {
    const all = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
    for (const c of all) if (c.url.includes("/app/") && "focus" in c) return c.focus();
    return self.clients.openWindow("/app/");
  })());
});
