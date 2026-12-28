import { act } from "react";
import { describe, expect, it, vi } from "vitest";
import { api } from "@/lib/api";
import type { ChanOverlayResponse } from "@/lib/chanApi";
import { ApiError } from "@/lib/httpClient";
import type { UniversalKlineResponse } from "@/types/terminal";
import {
  D3, D4, chanKey, clickButton, client, installChanFixture, klineKey, makeChan, makeKline, mountMini, resetClient,
} from "./chanSyncFixtures";

describe("PGC-S66C R1: useChanSync 真实 React 19 生命周期与竞态回归 (P1-03 ~ P1-07)", () => {
  installChanFixture();

  it("P1-03: 强刷途中普通读提交新交易日或更新价后，旧强刷不得退日覆盖，且已删查询不被复建", async () => {
    let resolveC!: (v: ChanOverlayResponse) => void;
    let resolveK!: (v: UniversalKlineResponse) => void;
    vi.spyOn(api, "getChanOverlay").mockImplementation(() => new Promise((r) => { resolveC = r; }));
    vi.spyOn(api, "kline").mockImplementation(() => new Promise((r) => { resolveK = r; }));
    const mounted = mountMini();
    try {
      await act(async () => { await vi.advanceTimersByTimeAsync(500); });
      // Normal read commits newer 2026-12-10 before older force refresh returns 2026-12-09.
      act(() => { client.setQueryData(klineKey, makeKline(D4, 13)); });
      await act(async () => {
        resolveK(makeKline(D3, 11));
        resolveC(makeChan(D3, 11));
        await Promise.resolve();
      });
      expect(client.getQueryData<UniversalKlineResponse>(klineKey)?.latest_trade_date).toBe("2026-12-10");
      expect(client.getQueryData<ChanOverlayResponse>(chanKey)?.latest_bar_close).toBe(10);
    } finally {
      mounted.unmount();
    }

    // Removed query must NOT be recreated as a 0-observer entry.
    resetClient();
    let resolveC2!: (v: ChanOverlayResponse) => void;
    vi.spyOn(api, "getChanOverlay").mockImplementation(() => new Promise((r) => { resolveC2 = r; }));
    vi.spyOn(api, "kline").mockResolvedValue(makeKline(D3, 11));
    const m2 = mountMini();
    try {
      await act(async () => { await vi.advanceTimersByTimeAsync(500); });
      client.removeQueries({ queryKey: chanKey, exact: true });
      await act(async () => { resolveC2(makeChan(D3, 11)); await Promise.resolve(); });
      expect(client.getQueryCache().find({ queryKey: chanKey, exact: true })).toBeUndefined();
    } finally {
      m2.unmount();
    }
  });

  it.each(["C-first", "K-first"] as const)("P1-04: 两侧返回新交易日 12-10 时 %s 顺序均原子提交双方并对齐", async (order) => {
    let resolveC!: (v: ChanOverlayResponse) => void;
    let resolveK!: (v: UniversalKlineResponse) => void;
    const signals: Array<AbortSignal | undefined> = [];
    vi.spyOn(api, "getChanOverlay").mockImplementation((_s, _p, _r, _a, _ao, _rf, sig) => {
      signals.push(sig);
      return new Promise((r) => { resolveC = r; });
    });
    vi.spyOn(api, "kline").mockImplementation(() => new Promise((r) => { resolveK = r; }));
    const mounted = mountMini();
    try {
      await act(async () => { await vi.advanceTimersByTimeAsync(500); });
      if (order === "C-first") {
        await act(async () => { resolveC(makeChan(D4, 12)); await vi.advanceTimersByTimeAsync(50); });
        await act(async () => { resolveK(makeKline(D4, 12)); await vi.advanceTimersByTimeAsync(50); });
      } else {
        await act(async () => { resolveK(makeKline(D4, 12)); await vi.advanceTimersByTimeAsync(50); });
        await act(async () => { resolveC(makeChan(D4, 12)); await vi.advanceTimersByTimeAsync(50); });
      }
      expect(signals[0]?.aborted).toBe(false);
      expect(client.getQueryData<ChanOverlayResponse>(chanKey)?.latest_trade_date).toBe("2026-12-10");
      expect(client.getQueryData<UniversalKlineResponse>(klineKey)?.latest_trade_date).toBe("2026-12-10");
      expect(mounted.container.textContent).toContain("ok");
    } finally {
      mounted.unmount();
    }
  });

  it("P1-05: 拒收单根截断、缺 adj_applied、offline 覆盖 live 与四摘要全缺的坏包并保留重试入口", async () => {
    const cases: Array<() => void> = [
      () => {
        vi.spyOn(api, "getChanOverlay").mockRejectedValue(new Error("fail"));
        vi.spyOn(api, "kline").mockResolvedValue(makeKline(["2026-12-09"], 12));
      },
      () => {
        vi.spyOn(api, "getChanOverlay").mockRejectedValue(new Error("fail"));
        vi.spyOn(api, "kline").mockResolvedValue(makeKline(D3, 12, { adj_applied: undefined }));
      },
      () => {
        vi.spyOn(api, "getChanOverlay").mockResolvedValue(makeChan(D3, 11, { data_origin: "offline" }));
        vi.spyOn(api, "kline").mockResolvedValue(makeKline(D3, 11));
      },
      () => {
        vi.spyOn(api, "getChanOverlay").mockResolvedValue(
          makeChan(D3, 11, { latest_bar_high: undefined, latest_bar_low: undefined, latest_bar_close: undefined, visible_price_digest: undefined })
        );
        vi.spyOn(api, "kline").mockResolvedValue(makeKline(D3, 11));
      },
    ];
    for (const setup of cases) {
      resetClient();
      vi.restoreAllMocks();
      setup();
      const mounted = mountMini();
      try {
        await act(async () => { await vi.advanceTimersByTimeAsync(10500); });
        expect(client.getQueryData<ChanOverlayResponse>(chanKey)?.latest_bar_close).toBe(10);
        expect(client.getQueryData<UniversalKlineResponse>(klineKey)?.bars.length).toBe(3);
        expect(mounted.container.findButton("重试")).toBeTruthy();
      } finally {
        mounted.unmount();
      }
    }
  });

  it("P1-06: 真实 React 挂载下手动重试单击/同步双击不自中止 signal、异步回包成功对齐且不触发 500ms 自动续排", async () => {
    const signals: Array<AbortSignal | undefined> = [];
    let resolveManualC!: (v: ChanOverlayResponse) => void;
    const chanSpy = vi.spyOn(api, "getChanOverlay")
      .mockRejectedValueOnce(new ApiError("刷新过于频繁，请在 3 秒后重试", 429, 3))
      .mockImplementationOnce((_s, _p, _r, _a, _ao, _rf, sig) => {
        signals.push(sig);
        return new Promise((r) => { resolveManualC = r; });
      });
    const klineSpy = vi.spyOn(api, "kline").mockResolvedValue(makeKline(D3, 11));
    const mounted = mountMini();
    try {
      await act(async () => { await vi.advanceTimersByTimeAsync(500); });
      expect(mounted.container.findButton("重试")).toBeNull();
      await act(async () => { await vi.advanceTimersByTimeAsync(3000); });
      const btn = mounted.container.findButton("重试");
      expect(btn).toBeTruthy();
      // Synchronous double click must send exactly one manual request and must NOT abort its own signal.
      act(() => { clickButton(btn!); clickButton(btn!); });
      expect(chanSpy).toHaveBeenCalledTimes(2);
      expect(klineSpy).toHaveBeenCalledTimes(2);
      expect(signals[0]?.aborted).toBe(false);
      await act(async () => {
        await vi.advanceTimersByTimeAsync(100);
        resolveManualC(makeChan(D3, 11));
        await Promise.resolve();
      });
      expect(client.getQueryData<ChanOverlayResponse>(chanKey)?.latest_bar_close).toBe(11);
      await act(async () => { await vi.advanceTimersByTimeAsync(1000); });
      expect(chanSpy).toHaveBeenCalledTimes(2); // Zero spurious 500ms auto-retry!
    } finally {
      mounted.unmount();
    }
  });

  it("P1-07: 429 即时跨小图共享且不等慢 K，错开挂载与 live 复权拒收均严守 5s 冷却", async () => {
    // 1. C gets 429 (3s) at 500ms while K hangs until 4000ms -> 2nd mini mounted at 600ms must NOT hit at 1100ms.
    let resolveSlowK!: (v: UniversalKlineResponse) => void;
    const chanSpy = vi.spyOn(api, "getChanOverlay").mockRejectedValue(new ApiError("刷新过于频繁，请在 3 秒后重试", 429));
    vi.spyOn(api, "kline").mockImplementation(() => new Promise((r) => { resolveSlowK = r; }));
    const m1 = mountMini();
    let m2: ReturnType<typeof mountMini> | null = null;
    try {
      await act(async () => { await vi.advanceTimersByTimeAsync(500); });
      expect(chanSpy).toHaveBeenCalledTimes(1);
      await act(async () => { await vi.advanceTimersByTimeAsync(100); });
      m2 = mountMini();
      await act(async () => { await vi.advanceTimersByTimeAsync(600); }); // t=1200ms (past m2's 500ms)
      expect(chanSpy).toHaveBeenCalledTimes(1);
      await act(async () => { await vi.advanceTimersByTimeAsync(2300); }); // t=3500ms -> 3s elapsed from t=500!
      expect(m1.container.findButton("重试")).toBeTruthy();
      expect(m2.container.findButton("重试")).toBeTruthy();
      resolveSlowK(makeKline(D3, 11));
    } finally {
      m2?.unmount();
      m1.unmount();
    }

    // 2. Live response rejected locally for adj_applied mismatch still enforces 5s server cooldown.
    resetClient();
    vi.restoreAllMocks();
    const chanSpy2 = vi.spyOn(api, "getChanOverlay").mockResolvedValue(makeChan(D3, 11, { adj_applied: true }));
    vi.spyOn(api, "kline").mockResolvedValue(makeKline(D3, 11));
    const m3 = mountMini();
    let m4: ReturnType<typeof mountMini> | null = null;
    try {
      await act(async () => { await vi.advanceTimersByTimeAsync(200); });
      m4 = mountMini(); // staggered 200ms
      await act(async () => { await vi.advanceTimersByTimeAsync(300); }); // t=500
      expect(chanSpy2).toHaveBeenCalledTimes(1);
      await act(async () => { await vi.advanceTimersByTimeAsync(1500); }); // t=2000 (past 700 & 1700!)
      expect(chanSpy2).toHaveBeenCalledTimes(1);
      await act(async () => { await vi.advanceTimersByTimeAsync(3600); }); // t=5600 (past 5500)
      expect(chanSpy2).toHaveBeenCalledTimes(2);
    } finally {
      m4?.unmount();
      m3.unmount();
    }
  });
});
