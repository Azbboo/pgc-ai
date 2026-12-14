import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { bindNotificationWindow, notifyHiddenWindow, openAlertWindow } from "../notificationWindow";

const postMessage = vi.fn();
const auth = useAuthStore.getState();
const desk = useTerminalStore.getState();
const viewer = { user_id: "viewer-a", username: "not-shared", display_name: "测试", role: "user" };
let unbind: () => void;

beforeEach(() => {
  vi.stubGlobal("document", { hidden: true });
  vi.stubGlobal("Notification", { permission: "granted" });
  vi.stubGlobal("window", { Notification });
  vi.stubGlobal("navigator", { serviceWorker: { controller: { postMessage } } });
  useAuthStore.setState({ authUser: viewer, accessToken: "fixture" });
  useTerminalStore.setState({
    marketMode: "CN_A",
    privacyMode: false,
    hideResearch: false,
    hideSymbols: false,
  });
  unbind = bindNotificationWindow();
});

afterEach(() => {
  unbind();
  vi.unstubAllGlobals();
  useAuthStore.setState(auth, true);
  useTerminalStore.setState(desk, true);
  vi.clearAllMocks();
});

describe("系统通知回到原窗口", () => {
  it("只发送匿名定位信息，凭本窗口的临时标记打开消息中心", () => {
    notifyHiddenWindow("unknown-600519");
    const data = postMessage.mock.calls[0][0];
    expect(data).toEqual({
      kind: "inbox-notice",
      market: "CN_A",
      ticket: expect.any(String),
      tag: undefined,
    });
    openAlertWindow("other");
    expect(useTerminalStore.getState().notificationDrawerOpen).toBe(false);
    openAlertWindow(data.ticket);
    expect(useTerminalStore.getState()).toMatchObject({
      notificationDrawerOpen: true,
      notificationDrawerTab: "alerts",
    });
  });
  it("前台、未授权或已遮挡时不弹系统通知", () => {
    vi.stubGlobal("document", { hidden: false });
    notifyHiddenWindow();
    vi.stubGlobal("document", { hidden: true });
    vi.stubGlobal("Notification", { permission: "denied" });
    notifyHiddenWindow();
    vi.stubGlobal("Notification", { permission: "granted" });
    useTerminalStore.setState({ privacyMode: true });
    notifyHiddenWindow();
    expect(postMessage).not.toHaveBeenCalled();
  });
  it.each(["market", "owner", "privacy", "logout"])("遇到 %s 变更后旧通知失效", (reason) => {
    const id = "0123456789abcdef".repeat(2);
    notifyHiddenWindow(id);
    const data = postMessage.mock.calls[0][0];
    expect(data.tag).toBe(id);
    if (reason === "owner") useAuthStore.setState({ authUser: { ...viewer, user_id: "viewer-b" } });
    if (reason === "logout") useAuthStore.setState({ accessToken: null });
    if (reason === "market") useTerminalStore.setState({ marketMode: "US" });
    if (reason === "privacy") useTerminalStore.setState({ hideResearch: true });
    useAuthStore.setState({ authUser: viewer, accessToken: "fixture" });
    useTerminalStore.setState({ marketMode: "CN_A", hideResearch: false });
    openAlertWindow(data.ticket);
    expect(useTerminalStore.getState().notificationDrawerOpen).toBe(false);
    notifyHiddenWindow(id);
    expect(postMessage.mock.calls[1][0]).toEqual({ kind: "close-inbox-notices", ticket: data.ticket });
    expect(postMessage.mock.calls[2][0].ticket).not.toBe(data.ticket);
  });
});
