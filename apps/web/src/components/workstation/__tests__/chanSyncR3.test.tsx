import React, { act } from "react";
import { onlineManager, useQuery } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import { ChanMiniChartCard } from "@/components/advisor/ChanMiniChartCard";
import { api } from "@/lib/api";
import type { ChanOverlayResponse } from "@/lib/chanApi";
import { chartQuoteKey } from "@/lib/klineHelpers";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { UniversalKlineResponse } from "@/types/terminal";
import { ChanInteractiveLayer } from "../ChanInteractiveLayer";
import {
  D3, D4, SYMBOL, chanKey, clickButton, client, installChanFixture, klineKey, makeChan, makeKline, mountMini, user,
} from "./chanSyncFixtures";

function deferred<T>() {
  let resolve!: (v: T) => void;
  const promise = new Promise<T>((r) => { resolve = r; });
  return { promise, resolve };
}
const tick = async (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
const chan = () => client.getQueryData<ChanOverlayResponse>(chanKey)!;
const chart = () => client.getQueryData<UniversalKlineResponse>(klineKey)!;
const mainKey = chartQuoteKey(user.user_id, SYMBOL, "day", "6m", "qfq");

function MainChart() {
  const { data } = useQuery<UniversalKlineResponse>({
    queryKey: mainKey, staleTime: Infinity, queryFn: () => api.kline(SYMBOL, "day", "6m", { adjust: "qfq" }),
  });
  if (!data) return null;
  return <ChanInteractiveLayer chart={{ current: null }} candle={{ current: null }} repaint={{ current: null }}
    averages={{ current: null }} bands={{ current: null }} symbolKey={SYMBOL} period="day" bars={data.bars}
    rawBarCount={data.bars.length} adjusted={data.adj_applied} klineRange="6m" opticTheme="console"
    subIndicator="vol" structureKey="test" />;
}

type View = ReturnType<typeof mountMini>["container"];
const main = () => client.getQueryData<UniversalKlineResponse>(mainKey)!;
const empty = { data_origin: "unavailable", stale_reason: "no_data", latest_trade_date: null, bar_count: 0 };
const nextC = () => makeChan(D4, 12);
const nextK = () => makeKline(D4, 12);

function prepare(mode: "transient" | "K" | "C") {
  const shared = deferred<ChanOverlayResponse>();
  const mainForce = deferred<UniversalKlineResponse>(), miniForce = deferred<void>();
  const c = vi.spyOn(api, "getChanOverlay").mockReturnValueOnce(shared.promise).mockResolvedValue(nextC());
  const k = vi.spyOn(api, "kline");
  if (mode !== "C") {
    client.setQueryData(mainKey, makeKline(D3, 11));
    k.mockReturnValueOnce(mainForce.promise);
  }
  k.mockImplementationOnce(async () => {
    await miniForce.promise;
    if (mode !== "C") throw new Error("小图强刷失败");
    return nextK();
  });
  if (mode !== "K") {
    client.setQueryData(klineKey, makeKline(D3, 11), { updatedAt: Date.now() - 29750 });
    k.mockResolvedValueOnce(mode === "transient" ? makeKline(D3, 10) : nextK());
  }
  k.mockResolvedValue(nextK());
  return { shared, mainForce, miniForce, c, k };
}

async function recovery(
  mode: "transient" | "K" | "C",
  run: (view: View, io: ReturnType<typeof prepare>) => Promise<void>,
  expectedKeys = mode === "C" ? 2 : 3,
) {
  useTerminalStore.setState({ klineRange: "6m", klineAdjustMode: "qfq" });
  client.setDefaultOptions({ queries: {
    retry: 1, refetchOnWindowFocus: false, staleTime: 15_000, gcTime: 300_000,
  } });
  const io = prepare(mode);
  const { shared, mainForce, miniForce, c, k } = io;
  const root = mountMini(<>{mode !== "C" && <MainChart />}<ChanMiniChartCard symbol={SYMBOL} /></>);
  try {
    await tick(510);
    expect(c.mock.calls.map(args => args[5])).toEqual([true]);
    expect(k.mock.calls.map(args => args[3]?.refresh)).toEqual(mode === "C" ? [true] : [true, true]);
    if (mode !== "K") {
      await act(async () => {
        onlineManager.setOnline(false);
        onlineManager.setOnline(true);
        await vi.advanceTimersByTimeAsync(15);
      });
      expect(k.mock.calls.at(-1)?.[3]?.refresh).toBeUndefined();
      expect(chart().bars.at(-1)?.c).toBe(mode === "C" ? 12 : 10);
      if (mode === "transient") expect(root.container.textContent).toContain("ok");
    } else {
      await tick(15);
    }
    await act(async () => { shared.resolve(nextC()); mainForce.resolve(nextK()); });
    await tick(50);
    await act(async () => { miniForce.resolve(); });
    await tick(7000);
    expect([chan().latest_trade_date, chart().latest_trade_date])
      .toEqual(mode === "C" ? [D3[2], D4[3]] : [D4[3], D3[2]]);
    if (mode !== "C") expect(main().latest_trade_date).toBe(D4[3]);
    c.mockClear();
    k.mockClear();
    await run(root.container, io);
    expect(k.mock.calls.every(args => args[3]?.refresh === undefined)).toBe(true);
    expect(c.mock.calls.every(args => args[5] === undefined)).toBe(true);
    expect(client.getQueryCache().getAll()).toHaveLength(expectedKeys);
  } finally {
    root.unmount();
    onlineManager.setOnline(true);
    await act(async () => { await vi.runOnlyPendingTimersAsync(); });
    vi.clearAllTimers();
  }
}

async function retry(view: View) {
  const button = view.findButton("重试");
  expect(button).toBeTruthy();
  await act(async () => { clickButton(button!); clickButton(button!); });
  await tick(20);
}

describe("S66C R3 恢复普通读", () => {
  installChanFixture();

  it("P1-12 在途重连短暂对齐后共享 C 推进，小图仍能单独补 K", async () => {
    await recovery("transient", async (view, { c, k }) => {
      const before = [chan(), main()];
      await retry(view);
      expect([c.mock.calls.length, k.mock.calls.length]).toEqual([0, 1]);
      expect(chan()).toBe(before[0]);
      expect(main()).toBe(before[1]);
      expect(chart().latest_trade_date).toBe(D4[3]);
      expect(view.findButton("重试")).toBeNull();
    });
  });

  it("P1-14 重连已推进 K，只普通补读落后的 C", async () => {
    await recovery("C", async (view, { c, k }) => {
      const before = chart();
      await retry(view);
      expect([c.mock.calls.length, k.mock.calls.length]).toEqual([1, 0]);
      expect(chart()).toBe(before);
      expect(chan().latest_trade_date).toBe(D4[3]);
      expect(view.textContent).toContain("ok");
      await act(async () => { await client.refetchQueries({ queryKey: chanKey, exact: true }); });
      expect(c.mock.calls.at(-1)).toEqual([SYMBOL, "day", "6m", "qfq"]);
    });
  });

  it.each(["C", "K"] as const)("P1-14 补 C 期间 %s 版本变化，丢弃迟到结果", async side => {
    await recovery("C", async (view, { c, k }) => {
      const slow = deferred<ChanOverlayResponse>();
      c.mockReturnValueOnce(slow.promise);
      await retry(view);
      expect([c.mock.calls.length, k.mock.calls.length]).toEqual([1, 0]);
      await act(async () => {
        if (side === "C") client.setQueryData(chanKey, makeChan(D4, 13));
        else client.setQueryData(klineKey, makeKline(D4, 13));
      });
      const before = chan();
      await act(async () => { slow.resolve(nextC()); });
      await tick(20);
      expect(chan()).toBe(before);
    });
  });

  it("P1-14 补 C 期间移除共享查询，迟到结果不重新建键", async () => {
    await recovery("C", async (view, { c, k }) => {
      const slow = deferred<ChanOverlayResponse>();
      c.mockReturnValueOnce(slow.promise);
      await retry(view);
      expect([c.mock.calls.length, k.mock.calls.length]).toEqual([1, 0]);
      client.removeQueries({ queryKey: chanKey, exact: true });
      await act(async () => { slow.resolve(nextC()); });
      await tick(20);
      expect(client.getQueryState(chanKey)).toBeUndefined();
    }, 1);
  });

  it("P1-14 点击前缓存追至同日但 C 缺一根，按实时根数只读 C", async () => {
    await recovery("C", async (view, { c, k }) => {
      client.setQueryData(chanKey, makeChan(D4.slice(1), 12));
      await retry(view);
      expect([c.mock.calls.length, k.mock.calls.length]).toEqual([1, 0]);
      expect(chan().bar_count).toBe(4);
      expect(view.textContent).toContain("ok");
    });
  });

  it("P1-14 点击前小图 K 从落后转为领先，按最新方向普通读 C", async () => {
    await recovery("K", async (view, { c, k }) => {
      const dates = [...D4, "2026-12-11"];
      c.mockResolvedValueOnce(makeChan(dates, 13));
      client.setQueryData(klineKey, makeKline(dates, 13));
      await retry(view);
      expect([c.mock.calls.length, k.mock.calls.length]).toEqual([1, 0]);
      expect(chan().latest_trade_date).toBe(dates[4]);
      expect(chart().latest_trade_date).toBe(dates[4]);
      expect(main().latest_trade_date).toBe(D4[3]);
    });
  });

  it.each(["no_data", "清洗缺根", "复权不符", "降级", "旧日期"])("P1-15 补 K 首次 %s 不落库，第二次成功", async kind => {
    await recovery("K", async (view, { c, k }) => {
      const before = chart(), structure = chan(), mainK = main();
      const bad = nextK();
      if (kind === "no_data") Object.assign(bad, empty, { bars: [] });
      if (kind === "清洗缺根") bad.bars[1].h = 1;
      if (kind === "复权不符") bad.adj_applied = true;
      if (kind === "降级") Object.assign(bad, { data_origin: "cached", stale_reason: "upstream_timeout_or_empty" });
      if (kind === "旧日期") Object.assign(bad, makeKline(D3, 15));
      k.mockResolvedValueOnce(bad);
      const version = client.getQueryState(klineKey)?.dataUpdateCount;
      await retry(view);
      expect(k).toHaveBeenCalledTimes(1);
      expect(chart()).toBe(before);
      expect(client.getQueryState(klineKey)?.dataUpdateCount).toBe(version);
      expect(view.findButton("重试")).toBeTruthy();
      await retry(view);
      expect([c.mock.calls.length, k.mock.calls.length]).toEqual([0, 2]);
      expect(chart().latest_trade_date).toBe(D4[3]);
      expect(chan()).toBe(structure);
      expect(main()).toBe(mainK);
      expect(view.findButton("重试")).toBeNull();
    });
  });

  it.each(["no_data", "无摘要", "复权不符", "降级"])("P1-15 补 C 首次 %s 保留原 C 和入口，第二次成功", async kind => {
    await recovery("C", async (view, { c, k }) => {
      const before = chan(), candle = chart();
      const bad = nextC();
      if (kind === "no_data") Object.assign(bad, empty);
      if (kind === "无摘要") bad.visible_price_digest = "";
      if (kind === "复权不符") bad.adj_applied = true;
      if (kind === "降级") Object.assign(bad, { data_origin: "offline" });
      c.mockResolvedValueOnce(bad);
      await retry(view);
      expect([c.mock.calls.length, k.mock.calls.length]).toEqual([1, 0]);
      expect(chan()).toBe(before);
      expect(view.findButton("重试")).toBeTruthy();
      await retry(view);
      expect([c.mock.calls.length, k.mock.calls.length]).toEqual([2, 0]);
      expect(chart()).toBe(candle);
      expect(chan().latest_trade_date).toBe(D4[3]);
      expect(view.textContent).toContain("ok");
    });
  });
});
