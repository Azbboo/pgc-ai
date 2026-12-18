import { expect, it, vi } from "vitest";
import { dispatchIntradayWsFrame } from "../intradaySocketHelpers";

it.each(["auction_matrix_ready", "auction_ai_ready"])("转发 %s 竞价状态", (type) => {
  const payload = { type, trade_date: "2026-12-04", ai_status: type === "auction_matrix_ready" ? "pending" : "ready" };
  const callbacks = {
    onAuctionUpdated: vi.fn(), onSessionStatus: vi.fn(), onTicks: vi.fn(), onFlash: vi.fn(),
    onSentinel: vi.fn(), onRuleTriggered: vi.fn(), onForceLogout: vi.fn(),
  };
  expect(dispatchIntradayWsFrame(JSON.stringify(payload), callbacks)).toBe("handled");
  expect(callbacks.onAuctionUpdated).toHaveBeenCalledExactlyOnceWith(payload);
  expect(callbacks.onTicks).not.toHaveBeenCalled();
});
