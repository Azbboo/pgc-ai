import { describe, expect, it, vi } from "vitest";
import {
  dispatchIntradayWsFrame,
  FORCE_LOGOUT_CLOSE_CODE,
  processIntradayWsClose,
  shouldStopReconnectOnClose,
} from "../intradaySocketHelpers";

describe("intraday WS force_logout & 4001 close handling", () => {
  it("dispatches force_logout frames to onForceLogout with reason", () => {
    const callbacks = {
      onSessionStatus: vi.fn(),
      onTicks: vi.fn(),
      onFlash: vi.fn(),
      onSentinel: vi.fn(),
      onRuleTriggered: vi.fn(),
      onForceLogout: vi.fn(),
    };

    const result = dispatchIntradayWsFrame(
      JSON.stringify({ type: "force_logout", reason: "账号已被管理员禁用" }),
      callbacks
    );

    expect(result).toBe("force_logout");
    expect(callbacks.onForceLogout).toHaveBeenCalledWith("账号已被管理员禁用");
  });

  it("stops reconnect and invokes logout when closed with code 4001", () => {
    const onForceLogout = vi.fn();
    const onDisconnected = vi.fn();
    const scheduleReconnect = vi.fn();

    expect(shouldStopReconnectOnClose(FORCE_LOGOUT_CLOSE_CODE, false)).toBe(true);

    const res = processIntradayWsClose({
      code: 4001,
      reason: "会话已被踢出",
      alreadyForceLoggedOut: false,
      onForceLogout,
      onDisconnected,
      scheduleReconnect,
    });

    expect(res.stoppedReconnect).toBe(true);
    expect(onForceLogout).toHaveBeenCalledWith("会话已被踢出");
    expect(onDisconnected).toHaveBeenCalledTimes(1);
    expect(scheduleReconnect).not.toHaveBeenCalled();
  });

  it("does not schedule reconnect or re-fire logout if already forceLoggedOut", () => {
    const onForceLogout = vi.fn();
    const onDisconnected = vi.fn();
    const scheduleReconnect = vi.fn();

    const res = processIntradayWsClose({
      code: 1000,
      alreadyForceLoggedOut: true,
      onForceLogout,
      onDisconnected,
      scheduleReconnect,
    });

    expect(res.stoppedReconnect).toBe(true);
    expect(onForceLogout).not.toHaveBeenCalled();
    expect(onDisconnected).toHaveBeenCalledTimes(1);
    expect(scheduleReconnect).not.toHaveBeenCalled();
  });

  it("schedules reconnect on transient disconnect when not forceLoggedOut", () => {
    const onForceLogout = vi.fn();
    const onDisconnected = vi.fn();
    const scheduleReconnect = vi.fn();

    const res = processIntradayWsClose({
      code: 1006,
      alreadyForceLoggedOut: false,
      onForceLogout,
      onDisconnected,
      scheduleReconnect,
    });

    expect(res.stoppedReconnect).toBe(false);
    expect(onForceLogout).not.toHaveBeenCalled();
    expect(onDisconnected).toHaveBeenCalledTimes(1);
    expect(scheduleReconnect).toHaveBeenCalledTimes(1);
  });
});
