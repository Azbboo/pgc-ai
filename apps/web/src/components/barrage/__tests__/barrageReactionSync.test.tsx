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

function loadSignals() {
  const pending = Promise.withResolvers<ApiBarrageFeedResponse>();
  vi.mocked(barrageApi.getRecent).mockReturnValueOnce(pending.promise);
  state().setSourceFilter("SIGNAL");
  expect(barrageApi.getRecent).toHaveBeenLastCalledWith(expect.objectContaining({ source: "SIGNAL" }));
  return async (...items: ApiBarrageMessageItem[]) => {
    pending.resolve({ ...feed, items });
    await pending.promise;
  };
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
  expect(state()).toMatchObject({ reactionSeq: 0, countSeq: 0, touchSeq: 0 });
});
