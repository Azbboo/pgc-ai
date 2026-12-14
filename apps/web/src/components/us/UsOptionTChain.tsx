"use client";

import { labReference } from "./labReference";
import { ArrowRight, Crosshair, Table2 } from "lucide-react";
import { useScrollPlace } from "@/hooks/useScrollPlace";
import { useCallback, useLayoutEffect, useMemo, useRef, useState } from "react";
import type { ApiUsOptionContractItem } from "@pgc-ai/api-contract";
import { contractInputs } from "@/lib/usContractInputs";
import { fmtPrice } from "@/lib/formatters";
import { classifyMoneyness, fmtGreek, fmtIntCount, fmtIvPct, pairChainRows } from "@/lib/usOptionsHelpers";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { OptionTermTooltip } from "./OptionTermTooltip";
import { UsManualAssumptions } from "./UsManualAssumptions";
import { daysToExpiry, usToday } from "./usSession";
import { ChainColumns } from "./ChainColumns";
import { ChainFilters, type ChainProps } from "./ChainFilters";
import { ChainSelection } from "./ChainSelection";
import { locateInChain, type StrikeLocation } from "./strikeLocation";
import { chainRanges, type ChainLayout } from "@/lib/usChainLayout";

export function UsOptionTChain({
  expirations,
  chain,
  loading,
  onRule,
  located,
  locate,
}: ChainProps & StrikeLocation & { onRule: () => void }) {
  const side = useTerminalStore((s) => s.usChainSide);
  const range = useTerminalStore((s) => s.usChainRange);
  const metrics = useTerminalStore((s) => s.usChainMetrics);
  const patch = useTerminalStore((s) => s.setUsChainLayout);
  const key = chain
    ? ["us", "chain", chain.underlying, chain.expiration, side, range, metrics.join(",")].join("/")
    : "";
  const { element: scroll, restored } = useScrollPlace(key, located == null ? undefined : String(located));
  const resetAtm = useRef(false);
  const [manual, setManual] = useState<ApiUsOptionContractItem | null>(null);
  const atmRow = useRef<HTMLTableRowElement>(null);
  const symbol = useTerminalStore((s) => s.usSelectedSymbol);
  const setActiveView = useTerminalStore((s) => s.setActiveView);
  const usSelectedContract = useTerminalStore((s) => s.usSelectedContract);
  const setUsSelectedContract = useTerminalStore((s) => s.setUsSelectedContract);
  const loadUsLabDraft = useTerminalStore((s) => s.loadUsLabDraft);
  const prefillUsRuleSymbol = useTerminalStore((s) => s.prefillUsRuleSymbol);

  const spotPrice = chain?.spot_price ?? 0;
  const pairs = useMemo(
    () => (chain ? pairChainRows(chain.calls ?? [], chain.puts ?? [], spotPrice) : []),
    [chain, spotPrice]
  );
  const { rows: pairedRows, extended } = useMemo(
    () => locateInChain(pairs, range, located),
    [pairs, range, located]
  );
  const active = chain?.contracts?.find((c) => c.occ_symbol === usSelectedContract?.occ_symbol);
  const reveal = useCallback(() => {
    const area = scroll.current;
    const pane = area?.closest("section");
    if (!area || !pane || !area.clientHeight) return;
    const bounds = pane.getBoundingClientRect();
    const box = area.getBoundingClientRect();
    if (box.bottom > bounds.bottom)
      pane.scrollTop += Math.min(box.bottom - bounds.bottom, Math.max(0, box.top - bounds.top - 100));
  }, [scroll]);
  const center = useCallback(
    (atmOnly = false) => {
      const area = scroll.current;
      if (!area) return;
      area.scrollLeft = side === "both" ? (area.scrollWidth - area.clientWidth) / 2 : 0;
      const target = atmOnly
        ? atmRow.current
        : (area.querySelector<HTMLTableRowElement>("tr[data-located=true]") ??
          area.querySelector<HTMLTableRowElement>("tr[data-selected=true]") ??
          atmRow.current);
      if (target) {
        const offset = target.getBoundingClientRect().top - area.getBoundingClientRect().top;
        const head = area.querySelector("thead")?.offsetHeight ?? 0;
        area.scrollTop += offset - (area.clientHeight + head - target.offsetHeight) / 2;
      }
    },
    [side, scroll]
  );
  // Recenter only on explicit layout changes. Polling should never move the trader's place.
  const filled = pairedRows.length > 0;
  const activeCode = active?.occ_symbol;
  useLayoutEffect(() => {
    if (!activeCode && located == null) return;
    reveal();
    if (activeCode && located == null) center();
  }, [activeCode, located, reveal, center]);
  useLayoutEffect(() => {
    if (!filled) return;
    if (resetAtm.current || located != null) center(resetAtm.current);
    resetAtm.current = false;
  }, [located, filled, center]);
  useLayoutEffect(() => {
    if (!restored.current) center(resetAtm.current);
    const area = scroll.current;
    if (!area || !filled) return;
    let width = area.clientWidth;
    const resize = new ResizeObserver(() => {
      if (area.clientWidth === width) return;
      width = area.clientWidth;
      area.scrollLeft = side === "both" ? (area.scrollWidth - width) / 2 : 0;
    });
    resize.observe(area);
    return () => resize.disconnect();
  }, [key, filled, side, center, scroll, restored]);

  const handleLoadToLab = (c: ApiUsOptionContractItem, assumption?: { entry_price: number; iv: number }) => {
    if (
      !chain ||
      c.underlying !== symbol ||
      c.expiration !== chain.expiration ||
      (daysToExpiry(c.expiration, usToday()) ?? -1) < 0
    )
      return;
    const inputs = assumption ?? contractInputs(c);
    if (!inputs) {
      setManual(c);
      return;
    }
    setManual(null);
    setUsSelectedContract(c);
    loadUsLabDraft({
      reference: assumption ? undefined : labReference(chain),
      draftId: `${assumption ? "manual" : "chain"}-${c.occ_symbol}`,
      underlying: c.underlying,
      strategyName: `${c.underlying} ${c.strike}${c.option_type === "call" ? "C" : "P"} 单腿推演`,
      strategyType: c.option_type === "call" ? "LONG_CALL" : "LONG_PUT",
      legs: [
        {
          underlying: c.underlying,
          occ_symbol: c.occ_symbol,
          option_symbol: c.occ_symbol,
          option_type: c.option_type,
          contract_type: c.contract_type,
          side: "BUY",
          strike: c.strike,
          expiration: c.expiration,
          contracts: 1,
          quantity: 1,
          ...inputs,
        },
      ],
    });
  };

  const order = (type: "call" | "put") =>
    side === "both" && type === "call" ? metrics.slice().reverse() : metrics;
  const renderHeaderSide = (type: "call" | "put") =>
    order(type).map((term, i) => (
      <th key={term} className="px-1.5 py-2 text-right font-medium">
        {i === (type === "call" && side === "both" ? metrics.length - 1 : 0) && (
          <span className={type === "call" ? "mr-1 text-up" : "mr-1 text-down"}>
            <OptionTermTooltip term={type === "call" ? "Call" : "Put"} />
          </span>
        )}
        <OptionTermTooltip term={term} />
      </th>
    ));
  const renderCells = (c: ApiUsOptionContractItem | null, type: "call" | "put") => {
    if (!c)
      return (
        <td colSpan={metrics.length} className="text-center text-ink2">
          —
        </td>
      );
    const mness = spotPrice > 0 && classifyMoneyness(c.strike, spotPrice, type);
    const itmCls = mness === "ITM" ? "bg-optic/10" : "";
    const selected = usSelectedContract?.occ_symbol === c.occ_symbol;
    const volGtOi = c.volume != null && c.open_interest != null && c.volume > c.open_interest;
    const values = {
      Bid: c.bid && c.bid > 0 ? fmtPrice(c.bid) : "—",
      Ask: c.ask && c.ask > 0 ? fmtPrice(c.ask) : "—",
      Mid: c.mid && c.mid > 0 ? fmtPrice(c.mid) : "—",
      Last: c.last && c.last > 0 ? fmtPrice(c.last) : "—",
      Spread: c.ask && c.bid && c.ask >= c.bid && c.bid > 0 ? fmtPrice(c.ask - c.bid) : "—",
      IV: fmtIvPct(c.iv ?? c.implied_volatility),
      Delta: fmtGreek(c.delta, 2),
      Gamma: fmtGreek(c.gamma, 3),
      Theta: fmtGreek(c.theta, 2),
      Vega: fmtGreek(c.vega, 2),
      Vol: fmtIntCount(c.volume),
      OI: fmtIntCount(c.open_interest),
    };

    return order(type).map((metric, i) => (
      <td key={metric} className={(selected ? "bg-optic/20 " : itmCls) + " p-0"}>
        <button
          type="button"
          aria-pressed={selected}
          aria-label={c.occ_symbol + " " + metric + " " + values[metric]}
          title={"选中 " + c.occ_symbol + "，查看明细、盯盘或推演"}
          tabIndex={metric === metrics[0] ? 0 : -1}
          onClick={() => setUsSelectedContract(selected ? null : c)}
          className={
            "font-mono-num min-h-8 w-full px-1.5 text-right max-sm:min-h-10 transition-colors hover:bg-optic/15 focus-visible:bg-optic/20 " +
            (metric === "IV" || (metric === "Vol" && volGtOi)
              ? "text-gold"
              : selected
                ? "font-semibold text-optic"
                : metric === "Bid" || metric === "Ask"
                  ? "text-ink1"
                  : "text-ink2")
          }
        >
          {i === (type === "call" && side === "both" ? metrics.length - 1 : 0) && (
            <span
              className={
                "mr-1 inline-block size-1.5 rounded-full " + (type === "call" ? "bg-up/70" : "bg-down/70")
              }
            />
          )}
          {values[metric]}
        </button>
      </td>
    ));
  };
  return (
    <div className="flex min-h-[260px] flex-[1_0_auto] flex-col overflow-hidden rounded-md border border-hairline bg-panel">
      {manual && chain && manual.underlying === symbol && manual.expiration === chain.expiration && (
        <UsManualAssumptions
          contract={manual}
          onClose={() => setManual(null)}
          onApply={(entry_price, iv) => handleLoadToLab(manual, { entry_price, iv })}
        />
      )}
      <ChainFilters {...{ expirations, chain, loading }} />
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-1 border-b border-hairline bg-rail/50 px-2 py-1 text-xs">
        <div role="group" aria-label="期权方向" className="flex items-center divide-x divide-hairline overflow-hidden rounded-[4px] border border-hairline bg-panel">
          {(["call", "both", "put"] as const).map((mode) => (
            <button
              key={mode}
              type="button"
              aria-pressed={side === mode}
              onClick={() => patch({ usChainSide: mode })}
              className={`h-6 px-2 aria-pressed:bg-subtle aria-pressed:font-semibold ${
                mode === "both" ? "text-ink2 hover:text-ink1 aria-pressed:text-ink1" : mode === "call" ? "text-up" : "text-down"
              }`}
            >
              {mode === "both" ? (
                "双向"
              ) : mode === "call" ? (
                <span>
                  <OptionTermTooltip term="Call" /> <span className="max-sm:hidden">看涨</span>
                </span>
              ) : (
                <span>
                  <OptionTermTooltip term="Put" /> <span className="max-sm:hidden">看跌</span>
                </span>
              )}
            </button>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-1">
          {located != null && (
            <button
              type="button"
              onClick={() => locate(null)}
              aria-label={"取消定位行权价 " + located}
              className="font-mono-num h-7 rounded-md bg-optic/15 px-2 text-optic"
            >
              {extended && "临时展开 · "}
              {located} ×
            </button>
          )}
          {filled && (
            <button
              type="button"
              className="inline-flex h-8 items-center gap-1 rounded-md px-1 text-ink2 hover:text-optic disabled:opacity-50"
              disabled={!(spotPrice > 0)}
              onClick={() => {
                reveal();
                if (located == null) center(true);
                else {
                  resetAtm.current = true;
                  locate(null);
                }
              }}
              title={spotPrice > 0 ? "定位平值合约" : "缺少同一快照的正股价"}
            >
              <Crosshair size={14} />
              <OptionTermTooltip term="ATM" />
            </button>
          )}
          <select
            aria-label="行权价档位"
            className="h-8 rounded-md bg-rail px-1 text-ink2"
            value={range}
            onChange={(e) => {
              locate(null);
              patch({ usChainRange: e.target.value as ChainLayout["usChainRange"] });
            }}
          >
            {Object.entries(chainRanges).map(([k, v]) => (
              <option key={k} value={k}>
                {v}
              </option>
            ))}
          </select>
          <ChainColumns />
        </div>
      </div>
      {filled && !(spotPrice > 0) && (
        <p className="px-3 pb-1 text-xs text-gold">缺少同一快照的正股价，保留全部行权价</p>
      )}
      {active && (
        <ChainSelection
          contract={active}
          onLab={() => handleLoadToLab(active)}
          onClose={() => setUsSelectedContract(null)}
          onRule={() => {
            prefillUsRuleSymbol(active.occ_symbol);
            onRule();
          }}
        />
      )}
      <div
        ref={scroll}
        className="relative h-0 min-h-[136px] flex-[1_0_136px] overflow-auto overscroll-x-contain"
      >
        {loading && pairedRows.length === 0 ? (
          <div className="space-y-1.5 p-3">
            {Array.from({ length: 6 }).map((_, i) => (
              <div key={i} className="pgc-skeleton h-7 w-full" />
            ))}
          </div>
        ) : pairedRows.length === 0 ? (
          <div className="flex min-h-full flex-col items-center justify-center gap-2 px-4 py-5 text-center text-xs">
            <Table2 size={28} strokeWidth={1.5} className="mb-1 text-ink2" />
            <h3 className="text-sm font-semibold">{symbol} 暂无合约报价</h3>
            <p className="text-ink2">
              {expirations.length
                ? "可选择其他到期日，或在沙盘中手动添加合约。"
                : "你仍可在策略沙盘中用假设价格推演盈亏。"}
            </p>
            <button
              type="button"
              onClick={() => setActiveView("us_lab")}
              className="mt-2 inline-flex h-8 items-center gap-2 rounded-md bg-optic/10 px-3 font-semibold text-optic hover:bg-optic/20"
            >
              进入策略沙盘 <ArrowRight size={14} />
            </button>
          </div>
        ) : (
          <table className="w-full border-separate border-spacing-0 whitespace-nowrap text-xs">
            <thead className="sticky top-0 z-10 bg-rail text-xs font-semibold text-ink2">
              <tr>
                {side === "both" && renderHeaderSide("call")}
                <th className="sticky left-0 right-0 z-[1] bg-subtle px-2 py-1 text-center text-ink1">
                  行权价
                </th>
                {renderHeaderSide(side === "call" ? "call" : "put")}
              </tr>
            </thead>
            <tbody className="[&>tr:nth-child(even):not(:hover)]:bg-rail/35">
              {pairedRows.map((row) => (
                <tr
                  key={row.strike}
                  data-located={located === row.strike}
                  data-selected={!!active && active.strike === row.strike}
                  ref={row.isAtm ? atmRow : undefined}
                  className={`transition-colors hover:bg-subtle/50 ${
                    located === row.strike ? "!bg-optic/15" : row.isAtm ? "!bg-gold/10" : ""
                  }`}
                >
                  {side === "both" && renderCells(row.call, "call")}
                  <td
                    className={`font-mono-num sticky left-0 right-0 z-[1] bg-subtle px-2 py-1 text-center font-bold ${
                      located === row.strike ? "text-optic !bg-rail" : row.isAtm ? "text-gold" : "text-ink1"
                    }`}
                  >
                    {row.strike}
                    {row.isAtm && (
                      <span className="ml-1 rounded bg-gold/25 px-1 text-[9px] text-gold">ATM</span>
                    )}
                  </td>
                  {side === "call" ? renderCells(row.call, "call") : renderCells(row.put, "put")}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
