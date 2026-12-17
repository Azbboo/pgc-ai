import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import type { ApiBarrageFeedResponse, ApiBarrageMessageItem, ApiBarrageReactResponse } from "@pgc-ai/api-contract";
import { connectBarrage } from "@/hooks/useBarrageSocket";
import { barrageApi } from "@/lib/barrageApi";
import { useBarrageStore } from "@/stores/useBarrageStore";
import { performLocalLogout, useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { ReactButton } from "../BarrageParts";

const state = useBarrageStore.getState;
const signal: ApiBarrageMessageItem = {
  message_id: "sig", channel: "CN_A", author_label: "首板精选", stance: "SIGNAL", content: "盘中首次触发",
  symbol: "600123.SH", symbol_market: "CN_A", symbol_name: "江南", mentions: [],
  like_count: 0, liked_by_me: false, is_self: false, is_anonymous: false, created_at: "2026-12-17T03:00:00Z",
};
const feed: ApiBarrageFeedResponse = {
  channel: "CN_A", enabled: true, hot_symbols: [], items: [], online_count: 4, muted_until: null, mute_reason: "",
};

let stop: () => void;
class Socket {
  static current: Socket;
  static OPEN = 1;
  readyState = Socket.OPEN;
  onmessage?: (event: { data: string }) => void;
  constructor() { Socket.current = this; }
  send = vi.fn();
  close = vi.fn();
  frame(frame: object) { this.onmessage?.({ data: JSON.stringify(frame) }); }
}

beforeEach(async () => {
  vi.useFakeTimers();
  vi.stubGlobal("React", React);
  vi.stubGlobal("window", globalThis);
  vi.stubGlobal("document", Object.assign(new EventTarget(), { hidden: false }));
  vi.stubGlobal("WebSocket", Socket);
  useTerminalStore.setState({ ...useTerminalStore.getInitialState(), activeView: "watch" });
  useAuthStore.getState().setAuth({ user_id: "u", username: "user", role: "trader", display_name: "甲" }, "test");
  useBarrageStore.setState(useBarrageStore.getInitialState());
  vi.spyOn(barrageApi, "getRecent").mockResolvedValue(feed);
  vi.spyOn(barrageApi, "react").mockRejectedValue(new Error("未安排回执"));
  state().setSourceFilter("TRADER");
  stop = connectBarrage();
  Socket.current.frame({ type: "barrage_ready", enabled: true, online_count: 4 });
  await Promise.resolve();
});

afterEach(() => {
  stop();
  performLocalLogout();
  vi.useRealTimers();
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

function broadcast(item = signal) {
  Socket.current.frame({ type: "barrage_new", channel: "CN_A", item });
}

function count(like_count: number, message_id = signal.message_id) {
  Socket.current.frame({ type: "barrage_react", channel: "CN_A", message_id, like_count });
}

function deferHistory() {
  const pending = Promise.withResolvers<ApiBarrageFeedResponse>();
  vi.mocked(barrageApi.getRecent).mockReturnValueOnce(pending.promise);
  return async (...items: ApiBarrageMessageItem[]) => {
    pending.resolve({ ...feed, items });
    await pending.promise;
  };
}

function loadSignals() {
  const resolve = deferHistory();
  state().setSourceFilter("SIGNAL");
  expect(barrageApi.getRecent).toHaveBeenLastCalledWith(expect.objectContaining({ source: "SIGNAL" }));
  return resolve;
}

// Capture the real button's event handler during server rendering, then control only network timing.
function clickReaction(item: ApiBarrageMessageItem) {
  const pending = Promise.withResolvers<ApiBarrageReactResponse>();
  vi.mocked(barrageApi.react).mockReturnValueOnce(pending.promise);
  let click!: () => Promise<void>;
  function Probe() {
    const button = ReactButton({ item });
    click = button.props.onClick;
    return button;
  }
  renderToStaticMarkup(<Probe />);
  const done = click();
  expect(barrageApi.react).toHaveBeenLastCalledWith(item.message_id);
  return async (liked_by_me: boolean, like_count: number) => {
    pending.resolve({ message_id: item.message_id, liked_by_me, like_count });
    await done;
  };
}

function expectBoth(liked_by_me: boolean, like_count: number) {
  const expected = { message_id: signal.message_id, liked_by_me, like_count };
  expect(state().items).toMatchObject([expected]);
  expect(state().floatingQueue).toMatchObject([{ item: expected }]);
  expect(state().reactions[signal.message_id]).toMatchObject({ liked_by_me, like_count });
}

it.each(["回执", "旧历史"])("两次公开共鸣后%s先到，迟到的本人回执不得把总数从 2 改回 1", async (first) => {
  broadcast();
  expect(state().items).toEqual([]);
  const history = loadSignals();
  const reply = clickReaction(state().floatingQueue[0].item);
  count(1);
  count(2);
  expect(state().floatingQueue[0].item.like_count).toBe(2);
  if (first === "回执") {
    await reply(true, 1);
    expect(state().floatingQueue[0].item).toMatchObject({ liked_by_me: true, like_count: 2 });
    await history(signal);
  } else {
    await history(signal);
    expect(state().items[0].like_count).toBe(2);
    await reply(true, 1);
  }
  expectBoth(true, 2);
  expect(state().reactions.sig).toMatchObject({ localSeq: 1, countSeq: 2, wsSeq: 2 });
});

it.each([
  { initial: 1, wasLiked: false, peak: 2, final: 1 },
  { initial: 2, wasLiked: true, peak: 1, final: 0 },
])("公开总数 $initial → $peak → $final，迟到的回执不得撤销他人取消赞", async ({ initial, wasLiked, peak, final }) => {
  const original = { ...signal, like_count: initial, liked_by_me: wasLiked };
  broadcast(original);
  const history = loadSignals();
  const reply = clickReaction(state().floatingQueue[0].item);
  count(peak);
  count(final);
  await reply(!wasLiked, peak);
  expect(state().floatingQueue[0].item.like_count).toBe(final);
  await history(original);
  expectBoth(!wasLiked, final);
});

it("点击前的公开计数不阻断本人回执，旧零赞也不能使本人点赞成功后总数为零", async () => {
  await loadSignals()(signal);
  broadcast();
  count(4);
  await clickReaction(state().items[0])(true, 5);
  expectBoth(true, 5);
  await clickReaction(state().items[0])(false, 4);
  const reply = clickReaction(state().items[0]);
  count(0);
  await reply(true, 1);
  expectBoth(true, 1);
  expect(state().reactions.sig).toMatchObject({ localSeq: 3, countSeq: 5, wsSeq: 4 });
});

it("抽屉先收到历史并点赞，首次公开飘屏继承已确认的本人选择", async () => {
  await loadSignals()(signal);
  expect(state().floatingQueue).toEqual([]);
  await clickReaction(state().items[0])(true, 1);
  broadcast();
  expect(state().floatingQueue[0].item).toMatchObject({ liked_by_me: true, like_count: 1 });
  count(1);
  broadcast();
  expectBoth(true, 1);
});

it.each(["点击前", "点击后"])("在途历史不能用%s的零赞广播覆盖后来生效的本人点赞", async (when) => {
  broadcast();
  const history = loadSignals();
  if (when === "点击前") count(0);
  const reply = clickReaction(state().floatingQueue[0].item);
  if (when === "点击后") count(0);
  await reply(true, 1);
  expect(state().floatingQueue[0].item.like_count).toBe(1);
  await history(signal);
  expectBoth(true, 1);
});

it.each([true, false])("飘屏已点赞后重放旧消息，最新历史修正两处和后续重放，本人选择为 %s", async (liked) => {
  broadcast();
  await clickReaction(state().floatingQueue[0].item)(true, 1);
  count(1);
  const history = loadSignals();
  broadcast();
  expect(state().items[0]).toMatchObject({ liked_by_me: true, like_count: 1 });
  const latest = { ...signal, content: "最新历史", liked_by_me: liked, like_count: liked ? 1 : 0 };
  await history(latest);
  expect(state().items).toEqual([latest]);
  expectBoth(liked, latest.like_count);
  expect(state().reactions.sig).toMatchObject({ localSeq: 1, countSeq: 2, wsSeq: 2 });
  state().setSourceFilter("TRADER");
  await Promise.resolve();
  expect(state().floatingQueue).toHaveLength(1);
  state().finishFlight(signal.message_id);
  const again = loadSignals();
  broadcast({ ...signal, liked_by_me: !liked, like_count: liked ? 0 : 1 });
  expect(state().items[0]).toMatchObject({ liked_by_me: liked, like_count: latest.like_count });
  expect(state().floatingQueue).toEqual([]);
  await again(latest);
});

it("异地取消赞与在途公开计数独立合并，保留本人标记、无关飘屏和新增消息", async () => {
  const mine = { ...signal, is_self: true, liked_by_me: true, like_count: 2 };
  broadcast(mine);
  broadcast({ ...signal, message_id: "other", stance: "CHAT" });
  const history = loadSignals();
  broadcast();
  broadcast({ ...signal, message_id: "fresh" });
  count(1);
  await history({ ...signal, like_count: 0 });
  expect(state().items.map((row) => row.message_id)).toEqual(["fresh", "sig"]);
  expect(state().items[1]).toMatchObject({ liked_by_me: false, like_count: 1, is_self: true });
  expect(state().floatingQueue[0].item).toEqual(state().items[1]);
  expect(state().floatingQueue.map(({ item }) => item.message_id)).toEqual(["sig", "other", "fresh"]);
  Socket.current.frame({ type: "barrage_delete", channel: "CN_A", message_id: signal.message_id });
  expect(state().reactions.sig).toBeUndefined();
  expect(state().items.map((row) => row.message_id)).toEqual(["fresh"]);
});

it("历史中的本人选择和公开计数可在两处都不可见时保留，回执兼容未传起点的调用", async () => {
  await loadSignals()({ ...signal, liked_by_me: true, like_count: 5 });
  state().setSourceFilter("TRADER");
  await Promise.resolve();
  count(6);
  broadcast();
  expect(state().floatingQueue[0].item).toMatchObject({ liked_by_me: true, like_count: 6 });
  state().applyReaction({ message_id: signal.message_id, liked_by_me: false, like_count: 5 });
  expect(state().floatingQueue[0].item).toMatchObject({ liked_by_me: false, like_count: 5 });
  expect(state().reactions.sig).toMatchObject({ localSeq: 1, countSeq: 2, wsSeq: 1 });
});

it.each(["重置", "关闭", "登出"])("按最近访问保留 200 条记录，%s 后清空选择、计数与序号", (action) => {
  for (let i = 0; i < 200; i++) count(1, String(i));
  count(2, "0");
  state().applyReaction({ message_id: "200", liked_by_me: true, like_count: 1 });
  expect(Object.keys(state().reactions)).toHaveLength(200);
  expect(state().reactions["0"]).toMatchObject({ like_count: 2, wsSeq: 201 });
  expect(state().reactions["1"]).toBeUndefined();
  expect(state().reactions["200"]).toMatchObject({ liked_by_me: true, localSeq: 1, countSeq: 202 });
  if (action === "重置") state().resetSession();
  else if (action === "关闭") state().setPreferences({ mode: "off" });
  else performLocalLogout();
  expect(state().reactions).toEqual({});
  expect(state()).toMatchObject({ reactionSeq: 0, countSeq: 0, touchSeq: 0, loadSeq: 0, reconcileSeq: 0 });
});

const likedSignal = { ...signal, liked_by_me: true, like_count: 1 };

it("同账号另一端取消唯一赞，旧的已赞历史不能与零赞广播拼成已赞状态", async () => {
  broadcast();
  const reply = clickReaction(state().floatingQueue[0].item);
  count(1);
  await reply(true, 1);
  const stale = loadSignals();
  count(0);
  expect(state().floatingQueue[0].item).toMatchObject({ liked_by_me: false, like_count: 0 });
  expect(state().reactions.sig).toMatchObject({ liked_by_me: false, like_count: 0 });
  await stale(likedSignal);
  expectBoth(false, 0);
  expect(barrageApi.getRecent).toHaveBeenCalledTimes(2);
});

it.each([true, false])("本人计数出现后归零，丢弃迟到的点赞回执且不重拉，已切来源 %s", async (switched) => {
  broadcast();
  const reply = clickReaction(state().floatingQueue[0].item);
  count(1);
  count(0);
  if (switched) await loadSignals()(signal);
  const before = state();
  await reply(true, 1);
  if (switched) expectBoth(false, 0);
  else {
    expect(state().items).toEqual([]);
    expect(state().floatingQueue[0].item).toMatchObject({ liked_by_me: false, like_count: 0 });
    expect(state().reactions.sig).toMatchObject({ liked_by_me: false, like_count: 0 });
  }
  expect(state()).toBe(before);
  expect(barrageApi.getRecent).toHaveBeenCalledTimes(switched ? 2 : 1);
});

it("本人计数出现后归零又涨回 1，保留当前选择直到一次完整重读确认", async () => {
  await loadSignals()(signal);
  broadcast();
  const reply = clickReaction(state().items[0]);
  count(1);
  count(0);
  count(1);
  const latest = deferHistory();
  await reply(true, 1);
  expectBoth(false, 1);
  expect(state()).toMatchObject({ reactionSeq: 0, countSeq: 3, reconcileSeq: 1, loadSeq: 3 });
  expect(barrageApi.getRecent).toHaveBeenCalledTimes(3);
  await latest({ ...likedSignal, content: "已重新核对" });
  expectBoth(true, 1);
  expect(state().items[0].content).toBe("已重新核对");
  expect(state().reactions.sig.hydrateLoadSeq).toBe(3);
  expect(barrageApi.getRecent).toHaveBeenCalledTimes(3);
});

it.each([false, true])("留在交易员页时重读冲突信号的来源，保留原抽屉，已有在途请求 %s", async (loading) => {
  const trader = { ...signal, message_id: "trader", stance: "CHAT" as const };
  state().hydrateFeed({ ...feed, items: [trader] });
  const history = state().items;
  broadcast();
  const reply = clickReaction(state().floatingQueue[0].item);
  count(1);
  count(0);
  count(1);
  const previous = loading ? deferHistory() : undefined;
  if (previous) state().openDrawer();
  const latest = deferHistory();
  await reply(true, 1);
  if (previous) await previous(trader);
  expect(state().floatingQueue[0].item).toMatchObject({ liked_by_me: false, like_count: 1 });
  expect(barrageApi.getRecent).toHaveBeenLastCalledWith(expect.objectContaining({ source: "SIGNAL" }));
  await latest(likedSignal);
  expect(state().floatingQueue[0].item).toEqual(likedSignal);
  expect(state().reactions.sig).toMatchObject({ liked_by_me: true, like_count: 1, hydrateLoadSeq: 2 });
  expect(state().sourceFilter).toBe("TRADER");
  expect(state().items).toBe(history);
  expect(barrageApi.getRecent).toHaveBeenCalledTimes(loading ? 3 : 2);
});

it.each([signal, likedSignal])("只收到零赞且点击后新快照也为零，重读后采用服务端的 $liked_by_me", async (server) => {
  broadcast();
  const reply = clickReaction(state().floatingQueue[0].item);
  count(0);
  await loadSignals()(signal);
  const latest = deferHistory();
  await reply(true, 1);
  expectBoth(false, 0);
  expect(state()).toMatchObject({ reactionSeq: 0, countSeq: 1, reconcileSeq: 1, loadSeq: 3 });
  expect(barrageApi.getRecent).toHaveBeenCalledTimes(3);
  await latest(server);
  expectBoth(server.liked_by_me, server.like_count);
  expect(barrageApi.getRecent).toHaveBeenCalledTimes(3);
});

it("点击之前已发起的历史虽在零赞广播后才到达，也不能否定本次点赞回执", async () => {
  broadcast();
  const history = loadSignals();
  const reply = clickReaction(state().floatingQueue[0].item);
  count(0);
  await history(signal);
  await reply(true, 1);
  expectBoth(true, 1);
  expect(barrageApi.getRecent).toHaveBeenCalledTimes(2);
});

it("冲突重读替代在途旧请求，静默失败不会清空飘屏或显示加载失败", async () => {
  broadcast();
  const reply = clickReaction(state().floatingQueue[0].item);
  count(1);
  count(0);
  count(1);
  const stale = loadSignals();
  const recent = vi.mocked(barrageApi.getRecent);
  const request = recent.mock.calls.at(-1)![0].signal;
  recent.mockRejectedValueOnce(new Error("暂时不可用"));
  await reply(true, 1);
  expect(request?.aborted).toBe(true);
  await stale(likedSignal);
  expect(state()).toMatchObject({ feedError: false, items: [], reconcileSeq: 1 });
  expect(state().floatingQueue[0].item).toMatchObject({ liked_by_me: false, like_count: 1 });
  expect(recent).toHaveBeenCalledTimes(3);
});

it("每分钟只修正已有消息的共鸣，不补行、删行或重排，无变化时保留原列表", async () => {
  const other = { ...signal, message_id: "other" };
  await loadSignals()(likedSignal, other);
  broadcast();
  const history = state().items;
  const loadSeq = state().loadSeq;
  const recent = vi.mocked(barrageApi.getRecent);
  recent.mockResolvedValueOnce({ ...feed, items: [other, likedSignal] });
  state().openDrawer();
  await Promise.resolve();
  expect(state().items).toBe(history);
  recent.mockResolvedValue({ ...feed, items: [{ ...signal, message_id: "unknown" }, { ...signal, content: "旧文" }] });
  await vi.advanceTimersByTimeAsync(60_000);
  expect(state().items).toEqual([signal, other]);
  expect(state().items[1]).toBe(history[1]);
  expect(state().floatingQueue[0].item).toEqual(signal);
  expect(state().reactions.sig).toMatchObject({ liked_by_me: false, like_count: 0, hydrateLoadSeq: loadSeq });
  const corrected = state().items;
  await vi.advanceTimersByTimeAsync(60_000);
  expect(state().items).toBe(corrected);
  expect(state().loadSeq).toBe(loadSeq);
  expect(recent).toHaveBeenCalledTimes(5);
});

it("元信息刷新同步仅飘屏的条目，并保留请求期间的本人操作和公开总数", async () => {
  broadcast();
  const history = state().items;
  vi.mocked(barrageApi.getRecent).mockResolvedValueOnce({ ...feed, items: [likedSignal] });
  state().openDrawer();
  await Promise.resolve();
  expect(state().items).toBe(history);
  expect(state().floatingQueue[0].item).toEqual(likedSignal);
  const stale = deferHistory();
  await vi.advanceTimersByTimeAsync(60_000);
  await clickReaction(state().floatingQueue[0].item)(false, 0);
  count(2);
  await stale(likedSignal);
  expect(state().items).toBe(history);
  expect(state().floatingQueue[0].item).toMatchObject({ liked_by_me: false, like_count: 2 });
  expect(state().reactions.sig).toMatchObject({ liked_by_me: false, like_count: 2 });
});

it("零赞消息首次出现、历史覆盖和在途元信息合并后都不得显示本人已赞", async () => {
  const invalid = { ...signal, liked_by_me: true };
  broadcast(invalid);
  expect(state().floatingQueue[0].item).toEqual(signal);
  await loadSignals()(likedSignal);
  state().hydrateFeed({ ...feed, items: [invalid] });
  expectBoth(false, 0);
  await clickReaction(state().items[0])(true, 1);
  const stale = deferHistory();
  state().openDrawer();
  count(0);
  expectBoth(false, 0);
  await stale(likedSignal);
  expectBoth(false, 0);
});

it("每条消息只保留最近 16 次公开计数，点击前的事件不影响新回执", async () => {
  await loadSignals()(signal);
  broadcast();
  for (let i = 1; i <= 20; i++) count(i);
  count(1);
  count(0);
  const history = state().reactions.sig.wsHistory;
  expect(history).toHaveLength(16);
  expect(history?.[0]).toEqual({ seq: 7, count: 7 });
  expect(history?.at(-1)).toEqual({ seq: 22, count: 0 });
  await clickReaction(state().items[0])(true, 1);
  expectBoth(true, 1);
  expect(state().reactions.sig.wsHistory).toBe(history);
});
