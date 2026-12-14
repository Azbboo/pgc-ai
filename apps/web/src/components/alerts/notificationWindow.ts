import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

type Destination = { ticket: string; market: "CN_A" | "US"; owner: string };
let target: Destination | undefined;

function currentViewer() {
  const state = useTerminalStore.getState();
  const auth = useAuthStore.getState();
  const owner = auth.authUser?.user_id;
  if (!owner || !auth.accessToken || state.privacyMode || state.hideSymbols || state.hideResearch) return;
  return { owner, market: state.marketMode };
}

function currentTarget() {
  const viewer = currentViewer();
  if (!target) return;
  if (viewer && viewer.owner === target.owner && viewer.market === target.market) return target;
  const { ticket } = target;
  target = undefined;
  try {
    navigator.serviceWorker?.controller?.postMessage({ kind: "close-inbox-notices", ticket });
  } catch { /* A disconnected worker cannot open a ticket that has been cleared. */ }
}

/** An opaque window ticket dies on sign-out, privacy or market changes. No user data goes to the worker. */
export function bindNotificationWindow() {
  const clear = () => { if (target) currentTarget(); };
  const auth = useAuthStore.subscribe(clear);
  const desk = useTerminalStore.subscribe(clear);
  return () => {
    target = undefined;
    auth();
    desk();
  };
}

export function openAlertWindow(ticket: unknown) {
  const destination = currentTarget();
  if (!destination || ticket !== destination.ticket) return;
  useTerminalStore.getState().openNotificationDrawer("alerts");
}

export function notifyHiddenWindow(eventId?: string) {
  if (!document.hidden || !("Notification" in window) || Notification.permission !== "granted") return;
  const viewer = currentViewer();
  if (!viewer) return;
  target = currentTarget() ?? { ...viewer, ticket: crypto.randomUUID() };
  const { ticket, market } = target;
  const tag = eventId && /^[0-9a-f]{32}$/.test(eventId) ? eventId : undefined;
  const worker = navigator.serviceWorker?.controller;
  if (worker) {
    worker.postMessage({ kind: "inbox-notice", ticket, market, tag });
    return;
  }
  const notice = new Notification("盯盘提醒", {
    body: "工作台里有一项待核对的个人提醒。", tag, icon: "/workspace-icon/192", silent: true,
  });
  notice.onclick = () => {
    notice.close();
    if (currentTarget()?.ticket === ticket) {
      window.focus();
      openAlertWindow(ticket);
    }
  };
}
