import React, { act } from "react";
import { describe, expect, it, vi } from "vitest";
import { ChanMiniChartCard } from "@/components/advisor/ChanMiniChartCard";
import { api } from "@/lib/api";
import type { ChanOverlayResponse } from "@/lib/chanApi";
import { chartQuoteKey } from "@/lib/klineHelpers";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { UniversalKlineResponse } from "@/types/terminal";
import { ChanInteractiveLayer } from "../ChanInteractiveLayer";
import { useChartQuote } from "../useChartQuote";
import {
  SYMBOL, chanKey, clickButton, client, installChanFixture, klineKey, makeChan, makeKline, mountMini, user,
} from "./chanSyncFixtures";

type Side = "C" | "K";
type View = ReturnType<typeof mountMini>["container"];
const mainKey = chartQuoteKey(user.user_id, SYMBOL, "day", "6m", "qfq");
const dates = Array.from({ length: 31 }, (_, i) => new Date(Date.UTC(2026, 10, 11 + i)))
  .filter(d => d.getUTCDay() % 6 !== 0).map(d => d.toISOString().slice(0, 10));
const day9 = dates.slice(0, 21), day10 = dates.slice(0, 22), day11 = dates.slice(0, 23);
const old = { data_origin: "cached", stale_reason: "upstream_timeout_or_empty" };
const prior = { data_origin: "cached", stale_reason: "previous_session" };
const empty = { data_origin: "unavailable", stale_reason: "no_data", latest_trade_date: null, bar_count: 0 };
const tick = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });

function MainChart() {
  const { data } = useChartQuote(SYMBOL, "day", "6m");
  if (!data) return null;
  return <ChanInteractiveLayer chart={{ current: null }} candle={{ current: null }} repaint={{ current: null }}
    averages={{ current: null }} bands={{ current: null }} symbolKey={SYMBOL} period="day" bars={data.bars}
    rawBarCount={data.bars.length} adjusted={data.adj_applied} klineRange="6m" opticTheme="console"
    subIndicator="vol" structureKey="test" />;
}

function setup(mini: boolean, lag: Side) {
  Object.assign(window, { setInterval, clearInterval });
  client.clear();
  client.setDefaultOptions({ queries: {
    retry: 1, refetchOnWindowFocus: false, staleTime: 15_000, gcTime: 300_000,
  } });
  useTerminalStore.setState({ klineRange: "6m", klineAdjustMode: "qfq" });
  const key = mini ? klineKey : mainKey;
  const c = vi.spyOn(api, "getChanOverlay")
    .mockResolvedValueOnce(lag === "C" ? makeChan(day9, 9, old) : makeChan(day10, 10, prior))
    .mockResolvedValue(makeChan(day11, 11));
  const k = vi.spyOn(api, "kline")
    .mockResolvedValueOnce(lag === "K" ? makeKline(day9, 9, old) : makeKline(day10, 10, prior))
    .mockResolvedValue(makeKline(day11, 11));
  const calls = () => [
    ...c.mock.invocationCallOrder.map(n => ({ n, name: "C" })),
    ...k.mock.invocationCallOrder.map(n => ({ n, name: "K" })),
  ].sort((a, b) => a.n - b.n).map(x => x.name);
  const snapshot = () => ({
    chan: client.getQueryData<ChanOverlayResponse>(chanKey),
    kline: client.getQueryData<UniversalKlineResponse>(key),
    counts: [client.getQueryState(chanKey)?.dataUpdateCount, client.getQueryState(key)?.dataUpdateCount],
  });
  const paired = lag === "C" ? ["C", "K"] : ["K", "C"];
  return { c, k, key, calls, paired, snapshot };
}

async function withChart(
  mini: boolean, lag: Side,
  check: (view: View, io: ReturnType<typeof setup>, unmount: () => void) => Promise<void>,
) {
  const io = setup(mini, lag);
  const root = mountMini(mini ? <ChanMiniChartCard symbol={SYMBOL} /> : <MainChart />);
  let mounted = true;
  const unmount = () => { if (mounted) root.unmount(); mounted = false; };
  try {
    await tick(10);
    await tick(10);
    await tick(10);
    const { chan, kline } = io.snapshot();
    expect([chan?.latest_trade_date, kline?.latest_trade_date]).toEqual(lag === "C"
      ? ["2026-12-09", "2026-12-10"] : ["2026-12-10", "2026-12-09"]);
    expect(io.c).toHaveBeenCalledTimes(1);
    expect(io.k).toHaveBeenCalledTimes(1);
    io.c.mockClear();
    io.k.mockClear();
    await check(root.container, io, unmount);
    expect(io.c.mock.calls.every(args => args[5] === undefined)).toBe(true);
    expect(io.k.mock.calls.every(args => args[3]?.refresh === undefined)).toBe(true);
  } finally {
    unmount();
    await act(async () => { await vi.runOnlyPendingTimersAsync(); });
    vi.clearAllTimers();
  }
}

async function retry(view: View) {
  const button = view.findButton("重试");
  expect(button).toBeTruthy();
  await act(async () => { clickButton(button!); clickButton(button!); });
  await tick(25);
}

function aligned(view: View, io: ReturnType<typeof setup>, day = "2026-12-11") {
  const { chan, kline } = io.snapshot();
  expect([chan?.latest_trade_date, kline?.latest_trade_date]).toEqual([day, day]);
  expect(chan?.bar_count).toBe(kline?.bars.length);
  expect(view.textContent).toContain("ok");
  expect(view.findButton("重试")).toBeNull();
  expect(client.getQueryCache().getAll()).toHaveLength(2);
}

describe("S66C P1-14 普通补读追上两个旧交易日", () => {
  installChanFixture();

  for (const mini of [false, true]) {
    describe(mini ? "小图" : "主图", () => {
      it.each(["C", "K"] as const)("R4 回归 %s 落后时自动补齐 12-11，两侧各一次", async lag => {
        await withChart(mini, lag, async (view, io) => {
          const observed: Array<(number | undefined)[]> = [];
          const unsubscribe = client.getQueryCache().subscribe(event => {
            if (event.type === "updated" && event.action.type === "success") {
              void Promise.resolve().then(() => observed.push(io.snapshot().counts));
            }
          });
          try {
            await tick(530);
          } finally {
            unsubscribe();
          }
          expect(io.calls()).toEqual(io.paired);
          expect(observed).toEqual([[2, 2], [2, 2]]);
          aligned(view, io);
          expect(io.snapshot().counts).toEqual([2, 2]);
          await tick(7400);
          expect(io.calls()).toEqual(io.paired);
        });
      });

      it.each(["C", "K"] as const)("R4 回归 %s 落后，同伴 no_data 不半写，手动可恢复", async lag => {
        await withChart(mini, lag, async (view, io) => {
          const before = io.snapshot();
          if (lag === "C") io.k.mockResolvedValueOnce(makeKline([], 0, empty));
          else io.c.mockResolvedValueOnce(makeChan([], 0, empty));
          await tick(530);
          expect(io.calls()).toEqual(io.paired);
          await tick(3000);
          expect(io.calls()).toEqual(io.paired);
          expect(io.snapshot()).toEqual(before);
          expect(io.snapshot().chan).toBe(before.chan);
          expect(io.snapshot().kline).toBe(before.kline);
          await retry(view);
          expect(io.calls()).toEqual([...io.paired, ...io.paired]);
          aligned(view, io);
        });
      });

      it.each(["C", "K"] as const)("R4 对照 %s 补至 12-10 仅发一次请求，再次失配才追新日", async lag => {
        await withChart(mini, lag, async (view, io) => {
          io.c.mockResolvedValue(makeChan(day10, 10));
          io.k.mockResolvedValue(makeKline(day10, 10));
          const before = io.snapshot();
          await tick(530);
          await tick(3000);
          expect(io.calls()).toEqual([lag]);
          aligned(view, io, "2026-12-10");
          if (lag === "C") expect(io.snapshot().kline).toBe(before.kline);
          else expect(io.snapshot().chan).toBe(before.chan);

          // A later reconnect advances only the peer into Friday. By the
          // time recovery starts the upstream has rolled over the weekend.
          const monday = [...day11, "2026-12-14"];
          io.c.mockResolvedValue(makeChan(monday, 14));
          io.k.mockResolvedValue(makeKline(monday, 14));
          if (lag === "C") client.setQueryData(io.key, makeKline(day11, 11));
          else client.setQueryData(chanKey, makeChan(day11, 11));
          await tick(25);
          await tick(530);
          expect(io.calls()).toEqual([lag, ...io.paired]);
          aligned(view, io, "2026-12-14");
        });
      });
    });
  }

  it.each(["C", "K"] as const)("R4 回归 小图此前同步失败，%s 落后的手动入口能追上 12-11", async lag => {
    await withChart(true, lag, async (view, io) => {
      // Reproduce the partial failure state: a concurrent ordinary read
      // advances one cache while a same-day price refresh is in flight.
      client.setQueryData(chanKey, makeChan(day9, 9));
      client.setQueryData(klineKey, makeKline(day9, 10));
      let release!: () => void;
      const pending = new Promise<void>(resolve => { release = resolve; });
      io.c.mockImplementationOnce(async () => { await pending; throw new Error("旧同步失败"); });
      io.k.mockImplementationOnce(async () => { await pending; throw new Error("旧同步失败"); });
      await tick(25);
      await tick(510);
      expect(io.c.mock.calls[0][5]).toBe(true);
      expect(io.k.mock.calls[0][3]?.refresh).toBe(true);
      await act(async () => {
        if (lag === "C") client.setQueryData(klineKey, makeKline(day10, 10));
        else client.setQueryData(chanKey, makeChan(day10, 10));
        release();
      });
      await tick(35);
      io.c.mockClear();
      io.k.mockClear();
      await retry(view);
      expect(io.calls()).toEqual(io.paired);
      aligned(view, io);
    });
  });

  it.each(["C", "K"] as const)("R4 回归 首笔 %s 非法新日不读同伴，下一轮有效包才成对提交", async lag => {
    await withChart(false, lag, async (view, io) => {
      const before = io.snapshot();
      if (lag === "C") io.c.mockResolvedValueOnce(makeChan(day11, 11, { latest_trade_date: "2026-12-32" }));
      else {
        const bad = makeKline(day11, 11);
        bad.bars[0].h = 1;
        io.k.mockResolvedValueOnce(bad);
      }
      await tick(530);
      expect(io.calls()).toEqual([lag]);
      expect(io.snapshot()).toEqual(before);
      await tick(1200);
      expect(io.calls()).toEqual([lag, ...io.paired]);
      aligned(view, io);
    });
  });

  it.each(["降级", "无效日期", "清洗缺根", "复权不同", "同伴旧日", "同伴越日", "价格不同", "网络异常"])(
    "R4 回归 同伴 K %s 时整对拒收并可再试", async kind => {
      await withChart(false, "C", async (view, io) => {
        const before = io.snapshot();
        const bad = makeKline(day11, 11);
        if (kind === "降级") Object.assign(bad, old);
        if (kind === "无效日期") bad.latest_trade_date = "2026-12-32";
        if (kind === "清洗缺根") bad.bars[1].h = 1;
        if (kind === "复权不同") bad.adj_applied = true;
        if (kind === "同伴旧日") Object.assign(bad, makeKline(day10, 10));
        if (kind === "同伴越日") Object.assign(bad, makeKline([...day11, "2026-12-14"], 14));
        if (kind === "价格不同") Object.assign(bad, makeKline(day11, 12));
        if (kind === "网络异常") io.k.mockRejectedValueOnce(new Error("离线"));
        else io.k.mockResolvedValueOnce(bad);
        await tick(530);
        expect(io.calls()).toEqual(io.paired);
        expect(io.snapshot()).toEqual(before);
        await tick(3000);
        expect(io.calls()).toEqual(io.paired);
        await retry(view);
        aligned(view, io);
      });
    },
  );

  it.each(["C 更新", "K 更新", "删 C", "删 K", "卸载", "切换会话", "正常"])(
    "R4 回归 K 已暂存，等待 C 期间%s", async change => {
      await withChart(false, "K", async (view, io, unmount) => {
        const before = io.snapshot();
        let resolve!: (c: ChanOverlayResponse) => void;
        io.c.mockReturnValueOnce(new Promise(r => { resolve = r; }));
        await tick(530);
        expect(io.calls()).toEqual(io.paired);
        expect(io.snapshot()).toEqual(before);
        await act(async () => {
          if (change === "C 更新") client.setQueryData(chanKey, makeChan(day10, 15));
          if (change === "K 更新") client.setQueryData(io.key, makeKline(day9, 15));
          if (change === "删 C") client.removeQueries({ queryKey: chanKey, exact: true });
          if (change === "删 K") client.removeQueries({ queryKey: io.key, exact: true });
          if (change === "切换会话") {
            useAuthStore.getState().clearAuth();
            useAuthStore.getState().setAuth(user, "new-token");
          }
        });
        if (change === "卸载") unmount();
        const current = io.snapshot();
        await act(async () => { resolve(makeChan(day11, 11)); });
        await tick(25);
        if (change === "正常") aligned(view, io);
        else expect(io.snapshot()).toEqual(current);
        if (change === "卸载") expect(io.c.mock.calls[0][6]?.aborted).toBe(true);
        if (change.endsWith("更新")) expect(view.findButton("重试")).toBeTruthy();
      });
    },
  );
});
