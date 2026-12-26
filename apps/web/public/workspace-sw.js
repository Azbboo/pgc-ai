/* Offline navigations show a static notice. No quote, request, response, storage or identity is retained. */
const unavailable = `<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>连接已中断 · PGC-AI</title>
<style>body{background:#090c11;color:#f0f3fa;font:16px/1.8 system-ui;display:grid;place-items:center;height:95dvh}
main{max-width:24rem;padding:2rem}strong{color:#a3bcff}p{color:#b4bed4}h1{font-size:1.5rem}a{color:#a3bcff}</style>
<main><strong>PGC</strong><h1>暂时无法连接工作台</h1><p>行情和个人记录需要联网读取。请恢复连接后核对行情日期与消息记录。</p>
<a href="">重新连接</a></main></html>`;
self.addEventListener("activate", event => event.waitUntil(self.clients.claim()));
self.addEventListener("fetch", event => {
  const request=event.request;
  if (request.method!=="GET" || request.mode!=="navigate" || request.destination!=="document")return;
  const url=new URL(request.url);
  if(url.origin!==self.location.origin||url.pathname.startsWith("/api/")||url.pathname.startsWith("/_next/"))return;
  event.respondWith(fetch(request).catch(()=>new Response(unavailable,{
    status:503,headers:{"Content-Type":"text/html;charset=utf-8","Cache-Control":"no-store"}
  })));
});

// The client URL is the initial navigation (often /login). It does not
// follow in-app navigation. The originating window checks the live account,
// market, privacy state and ticket again before opening any personal content.
function appWindow(client) {
  return client?.type === "window" && new URL(client.url).origin === self.location.origin;
}

self.addEventListener("message", event => {
  const { kind, ticket, market, tag } = event.data || {};
  const source = event.source;
  if (!appWindow(source) || typeof ticket !== "string" || !/^[0-9a-f-]{36}$/.test(ticket)) return;
  if (kind === "close-inbox-notices") {
    event.waitUntil(self.registration.getNotifications().then(notices => {
      for (const item of notices) {
        if (item.data?.ticket === ticket && item.data.client === source.id) item.close();
      }
    }));
    return;
  }
  if (kind !== "inbox-notice" || !["CN_A", "US"].includes(market) || source.visibilityState !== "hidden") return;
  event.waitUntil(self.registration.showNotification("盯盘提醒", {
    body: "工作台里有一项待核对的个人提醒。",
    icon: "/workspace-icon/192",
    tag: typeof tag === "string" && /^[0-9a-f]{32}$/.test(tag) ? tag : undefined,
    silent: true,
    data: { client: source.id, market, ticket }
  }));
});

self.addEventListener("notificationclick", event => {
  event.notification.close();
  const { client, ticket } = event.notification.data || {};
  event.waitUntil((async () => {
    const tab = typeof client === "string" ? await self.clients.get(client) : null;
    if (appWindow(tab)) {
      await tab.focus();
      tab.postMessage({ kind: "open-inbox", ticket });
    } else {
      // Never dispatch an earlier member's notification into a different open session.
      // Retired US frontend routes always fall back to the A-share root desk.
      await self.clients.openWindow("/");
    }
  })());
});
