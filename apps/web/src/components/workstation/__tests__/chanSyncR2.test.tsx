import React, { act } from "react";
import { useQuery } from "@tanstack/react-query";
import { describe, expect, it, vi } from "vitest";
import { ChanMiniChartCard } from "@/components/advisor/ChanMiniChartCard";
import { api } from "@/lib/api";
import type { ChanOverlayResponse } from "@/lib/chanApi";
import { ApiError } from "@/lib/httpClient";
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
const adjusted = { adj_applied: true };

function MainChart({ plotted }: { plotted?: UniversalKlineResponse["bars"] }) {
  const { data } = useQuery<UniversalKlineResponse>({
    queryKey: mainKey, staleTime: Infinity, queryFn: () => api.kline(SYMBOL, "day", "6m", { adjust: "qfq" }),
  });
  if (!data) return null;
  return <ChanInteractiveLayer chart={{ current: null }} candle={{ current: null }} repaint={{ current: null }}
    averages={{ current: null }} bands={{ current: null }} symbolKey={SYMBOL} period="day" bars={plotted ?? data.bars}
    rawBarCount={data.bars.length} adjusted={data.adj_applied} klineRange="6m" opticTheme="console"
    subIndicator="vol" structureKey="test" />;
}

type View = ReturnType<typeof mountMini>["container"];
async function withChart(run: (view: View) => Promise<void>, node?: React.ReactElement) {
  const view = mountMini(node);
  try {
    await run(view.container);
  } finally {
    view.unmount();
    await act(async () => { await vi.runOnlyPendingTimersAsync(); });
    vi.clearAllTimers();
  }
}

describe("S66C R2 真实订阅与普通读交错", () => {
  installChanFixture();

  it("P1-03 普通 K 在 React 通知前已对齐，迟到 C 不得覆盖", async () => {
    const c = deferred<ChanOverlayResponse>();
    vi.spyOn(api, "getChanOverlay").mockReturnValue(c.promise);
    vi.spyOn(api, "kline").mockReturnValue(deferred<UniversalKlineResponse>().promise);
    await withChart(async () => {
      await tick(500);
      await act(async () => {
        await client.fetchQuery({ queryKey: klineKey, staleTime: 0, queryFn: () => makeKline(D3, 10) });
        c.resolve(makeChan(D3, 13));
      });
      expect([chan().latest_bar_close, chart().bars.at(-1)?.c]).toEqual([10, 10]);
    });
  });

  it("P1-03 160ms 等待期内普通 K 已对齐，应跳过 K 强刷", async () => {
    const normal = deferred<UniversalKlineResponse>();
    vi.spyOn(api, "getChanOverlay").mockReturnValue(deferred<ChanOverlayResponse>().promise);
    const k = vi.spyOn(api, "kline").mockResolvedValue(makeKline(D3, 11));
    const pending = client.fetchQuery({ queryKey: klineKey, staleTime: 0, queryFn: () => normal.promise });
    await withChart(async () => {
      await tick(550);
      await act(async () => { normal.resolve(makeKline(D3, 10)); await pending; });
      expect(k).not.toHaveBeenCalled();
      expect(chart().bars.at(-1)?.c).toBe(10);
    });
  });

  it.each(["C", "K"])("P1-04 %s 先到后同侧普通读更新，复权变更必须整对放弃", async first => {
    const c = deferred<ChanOverlayResponse>(), k = deferred<UniversalKlineResponse>();
    vi.spyOn(api, "getChanOverlay").mockReturnValue(c.promise);
    vi.spyOn(api, "kline").mockReturnValue(k.promise);
    await withChart(async () => {
      await tick(500);
      const sendC = () => c.resolve(makeChan(D3, 12, adjusted));
      const sendK = () => k.resolve(makeKline(D3, 12, adjusted));
      await act(async () => { if (first === "C") sendC(); else sendK(); });
      await act(async () => {
        if (first === "C") await client.fetchQuery({ queryKey: chanKey, staleTime: 0, queryFn: () => makeChan(D3, 13) });
        else await client.fetchQuery({ queryKey: klineKey, staleTime: 0, queryFn: () => makeKline(D3, 13) });
      });
      await tick(50);
      await act(async () => { if (first === "C") sendK(); else sendC(); });
      expect([chan().adj_applied, chart().adj_applied]).toEqual([false, false]);
      expect([chan().latest_bar_close, chart().bars.at(-1)?.c]).toEqual(first === "C" ? [13, 11] : [10, 13]);
    });
  });

  it.each(["全部", "中间一根"])("P1-05 清洗丢失%s蜡烛后拒收整包", async which => {
    const bad = makeKline(D3, 12);
    bad.bars.forEach((b, i) => { if (which === "全部" || i === 1) Object.assign(b, { h: 8, l: 9 }); });
    vi.spyOn(api, "getChanOverlay").mockRejectedValue(new Error("失败"));
    vi.spyOn(api, "kline").mockResolvedValue(bad);
    await withChart(async view => {
      await tick(7500);
      expect(chart().bars.at(-1)?.c).toBe(11);
      expect(view.findButton("重试")).toBeTruthy();
    });
  });

  it("P1-05 ISO 时间戳按绘图日比较，异价时可重试", async () => {
    const iso = makeKline(D3, 12);
    iso.bars[2].iso += "T00:00:00";
    vi.spyOn(api, "getChanOverlay").mockRejectedValue(new Error("失败"));
    vi.spyOn(api, "kline").mockResolvedValue(iso);
    await withChart(async view => {
      await tick(7500);
      expect(chart().bars.at(-1)?.c).toBe(12);
      expect(view.findButton("重试")).toBeTruthy();
    });
  });

  it("P1-05 同日因子缺失，即使双侧 live 也保留原复权和重试", async () => {
    client.setQueryData(chanKey, makeChan(D3, 10, adjusted));
    client.setQueryData(klineKey, makeKline(D3, 11, adjusted));
    vi.spyOn(api, "getChanOverlay").mockResolvedValue(makeChan(D3, 12));
    vi.spyOn(api, "kline").mockResolvedValue(makeKline(D3, 12));
    await withChart(async view => {
      await tick(10500);
      expect([chan().adj_applied, chart().adj_applied]).toEqual([true, true]);
      expect([chan().latest_bar_close, chart().bars.at(-1)?.c]).toEqual([10, 11]);
      expect(view.findButton("重试")).toBeTruthy();
    });
  });

  it("P1-06 连续两次 429 后首次点击生效，旧慢 K 返回不解锁新尝试", async () => {
    const limited = new ApiError("限流", 429, 2);
    const slow = deferred<UniversalKlineResponse>(), fresh = deferred<ChanOverlayResponse>();
    const c = vi.spyOn(api, "getChanOverlay").mockRejectedValueOnce(limited).mockRejectedValueOnce(limited)
      .mockReturnValue(fresh.promise);
    const k = vi.spyOn(api, "kline").mockResolvedValueOnce(makeKline(D3, 11))
      .mockReturnValueOnce(slow.promise).mockResolvedValue(makeKline(D3, 12));
    await withChart(async view => {
      await tick(2500);
      act(() => clickButton(view.findButton("重试")!));
      await tick(2000);
      const retry = view.findButton("重试")!;
      act(() => { clickButton(retry); clickButton(retry); });
      expect([c.mock.calls.length, k.mock.calls.length]).toEqual([3, 3]);
      await act(async () => { slow.resolve(makeKline(D3, 15)); });
      await act(async () => { fresh.resolve(makeChan(D3, 12)); });
      await tick(10);
      expect([chan().latest_bar_close, chart().bars.at(-1)?.c]).toEqual([12, 12]);
      expect(view.textContent).toContain("ok");
    });
  });

  it.each(["K", "C"])("P1-07 等待普通 %s 时同伴 429，禁止取消普通读或补发", async side => {
    const c = vi.spyOn(api, "getChanOverlay").mockRejectedValue(new ApiError("限流", 429, 3));
    const k = vi.spyOn(api, "kline").mockRejectedValue(new ApiError("限流", 429, 3));
    const queryKey = side === "K" ? klineKey : chanKey;
    const pending = deferred<unknown>();
    void client.fetchQuery({ queryKey, staleTime: 0, queryFn: () => pending.promise }).catch(() => {});
    const cancel = vi.spyOn(client, "cancelQueries");
    await withChart(async () => {
      await tick(700);
      expect([c.mock.calls.length, k.mock.calls.length]).toEqual(side === "K" ? [1, 0] : [0, 1]);
      expect(cancel).not.toHaveBeenCalled();
      expect(client.getQueryState(queryKey)?.fetchStatus).toBe("fetching");
      await act(async () => { pending.resolve(side === "K" ? chart() : chan()); });
    });
  });

  it("P1-07 第二次 live 后的 5 秒内手动入口不提前开放", async () => {
    const c = vi.spyOn(api, "getChanOverlay").mockResolvedValue(makeChan(D3, 10));
    vi.spyOn(api, "kline").mockResolvedValue(makeKline(D3, 11));
    await withChart(async view => {
      await tick(5500);
      expect(c).toHaveBeenCalledTimes(2);
      const early = view.findButton("重试");
      if (early) act(() => clickButton(early));
      expect(c).toHaveBeenCalledTimes(2);
      expect(early).toBeNull();
      await tick(4999);
      expect(view.findButton("重试")).toBeNull();
      await tick(1);
      await act(async () => { clickButton(view.findButton("重试")!); });
      expect(c).toHaveBeenCalledTimes(3);
    });
  });

  it("P1-12 主图配对推进后小图单独失败，普通读重试不回滚共享 C", async () => {
    useTerminalStore.setState({ klineRange: "6m", klineAdjustMode: "qfq" });
    client.setQueryData(mainKey, makeKline(D3, 11));
    const shared = deferred<ChanOverlayResponse>();
    const c = vi.spyOn(api, "getChanOverlay").mockReturnValue(shared.promise);
    const slow = deferred<UniversalKlineResponse>();
    const k = vi.spyOn(api, "kline").mockResolvedValueOnce(makeKline(D4, 12))
      .mockImplementationOnce(async () => { await slow.promise; throw new Error("小图失败"); })
      .mockResolvedValue(makeKline(D4, 12));
    await withChart(async view => {
      await tick(500);
      expect([c.mock.calls.length, k.mock.calls.length]).toEqual([1, 2]);
      await act(async () => { shared.resolve(makeChan(D4, 12)); });
      await tick(50);
      await act(async () => { slow.resolve(makeKline(D3, 11)); });
      await tick(7000);
      expect(chan().latest_trade_date).toBe(D4[3]);
      expect(client.getQueryData<UniversalKlineResponse>(mainKey)?.latest_trade_date).toBe(D4[3]);
      const retry = view.findButton("重试");
      if (retry) { act(() => clickButton(retry)); await tick(30); }
      expect(chart().latest_trade_date).toBe(D4[3]);
      expect(chan().latest_trade_date).toBe(D4[3]);
      expect(client.getQueryData<UniversalKlineResponse>(mainKey)?.latest_trade_date).toBe(D4[3]);
      expect(k.mock.calls.slice(2).map(call => call[3]?.refresh)).toEqual([undefined]);
      expect(c).toHaveBeenCalledTimes(1);
      expect(view.textContent).toContain("ok");
    }, <><MainChart /><ChanMiniChartCard symbol={SYMBOL} /></>);
  });

  it("P1-07 取消普通读返回前已登记 429，不补发 K", async () => {
    const wait = deferred<void>();
    const cancel = client.cancelQueries.bind(client);
    vi.spyOn(client, "cancelQueries").mockImplementation(async (...args) => {
      await cancel(...args);
      await wait.promise;
    });
    const response = deferred<void>();
    vi.spyOn(api, "getChanOverlay").mockImplementation(async () => {
      await response.promise;
      throw new ApiError("限流", 429, 3);
    });
    const k = vi.spyOn(api, "kline").mockResolvedValue(makeKline(D3, 11));
    void client.fetchQuery({ queryKey: klineKey, staleTime: 0,
      queryFn: () => deferred<UniversalKlineResponse>().promise }).catch(() => {});
    await withChart(async () => {
      await tick(670);
      expect(client.cancelQueries).toHaveBeenCalledTimes(1);
      await act(async () => { response.resolve(); });
      await act(async () => { wait.resolve(); });
      expect(k).not.toHaveBeenCalled();
    });
  });

  it("P1-04 另一侧已移除，换日候选不能单写或复建查询", async () => {
    const k = deferred<UniversalKlineResponse>();
    vi.spyOn(api, "getChanOverlay").mockResolvedValue(makeChan(D4, 12));
    vi.spyOn(api, "kline").mockReturnValue(k.promise);
    await withChart(async () => {
      await tick(500);
      client.removeQueries({ queryKey: chanKey, exact: true });
      await act(async () => { k.resolve(makeKline(D4, 12)); });
      expect(chart().latest_trade_date).toBe(D3[2]);
      expect(client.getQueryState(chanKey)).toBeUndefined();
    });
  });


  it.each(["C", "K"])("P1-04 %s 先到，配对取消与写入之间没有微任务", async first => {
    const c = deferred<ChanOverlayResponse>(), k = deferred<UniversalKlineResponse>();
    vi.spyOn(api, "getChanOverlay").mockReturnValue(c.promise);
    vi.spyOn(api, "kline").mockReturnValue(k.promise);
    const events: string[] = [];
    const cancel = client.cancelQueries.bind(client);
    vi.spyOn(client, "cancelQueries").mockImplementation((filters, options) => {
      events.push("cancel " + (filters?.exact ? "exact" : "broad"));
      queueMicrotask(() => events.push("microtask"));
      return cancel(filters, options);
    });
    await withChart(async () => {
      await tick(500);
      const normal = [chanKey, klineKey].map(queryKey => client.fetchQuery({
        queryKey, staleTime: 0, queryFn: () => deferred<unknown>().promise,
      }).catch(() => {}));
      const unsubscribe = client.getQueryCache().subscribe(event => {
        if (event.type === "updated" && event.action.type === "success") events.push("write");
      });
      try {
        const sendC = () => c.resolve(makeChan(D4, 12));
        const sendK = () => k.resolve(makeKline(D4, 12));
        await act(async () => { if (first === "C") sendC(); else sendK(); });
        expect(events).toEqual([]);
        await act(async () => { if (first === "C") sendK(); else sendC(); });
        expect(events).toEqual(["cancel exact", "cancel exact", "write", "write", "microtask", "microtask"]);
        await Promise.all(normal);
      } finally {
        unsubscribe();
      }
    });
  });

  it.each(["同日恢复因子", "换日滚窗"])("保护已有合法推进路径 %s", async mode => {
    const restore = mode === "同日恢复因子";
    if (!restore) {
      client.setQueryData(chanKey, makeChan(D3, 10, adjusted));
      client.setQueryData(klineKey, makeKline(D3, 11, adjusted));
    }
    const days = restore ? D3 : D4.slice(1);
    vi.spyOn(api, "getChanOverlay").mockResolvedValue(makeChan(days, 12, { adj_applied: restore }));
    vi.spyOn(api, "kline").mockResolvedValue(makeKline(days, 12, { adj_applied: restore }));
    await withChart(async view => {
      await tick(600);
      expect([chan().adj_applied, chart().adj_applied]).toEqual([restore, restore]);
      expect([chan().latest_trade_date, chart().latest_trade_date]).toEqual([days.at(-1), days.at(-1)]);
      expect(view.textContent).toContain("ok");
    });
  });

  it("主图和小图先后收到新日 K，同一份 C 允许两张图都对齐", async () => {
    useTerminalStore.setState({ klineRange: "6m", klineAdjustMode: "qfq" });
    client.setQueryData(mainKey, makeKline(D3, 11));
    const shared = deferred<ChanOverlayResponse>(), slow = deferred<UniversalKlineResponse>();
    const c = vi.spyOn(api, "getChanOverlay").mockReturnValue(shared.promise);
    const k = vi.spyOn(api, "kline").mockResolvedValueOnce(makeKline(D4, 12)).mockReturnValue(slow.promise);
    await withChart(async view => {
      await tick(500);
      await act(async () => { shared.resolve(makeChan(D4, 12)); });
      await tick(50);
      expect(client.getQueryData<UniversalKlineResponse>(mainKey)?.latest_trade_date).toBe(D4[3]);
      await act(async () => { slow.resolve(makeKline(D4, 12)); });
      await tick(50);
      expect([c.mock.calls.length, k.mock.calls.length]).toEqual([1, 2]);
      expect(chart().latest_trade_date).toBe(D4[3]);
      expect(chan().latest_trade_date).toBe(D4[3]);
      expect(view.findButton("重试")).toBeNull();
    }, <><MainChart /><ChanMiniChartCard symbol={SYMBOL} /></>);
  });

  it("主图有效盘中叠加异价时仍应核对，即使静态 K 与 C 对齐", async () => {
    useTerminalStore.setState({ klineRange: "6m", klineAdjustMode: "qfq" });
    client.setQueryData(mainKey, makeKline(D3, 10));
    const c = vi.spyOn(api, "getChanOverlay").mockResolvedValue(makeChan(D3, 11));
    vi.spyOn(api, "kline").mockResolvedValue(makeKline(D3, 11));
    await withChart(async () => {
      await tick(600);
      expect(c).toHaveBeenCalledTimes(1);
      expect(chan().latest_bar_close).toBe(11);
    }, <MainChart plotted={makeKline(D3, 11).bars} />);
  });
});
