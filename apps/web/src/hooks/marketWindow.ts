/** Browser connections use the same HttpOnly cookie as HTTP. A tab with a previous
 * profile must not display the new member's notifications, even for a single frame. */
export function initialMarketFrame(raw: unknown, member: string | null) {
  try {
    const msg = JSON.parse(String(raw));
    if (msg?.type === "force_logout") return "logout";
    if (msg?.type === "session_status" && msg.viewer_id === member) return "ready";
  } catch {
    /* invalid opening frame */
  }
  return "mismatch";
}

export function marketWindow(close: () => void, reopen: () => void) {
  let suspended = false;
  const pause = () => {
    suspended = true;
    close();
  };
  const resume = (event: PageTransitionEvent) => {
    if (!event.persisted || !suspended) return;
    suspended = false;
    reopen();
  };
  window.addEventListener("pagehide", pause);
  window.addEventListener("pageshow", resume);
  return () => {
    window.removeEventListener("pagehide", pause);
    window.removeEventListener("pageshow", resume);
    close();
  };
}
