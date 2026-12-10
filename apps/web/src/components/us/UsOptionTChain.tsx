"use client";

import { useMemo } from "react";
import type {
  ApiUsExpirationItem,
  ApiUsOptionChainResponse,
  ApiUsOptionContractItem,
} from "@pgc-ai/api-contract";
import { fmtPrice } from "@/lib/formatters";
import {
  classifyMoneyness,
  fmtGreek,
  fmtIntCount,
  fmtIvPct,
  pairChainRows,
} from "@/lib/usOptionsHelpers";
import { useTerminalStore, type UsCycleFilter } from "@/stores/useTerminalStore";
import { OptionTermTooltip } from "./OptionTermTooltip";

interface UsOptionTChainProps {
  expirations: ApiUsExpirationItem[];
  chain: ApiUsOptionChainResponse | null;
  loading: boolean;
}

export function UsOptionTChain({ expirations, chain, loading }: UsOptionTChainProps) {
  const usSelectedExpiration = useTerminalStore((s) => s.usSelectedExpiration);
  const setUsSelectedExpiration = useTerminalStore((s) => s.setUsSelectedExpiration);
  const usCycleFilter = useTerminalStore((s) => s.usCycleFilter);
  const setUsCycleFilter = useTerminalStore((s) => s.setUsCycleFilter);
  const usSelectedContract = useTerminalStore((s) => s.usSelectedContract);
  const setUsSelectedContract = useTerminalStore((s) => s.setUsSelectedContract);
  const loadUsLabDraft = useTerminalStore((s) => s.loadUsLabDraft);
  const prefillUsRuleSymbol = useTerminalStore((s) => s.prefillUsRuleSymbol);

  const { filteredExps, cycleFallbackNotice } = useMemo(() => {
    if (usCycleFilter === "ALL") return { filteredExps: expirations, cycleFallbackNotice: null as string | null };
    const matched = expirations.filter((e) => {
      if (usCycleFilter === "0DTE") return Boolean(e.is_0dte || e.cycle_type === "0DTE");
      if (usCycleFilter === "WEEKLY") return Boolean(e.is_weekly || e.cycle_type === "WEEKLY");
      if (usCycleFilter === "MONTHLY") return Boolean(e.is_monthly || e.cycle_type === "MONTHLY");
      return true;
    });
    if (matched.length > 0) {
      return { filteredExps: matched, cycleFallbackNotice: null as string | null };
    }
    const labelMap: Record<UsCycleFilter, string> = {
      ALL: "全部",
      "0DTE": "当日到期(0DTE)",
      WEEKLY: "周度",
      MONTHLY: "月度",
    };
    return {
      filteredExps: expirations,
      cycleFallbackNotice: `该标的暂无${labelMap[usCycleFilter]}合约，已展示最近全部到期日`,
    };
  }, [expirations, usCycleFilter]);

  const spotPrice = chain?.spot_price ?? 0;
  const pairedRows = useMemo(
    () => pairChainRows(chain?.calls ?? [], chain?.puts ?? [], spotPrice),
    [chain?.calls, chain?.puts, spotPrice]
  );

  const handleLoadToLab = (c: ApiUsOptionContractItem) => {
    setUsSelectedContract(c);
    loadUsLabDraft({
      draftId: `chain-${c.occ_symbol}`,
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
          entry_price: c.mid && c.mid > 0 ? c.mid : c.ask || c.last || 1,
          iv: c.iv ?? c.implied_volatility ?? 0.35,
        },
      ],
    });
  };

  const renderHeaderSide = (side: "call" | "put") => (
    <>
      <th className="px-1.5 py-1 text-right"><OptionTermTooltip term="Bid" /></th>
      <th className="px-1.5 py-1 text-right"><OptionTermTooltip term="Ask" /></th>
      <th className="hidden px-1.5 py-1 text-right xl:table-cell"><OptionTermTooltip term="Mid" /></th>
      <th className="px-1.5 py-1 text-right"><OptionTermTooltip term="IV" /></th>
      <th className="px-1.5 py-1 text-right"><OptionTermTooltip term="Delta" /></th>
      <th className="hidden px-1.5 py-1 text-right 2xl:table-cell"><OptionTermTooltip term="Gamma" /></th>
      <th className="hidden px-1.5 py-1 text-right 2xl:table-cell"><OptionTermTooltip term="Theta" /></th>
      <th className="hidden px-1.5 py-1 text-right 2xl:table-cell"><OptionTermTooltip term="Vega" /></th>
      <th className="px-1.5 py-1 text-right"><OptionTermTooltip term="Vol" /></th>
      <th className="px-1.5 py-1 text-right"><OptionTermTooltip term="OI" /></th>
      <th className="px-1.5 py-1 text-center">{side === "call" ? "Call操作" : "Put操作"}</th>
    </>
  );

  const renderCells = (c: ApiUsOptionContractItem | null, side: "call" | "put") => {
    if (!c) {
      return (
        <>
          <td colSpan={7} className="px-2 py-1.5 text-center text-ink2/40">--</td>
          <td className="hidden xl:table-cell" />
          <td className="hidden 2xl:table-cell" />
          <td className="hidden 2xl:table-cell" />
          <td className="hidden 2xl:table-cell" />
        </>
      );
    }
    const mness = classifyMoneyness(c.strike, spotPrice, side);
    const itmCls = mness === "ITM" ? "bg-optic/8" : "";
    const selected = usSelectedContract?.occ_symbol === c.occ_symbol;
    const volGtOi = (c.volume ?? 0) > (c.open_interest ?? 0) && (c.volume ?? 0) > 0;
    const ivVal = c.iv ?? c.implied_volatility;

    return (
      <>
        <td className={`font-mono-num px-1.5 py-1 text-right ${itmCls} ${selected ? "font-bold text-optic" : "text-ink1"}`}>
          {fmtPrice(c.bid)}
        </td>
        <td className={`font-mono-num px-1.5 py-1 text-right ${itmCls} text-ink1`}>{fmtPrice(c.ask)}</td>
        <td className={`font-mono-num hidden px-1.5 py-1 text-right xl:table-cell ${itmCls} text-ink2`}>{fmtPrice(c.mid)}</td>
        <td className={`font-mono-num px-1.5 py-1 text-right ${itmCls} text-gold`}>{fmtIvPct(ivVal)}</td>
        <td className={`font-mono-num px-1.5 py-1 text-right ${itmCls} text-ink2`}>{fmtGreek(c.delta, 2)}</td>
        <td className={`font-mono-num hidden px-1.5 py-1 text-right 2xl:table-cell ${itmCls} text-ink2`}>{fmtGreek(c.gamma, 3)}</td>
        <td className={`font-mono-num hidden px-1.5 py-1 text-right 2xl:table-cell ${itmCls} text-ink2`}>{fmtGreek(c.theta, 2)}</td>
        <td className={`font-mono-num hidden px-1.5 py-1 text-right 2xl:table-cell ${itmCls} text-ink2`}>{fmtGreek(c.vega, 2)}</td>
        <td className={`font-mono-num px-1.5 py-1 text-right ${itmCls} ${volGtOi ? "font-bold text-gold" : "text-ink1"}`}>
          {fmtIntCount(c.volume)}
        </td>
        <td className={`font-mono-num px-1.5 py-1 text-right ${itmCls} text-ink2`}>{fmtIntCount(c.open_interest)}</td>
        <td className={`px-1 py-1 text-center ${itmCls}`}>
          <div className="inline-flex items-center gap-1">
            <button
              type="button"
              onClick={() => handleLoadToLab(c)}
              title={`将 ${c.occ_symbol} 载入盈亏沙盘`}
              className="rounded border border-optic/40 bg-optic/10 px-1.5 py-0.5 text-[10px] font-medium text-optic hover:bg-optic hover:text-slate-950"
            >
              沙盘
            </button>
            <button
              type="button"
              onClick={() => {
                setUsSelectedContract(c);
                prefillUsRuleSymbol(c.occ_symbol);
              }}
              title={`为 ${c.occ_symbol} 创建盯盘规则`}
              className="rounded border border-hairline bg-subtle px-1.5 py-0.5 text-[10px] text-ink2 hover:border-gold/50 hover:text-gold"
            >
              盯盘
            </button>
          </div>
        </td>
      </>
    );
  };

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden rounded-lg border border-hairline bg-panel">
      {/* Cycle Tabs & Expiration Date Pills */}
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-hairline bg-rail px-2.5 py-1.5 text-[11px]">
        {cycleFallbackNotice && (
          <div className="w-full rounded border border-gold/35 bg-gold/10 px-2 py-0.5 text-[10.5px] text-gold">
            {cycleFallbackNotice}
          </div>
        )}
        <div className="flex flex-wrap items-center gap-1">
          {(
            [
              { id: "ALL", label: "全部到期" },
              { id: "0DTE", label: "0DTE" },
              { id: "WEEKLY", label: "周度" },
              { id: "MONTHLY", label: "月度" },
            ] as Array<{ id: UsCycleFilter; label: string }>
          ).map((tab) => (
            <button
              key={tab.id}
              type="button"
              onClick={() => {
                setUsCycleFilter(tab.id);
                if (tab.id !== "ALL") {
                  const first = expirations.find((e) =>
                    tab.id === "0DTE"
                      ? Boolean(e.is_0dte || e.cycle_type === "0DTE")
                      : tab.id === "WEEKLY"
                      ? Boolean(e.is_weekly || e.cycle_type === "WEEKLY")
                      : Boolean(e.is_monthly || e.cycle_type === "MONTHLY")
                  );
                  if (first) setUsSelectedExpiration(first.expiration);
                }
              }}
              className={`rounded px-2 py-0.5 font-semibold transition-colors ${
                usCycleFilter === tab.id
                  ? "bg-optic/15 text-optic"
                  : "text-ink2 hover:bg-subtle hover:text-ink1"
              }`}
            >
              {tab.label}
            </button>
          ))}

          <span className="mx-1 h-3.5 w-px bg-hairline" />

          <div className="flex max-w-[440px] items-center gap-1 overflow-x-auto [scrollbar-width:none]">
            {filteredExps.map((exp) => {
              const active = (usSelectedExpiration || chain?.expiration) === exp.expiration;
              return (
                <button
                  key={exp.expiration}
                  type="button"
                  onClick={() => setUsSelectedExpiration(exp.expiration)}
                  className={`font-mono-num shrink-0 rounded border px-1.5 py-0.5 text-[10px] transition-colors ${
                    active
                      ? "border-gold/60 bg-gold/15 font-bold text-gold"
                      : "border-hairline bg-subtle/70 text-ink2 hover:text-ink1"
                  }`}
                >
                  {exp.expiration} ({exp.dte}d)
                </button>
              );
            })}
          </div>
        </div>

        <div className="flex items-center gap-2 text-[10px] text-ink2">
          <span className="hidden sm:inline">
            <OptionTermTooltip term="ITM" /> / <OptionTermTooltip term="ATM" /> / <OptionTermTooltip term="OTM" />
          </span>
          <span
            className={`rounded border px-1.5 py-0.5 ${
              chain?.is_delayed
                ? "border-gold/40 bg-gold/10 text-gold"
                : "border-optic/40 bg-optic/10 text-optic"
            }`}
          >
            {chain?.is_delayed ? `${chain.delay_minutes || 15}分钟延迟行情` : "实时行情"}
          </span>
        </div>
      </div>

      {/* T-Shaped Chain Table */}
      <div className="min-h-0 flex-1 overflow-auto">
        {loading && pairedRows.length === 0 ? (
          <div className="space-y-1.5 p-3">
            {Array.from({ length: 6 }).map((_, i) => (
              <div key={i} className="pgc-skeleton h-7 w-full" />
            ))}
          </div>
        ) : pairedRows.length === 0 ? (
          <div className="flex h-full items-center justify-center text-xs text-ink2">
            当前到期日暂无可用期权链报价
          </div>
        ) : (
          <table className="w-full border-collapse text-[11px]">
            <thead className="sticky top-0 z-10 border-b border-hairline bg-rail text-[10px] font-semibold text-ink2">
              <tr>
                {renderHeaderSide("call")}
                <th className="border-x border-hairline bg-subtle/80 px-2 py-1 text-center text-ink1">
                  行权价
                </th>
                {renderHeaderSide("put")}
              </tr>
            </thead>
            <tbody className="divide-y divide-hairline/60">
              {pairedRows.map((row) => (
                <tr
                  key={row.strike}
                  className={`transition-colors hover:bg-subtle/50 ${
                    row.isAtm ? "bg-gold/10" : ""
                  }`}
                >
                  {renderCells(row.call, "call")}
                  <td
                    className={`font-mono-num border-x border-hairline px-2 py-1 text-center font-bold ${
                      row.isAtm ? "bg-gold/20 text-gold" : "bg-subtle/50 text-ink1"
                    }`}
                  >
                    {row.strike.toFixed(row.strike % 1 === 0 ? 0 : 2)}
                    {row.isAtm && (
                      <span className="ml-1 rounded bg-gold/25 px-1 text-[9px] text-gold">ATM</span>
                    )}
                  </td>
                  {renderCells(row.put, "put")}
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
