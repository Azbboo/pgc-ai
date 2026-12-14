import { expect, it, vi } from "vitest";
import { initialMarketFrame, marketWindow } from "../marketWindow";

it("checks account identity before either market can update a tab", () => {
  const first = (viewer_id?: string | null) => JSON.stringify({ type: "session_status", viewer_id });
  expect(initialMarketFrame(first(null), null)).toBe("ready");
  expect(initialMarketFrame(first("abc"), "abc")).toBe("ready");
  expect(initialMarketFrame(first(), "abc")).toBe("mismatch");
  expect(initialMarketFrame(first("other"), null)).toBe("mismatch");
  expect(initialMarketFrame(first(null), "abc")).toBe("mismatch");
  expect(initialMarketFrame(first("other"), "abc")).toBe("mismatch");
  expect(initialMarketFrame("invalid", "abc")).toBe("mismatch");
  expect(initialMarketFrame('{"type":"force_logout"}', "abc")).toBe("logout");
});

it("reconnects a restored page only once and removes both listeners when leaving", () => {
  const page = new EventTarget();
  const later = () => page.dispatchEvent(Object.assign(new Event("pageshow"), { persisted: true }));
  const close = vi.fn(),
    open = vi.fn();
  vi.stubGlobal("window", page);
  try {
    const dispose = marketWindow(close, open);
    later();
    expect(open).not.toHaveBeenCalled();
    page.dispatchEvent(new Event("pagehide"));
    expect(close).toHaveBeenCalledOnce();
    later();
    later();
    dispose();
    page.dispatchEvent(new Event("pagehide"));
    later();
    expect(open).toHaveBeenCalledOnce();
    expect(close).toHaveBeenCalledTimes(2);
  } finally {
    vi.unstubAllGlobals();
  }
});
