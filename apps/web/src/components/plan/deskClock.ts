import { cnSession } from "@/lib/domesticSession";

export function observeDeskClock(day: string | null, refresh: () => void) {
  let previous = cnSession(new Date());
  if (day && day !== previous.day) return;
  let last = Date.now();
  let pendingRefresh = false;

  function check() {
    const now = Date.now();
    const next = cnSession(new Date(now));
    const rollover = previous.day !== next.day;
    const crossed = (minute: number) => previous.minute < minute && next.minute >= minute;
    const auction = next.minute >= 555 && next.minute < 570;
    const active = (next.minute >= 570 && next.minute <= 690) || (next.minute >= 780 && next.minute < 905);
    const overdue = (auction || active) && now - last >= (auction ? 14_000 : 29_000);
    if (rollover || (next.state === "trading" && (crossed(690) || crossed(780) || crossed(905) || overdue)))
      pendingRefresh = true;
    // A suspended tab may have no interval callbacks at all. Check the boundary on focus too.
    if (document.visibilityState !== "visible") return;
    previous = next;
    if (!pendingRefresh) return;
    pendingRefresh = false;
    last = now;
    refresh();
    if (day && next.day !== day) dispose();
  }
  const timer = window.setInterval(check, 15_000);
  document.addEventListener("visibilitychange", check);
  window.addEventListener("focus", check);
  function dispose() {
    window.clearInterval(timer);
    document.removeEventListener("visibilitychange", check);
    window.removeEventListener("focus", check);
  }
  return dispose;
}
