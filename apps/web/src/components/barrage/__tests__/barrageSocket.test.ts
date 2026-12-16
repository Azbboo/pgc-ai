import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { ApiBarrageFeedResponse, ApiBarrageMessageItem } from "@pgc-ai/api-contract";
import { connectBarrage } from "@/hooks/useBarrageSocket";
import { barrageApi } from "@/lib/barrageApi";
import { WS_BASE } from "@/lib/httpClient";
import { useBarrageStore } from "@/stores/useBarrageStore";
import { performLocalLogout, useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

const item: ApiBarrageMessageItem = {
  message_id: "1", channel: "CN_A", content: "看看", symbol: "600100.SH", symbol_name: "江南",
  symbol_market: "CN_A", mentions: [{ symbol: "600100.SH", name: "江南", market: "CN_A" }],
  author_label: "小海", is_anonymous: false, is_self: false, like_count: 2, liked_by_me: false,
  stance: "BEAR", created_at: "2026-12-16T03:12:00Z",
};
const feed: ApiBarrageFeedResponse = {
  channel: "CN_A", enabled: true, hot_symbols: [], muted_until: null, mute_reason: "", online_count: 15, items: [item],
};
const sockets: Socket[] = [];
const state = useBarrageStore.getState;
const page = Object.assign(new EventTarget(), { hidden: false });
const visible = (shown: boolean) => {
  page.hidden = !shown;
  page.dispatchEvent(new Event("visibilitychange"));
};

class Socket {
  static OPEN = 1;
  readyState = 1;
  onmessage?: (event: { data: string }) => void;
  onclose?: (event: { code: number }) => void;
  send = vi.fn();
  close = vi.fn();
  constructor(public url: string) { sockets.push(this); }
  frame(frame: unknown) { this.onmessage?.({ data: JSON.stringify(frame) }); }
  ready() { this.frame({ type: "barrage_ready", enabled: true, online_count: 15 }); }
}
let stop: (() => void) | undefined;
beforeEach(() => {
  sockets.length = 0;
  page.hidden = false;
  vi.useFakeTimers();
  vi.stubGlobal("window", globalThis);
  vi.stubGlobal("document", page);
  vi.stubGlobal("WebSocket", Socket);
  useTerminalStore.setState({ ...useTerminalStore.getInitialState(), activeView: "watch" });
  useBarrageStore.setState(useBarrageStore.getInitialState());
  vi.spyOn(barrageApi, "getRecent").mockImplementation(async ({ channel }) => ({ ...feed, channel }));
});
afterEach(() => {
  stop?.();
  stop = undefined;
  performLocalLogout();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

it("独立连接只走会话凭据，回放不断线、不积压，频道和标的变化原地更新订阅", async () => {
  stop = connectBarrage();
  const ws = sockets[0];
  expect(ws.url).toBe(WS_BASE.split(/[?#]/)[0].replace(/\/+$/, "") + "/barrage");
  expect(ws.url).not.toMatch(/[?#]/);
  ws.ready();
  await Promise.resolve();
  expect(ws.send).toHaveBeenCalledWith(JSON.stringify({ type: "channel", channel: "CN_A" }));
  expect(state().items).toEqual([item]);
  expect(state().floatingQueue).toEqual([]);
  useTerminalStore.setState({ activeView: "replay" });
  ws.frame({ type: "barrage_new", channel: "ALL", item: { ...item, channel: "ALL", message_id: "2" } });
  expect(state().items).toHaveLength(2);
  expect(state().floatingQueue).toEqual([]);
  state().setSymbolFilter(item.mentions[0]);
  expect(barrageApi.getRecent).toHaveBeenLastCalledWith(expect.objectContaining({ symbol: item.symbol }));
  useTerminalStore.setState({ marketMode: "US", activeView: "us_options" });
  expect(state().symbolFilter).toBeNull();
  expect(barrageApi.getRecent).toHaveBeenCalledTimes(3);
  expect(ws.send).toHaveBeenLastCalledWith(JSON.stringify({ type: "channel", channel: "US" }));
  ws.frame({ type: "barrage_new", channel: "CN_A", item });
  expect(state().items).toEqual([]);
  state().setPreferences({ channelScope: "ALL" });
  expect(ws.send).toHaveBeenLastCalledWith(JSON.stringify({ type: "channel", channel: "ALL" }));
  expect(sockets).toHaveLength(1);
  vi.advanceTimersByTime(20000);
  expect(ws.send).toHaveBeenLastCalledWith(JSON.stringify({ type: "ping" }));
  ws.frame({ type: "pong", online_count: 21 });
  expect(state().onlineCount).toBe(21);
});

it("推送优先于迟到的快照，撤回不复活，共鸣不回退，暂停清空飘屏", async () => {
  const pending = Promise.withResolvers<ApiBarrageFeedResponse>();
  vi.mocked(barrageApi.getRecent).mockReturnValueOnce(pending.promise);
  stop = connectBarrage();
  const ws = sockets[0];
  ws.ready();
  ws.frame({ type: "barrage_new", channel: "CN_A", item: { ...item, message_id: "2" } });
  ws.frame({ type: "barrage_react", channel: "CN_A", message_id: "1", like_count: 5 });
  ws.frame({ type: "barrage_delete", channel: "CN_A", message_id: "3" });
  ws.frame({ type: "pong", online_count: 33 });
  expect(state().floatingQueue).toHaveLength(1);
  ws.frame({ type: "barrage_config", enabled: false });
  pending.resolve({ ...feed, items: [item, { ...item, message_id: "3" }] });
  await pending.promise;
  expect(state().items.map((row) => row.message_id)).toEqual(["2", "1"]);
  expect(state().items[1].like_count).toBe(5);
  expect(state()).toMatchObject({ onlineCount: 33, enabled: false, floatingQueue: [] });
  await vi.advanceTimersByTimeAsync(1500);
  expect(barrageApi.getRecent).toHaveBeenCalledTimes(2);
});

it("隐藏标签关闭连接，断线按 2、5、10 秒退避，4001 后停止重试", () => {
  stop = connectBarrage();
  sockets[0].ready();
  visible(false);
  expect(sockets[0].close).toHaveBeenCalled();
  expect(vi.getTimerCount()).toBe(0);
  visible(true);
  for (const delay of [2000, 5000, 10000, 10000]) {
    const n = sockets.length;
    sockets.at(-1)!.onclose?.({ code: 1013 });
    vi.advanceTimersByTime(delay - 1);
    expect(sockets).toHaveLength(n);
    vi.advanceTimersByTime(1);
    expect(sockets).toHaveLength(n + 1);
  }
  sockets.at(-1)!.onclose?.({ code: 4001 });
  visible(false);
  visible(true);
  expect(vi.getTimerCount()).toBe(0);
  expect(sockets).toHaveLength(6);
});

it.each([false, true])("同账号换凭据时只重连一次，旧连接停用（策略关闭 %s）", async (closed) => {
  const user = { user_id: "member", username: "member", role: "trader", display_name: "甲" };
  const auth = useAuthStore.getState;
  auth().setAuth(user, "original");
  const generation = auth().generation;
  vi.stubGlobal("fetch", vi.fn(async () => Response.json({ user: { ...user, must_change_password: true } })));
  stop = connectBarrage();
  const old = sockets[0];
  old.ready();
  const signal = vi.mocked(barrageApi.getRecent).mock.calls.at(-1)![0].signal;
  if (closed) {
    old.onclose?.({ code: 1008 });
    await vi.advanceTimersByTimeAsync(20_000);
    visible(false);
    visible(true);
    expect(auth().authUser?.must_change_password).toBe(true);
    expect(sockets).toHaveLength(1);
    expect(vi.getTimerCount()).toBe(0);
  }
  auth().setAuth({ ...user, must_change_password: false }, "replacement");
  expect(auth().generation).toBe(generation);
  expect(old.close).toHaveBeenCalledOnce();
  expect(signal?.aborted).toBe(true);
  expect(sockets).toHaveLength(2);
  sockets[1].ready();
  expect(sockets[1].send).toHaveBeenCalledWith(JSON.stringify({ type: "channel", channel: "CN_A" }));
  auth().setAuth(user, "replacement");
  old.frame({ type: "force_logout", reason: "旧会话" });
  old.onclose?.({ code: 1013 });
  await vi.advanceTimersByTimeAsync(20_000);
  expect(auth().accessToken).toBe("replacement");
  expect(sockets).toHaveLength(2);
  expect(sockets[1].send).toHaveBeenCalledTimes(2);
  expect(state().connected).toBe(true);
  stop();
  expect(vi.getTimerCount()).toBe(0);
});

it.each(["隐私", "关闭", "登出", "异地退出", "卸载"])("%s 时清理心跳与在途数据", async (reason) => {
  useAuthStore.getState().setAuth({ user_id: "user", username: "user", role: "member", display_name: "甲" }, "test");
  stop = connectBarrage();
  const ws = sockets[0];
  ws.ready();
  state().setSymbolFilter(item.mentions[0]);
  const signal = vi.mocked(barrageApi.getRecent).mock.calls.at(-1)![0].signal;
  if (reason === "隐私") useTerminalStore.setState({ privacyMode: true });
  if (reason === "关闭") state().setPreferences({ mode: "off" });
  if (reason === "登出") performLocalLogout();
  if (reason === "异地退出") {
    ws.frame({ type: "force_logout", reason: "会话已失效" });
    expect(useAuthStore.getState().authUser).toBeNull();
    expect(useTerminalStore.getState().toasts.at(-1)?.title).toContain("重新登录");
  }
  if (reason === "卸载") stop();
  await Promise.resolve();
  ws.frame({ type: "barrage_new", channel: "CN_A", item });
  expect(signal?.aborted).toBe(true);
  expect(ws.close).toHaveBeenCalled();
  expect(vi.getTimerCount()).toBe(0);
  expect(state()).toMatchObject({ connected: false, items: [], floatingQueue: [] });
});
