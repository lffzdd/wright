// Shows notifications while the page is closed, and fetches pictures through the page's encrypted link:
// an <img> asks the network, where the relay has nothing to show.

const API = "/api/v1/";
const PATIENCE_MS = 60000;

self.addEventListener("install", () => { void self.skipWaiting(); });
self.addEventListener("activate", (event) => { event.waitUntil(self.clients.claim()); });

self.addEventListener("fetch", (event) => {
  const address = new URL(event.request.url);
  if (event.request.method !== "GET" || address.origin !== location.origin || !address.pathname.startsWith(API)) return;
  event.respondWith(throughPage(event.clientId, address.pathname + address.search));
});

async function throughPage(clientId, path) {
  const page = clientId && await self.clients.get(clientId);
  if (!page) return new Response(null, { status: 504 });
  const answer = await new Promise((resolve) => {
    const { port1, port2 } = new MessageChannel();
    const timer = setTimeout(() => resolve(null), PATIENCE_MS);
    port1.onmessage = (message) => { clearTimeout(timer); resolve(message.data); };
    page.postMessage({ type: "wright-fetch", path }, [port2]);
  });
  if (!answer) return new Response(null, { status: 504 });
  return new Response(answer.body, { status: answer.status, headers: { "Content-Type": answer.type } });
}

self.addEventListener("push", (event) => {
  const said = event.data ? event.data.json() : {};
  event.waitUntil(self.registration.showNotification(said.title || "Wright", {
    body: said.body || "", tag: said.tag || said.session, icon: "/phone/icon-192.png", badge: "/phone/icon-192.png",
    data: { session: said.session },
  }));
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  event.waitUntil(show(event.notification.data && event.notification.data.session));
});

async function show(session) {
  const pages = await self.clients.matchAll({ type: "window" });
  const page = pages.find((item) => item.url.startsWith(self.registration.scope));
  if (page) {
    page.postMessage({ type: "wright-show", session });
    await page.focus();
    return;
  }
  const at = session ? `#session=${encodeURIComponent(session)}` : "";
  await self.clients.openWindow(self.registration.scope + at);
}
