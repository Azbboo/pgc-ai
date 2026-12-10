"use client";

import { useEffect, useState, type CSSProperties } from "react";
import { PanelLeftClose, PanelLeftOpen, PanelRightClose, PanelRightOpen } from "lucide-react";
import type {
  ApiUsExpirationItem,
  ApiUsGexStructureResponse,
  ApiUsOptionChainResponse,
  ApiUsQuoteBundleResponse,
} from "@pgc-ai/api-contract";
import { SplitResizer } from "@/components/shared/SplitResizer";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { usApi } from "@/lib/usApi";
import { fmtUsd } from "@/lib/usOptionsHelpers";
import {
  useRealtimeTickStore,
  useTerminalStore,
  type UsKlinePeriod,
  type UsRightTab,
} from "@/stores/useTerminalStore";
import { OptionTermTooltip } from "./OptionTermTooltip";
import { UsCopilotPane } from "./UsCopilotPane";
import { UsElitePoolPane } from "./UsElitePoolPane";
import { UsFlowQuickTab } from "./UsFlowQuickTab";
import { UsGexProfileChart } from "./UsGexProfileChart";
import { UsMonitorRulesPane } from "./UsMonitorRulesPane";
import { UsOptionTChain } from "./UsOptionTChain";
import { UsUnderlyingKlineChart } from "./UsUnderlyingKlineChart";

export function UsOptionsWorkbench() {
  const usSelectedSymbol = useTerminalStore((s) => s.usSelectedSymbol);
  const usSelectedExpiration = useTerminalStore((s) => s.usSelectedExpiration);
  const setUsSelectedExpiration = useTerminalStore((s) => s.setUsSelectedExpiration);
  const usKlinePeriod = useTerminalStore((s) => s.usKlinePeriod);
  const setUsKlinePeriod = useTerminalStore((s) => s.setUsKlinePeriod);
  const usRightTab = useTerminalStore((s) => s.usRightTab);
  const setUsRightTab = useTerminalStore((s) => s.setUsRightTab);
  const usShowGexOverlay = useTerminalStore((s) => s.usShowGexOverlay);
  const toggleUsGexOverlay = useTerminalStore((s) => s.toggleUsGexOverlay);
  const usUniverse = useTerminalStore((s) => s.usUniverse);
  const setUsUniverse = useTerminalStore((s) => s.setUsUniverse);
  const leftPaneCollapsed = useTerminalStore((s) => s.leftPaneCollapsed);
  const rightPaneCollapsed = useTerminalStore((s) => s.rightPaneCollapsed);
  const toggleLeftPane = useTerminalStore((s) => s.toggleLeftPane);
  const toggleRightPane = useTerminalStore((s) => s.toggleRightPane);
  const leftPaneWidth = useTerminalStore((s) => s.leftPaneWidth);
  const rightPaneWidth = useTerminalStore((s) => s.rightPaneWidth);
  const setLeftPaneWidth = useTerminalStore((s) => s.setLeftPaneWidth);
  const setRightPaneWidth = useTerminalStore((s) => s.setRightPaneWidth);
  const resetPaneWidths = useTerminalStore((s) => s.resetPaneWidths);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const liveTick = useRealtimeTickStore((s) => s.usTicks[usSelectedSymbol.toUpperCase()]);

  const [loadingUniverse, setLoadingUniverse] = useState(false);
  const [quoteBundle, setQuoteBundle] = useState<ApiUsQuoteBundleResponse | null>(null);
  const [expirations, setExpirations] = useState<ApiUsExpirationItem[]>([]);
  const [trackedSymbol, setTrackedSymbol] = useState<string>(usSelectedSymbol);
  const [expReadyFor, setExpReadyFor] = useState<string | null>(null);
  const [chain, setChain] = useState<ApiUsOptionChainResponse | null>(null);
  const [structure, setStructure] = useState<ApiUsGexStructureResponse | null>(null);
  const [loadingChain, setLoadingChain] = useState(false);

  if (trackedSymbol !== usSelectedSymbol) {
    setTrackedSymbol(usSelectedSymbol);
    setExpReadyFor(null);
  }

  useEffect(() => {
    let alive = true;
    setLoadingUniverse(true);
    usApi
      .universe()
      .then((items) => {
        if (alive) setUsUniverse(items);
      })
      .catch(() => {})
      .finally(() => {
        if (alive) setLoadingUniverse(false);
      });
    return () => {
      alive = false;
    };
  }, [setUsUniverse]);

  useEffect(() => {
    let alive = true;
    usApi
      .quote(usSelectedSymbol, usKlinePeriod, 120)
      .then((res) => {
        if (alive) setQuoteBundle(res);
      })
      .catch(() => {
        if (alive) setQuoteBundle(null);
      });
    return () => {
      alive = false;
    };
  }, [usSelectedSymbol, usKlinePeriod]);

  useEffect(() => {
    let alive = true;
    setExpReadyFor((prev) => (prev === usSelectedSymbol ? null : prev));
    usApi
      .expirations(usSelectedSymbol)
      .then((res) => {
        if (!alive) return;
        const list = res.expirations ?? [];
        setExpirations(list);
        const curExpiration = useTerminalStore.getState().usSelectedExpiration;
        if (list.length > 0 && !curExpiration) {
          setUsSelectedExpiration(list[0].expiration);
        }
        setExpReadyFor(usSelectedSymbol);
      })
      .catch(() => {
        if (!alive) return;
        setExpirations([]);
        setExpReadyFor(usSelectedSymbol);
      });
    return () => {
      alive = false;
    };
  }, [usSelectedSymbol, setUsSelectedExpiration]);

  const chainReady = Boolean(usSelectedExpiration) || expReadyFor === usSelectedSymbol;

  useEffect(() => {
    if (!chainReady) return;
    let alive = true;
    setLoadingChain(true);
    Promise.all([
      usApi.chain(usSelectedSymbol, usSelectedExpiration),
      usApi.structure(usSelectedSymbol, usSelectedExpiration),
    ])
      .then(([chainRes, structRes]) => {
        if (!alive) return;
        setChain(chainRes);
        setStructure(structRes);
      })
      .catch(() => {
        if (!alive) return;
        setChain(null);
        setStructure(null);
      })
      .finally(() => {
        if (alive) setLoadingChain(false);
      });
    return () => {
      alive = false;
    };
  }, [usSelectedSymbol, usSelectedExpiration, chainReady]);

  const quoteUnavailable =
    !liveTick && (quoteBundle?.source_mode === "unavailable" || (quoteBundle?.price ?? 0) <= 0);
  const activeSpot = quoteUnavailable
    ? null
    : (liveTick?.price ?? quoteBundle?.price ?? structure?.spot_price ?? null);
  const activePct = quoteUnavailable ? null : (liveTick?.pct_chg ?? quoteBundle?.pct_chg ?? null);
  const isDelayed = liveTick?.is_delayed ?? quoteBundle?.is_delayed ?? chain?.is_delayed ?? true;
  const delayMins = liveTick?.delay_minutes ?? quoteBundle?.delay_minutes ?? chain?.delay_minutes ?? 15;

  return (
    <div className="flex min-h-[calc(100vh-44px)] w-full flex-col lg:h-full lg:min-h-0 lg:flex-row lg:overflow-hidden">
      {!leftPaneCollapsed && (
        <>
          <div
            style={{ "--pane-w": `${leftPaneWidth}px` } as CSSProperties}
            className="w-full shrink-0 lg:h-full lg:w-[var(--pane-w)]"
          >
            <UsElitePoolPane
              universe={usUniverse}
              loading={loadingUniverse}
              activeStructure={structure}
              activeSpot={activeSpot}
              activePctChg={activePct}
            />
          </div>
          <SplitResizer
            ariaLabel="拖拽调节美股精锐池宽度，双击还原默认"
            onDragDelta={(dx) => setLeftPaneWidth(useTerminalStore.getState().leftPaneWidth + dx)}
            onReset={() => {
              resetPaneWidths("left");
              pushToast({ title: "左侧美股标定栏宽已还原默认", tone: "info" });
            }}
          />
        </>
      )}

      {/* Center Column: Quote Strip + Simultaneous K-Line & GEX Profile + T-Shaped Chain */}
      <section className="flex min-h-0 min-w-0 flex-1 flex-col gap-2 overflow-hidden bg-app p-2">
        {/* Compact Quote & Structure Legend Strip */}
        <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 rounded-lg border border-hairline bg-panel px-3 py-1.5 text-xs">
          <div className="flex flex-wrap items-center gap-2.5">
            <span className="font-mono-num text-sm font-extrabold text-ink1">
              {usSelectedSymbol}
            </span>
            <span className="text-[11px] text-ink2">{quoteBundle?.name_cn || "美股标的"}</span>
            <span className="font-mono-num text-sm font-bold text-ink1">
              {activeSpot !== null ? fmtUsd(activeSpot) : "--"}
            </span>
            <span
              className={`font-mono-num text-xs font-bold ${
                (activePct ?? 0) >= 0 ? "text-up" : "text-down"
              }`}
            >
              {activePct !== null ? fmtPct(activePct) : "--"}
            </span>
            <span
              className={`rounded border px-1.5 py-0.5 text-[10px] font-medium ${
                quoteUnavailable
                  ? "border-hairline bg-subtle text-ink2"
                  : isDelayed
                    ? "border-gold/45 bg-gold/10 text-gold"
                    : "border-optic/45 bg-optic/10 text-optic"
              }`}
            >
              {quoteUnavailable ? "行情未启用" : isDelayed ? `${delayMins}分钟延迟行情` : "实时行情"}
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-[10.5px]">
            {/* Period Switcher */}
            <div className="flex items-center gap-0.5 rounded-md border border-hairline bg-subtle p-0.5">
              {(
                [
                  { id: "intraday", label: "分时" },
                  { id: "day", label: "日K" },
                  { id: "week", label: "周K" },
                ] as Array<{ id: UsKlinePeriod; label: string }>
              ).map((p) => (
                <button
                  key={p.id}
                  type="button"
                  onClick={() => setUsKlinePeriod(p.id)}
                  className={`rounded px-2 py-0.5 font-medium ${
                    usKlinePeriod === p.id
                      ? "bg-panel font-semibold text-ink1 shadow-sm"
                      : "text-ink2 hover:text-ink1"
                  }`}
                >
                  {p.label}
                </button>
              ))}
            </div>

            {/* GEX Wall Overlay Toggle & Key Levels */}
            <button
              type="button"
              onClick={toggleUsGexOverlay}
              className={`rounded border px-2 py-0.5 font-semibold transition-colors ${
                usShowGexOverlay
                  ? "border-optic/60 bg-optic/15 text-optic"
                  : "border-hairline bg-subtle text-ink2"
              }`}
            >
              <OptionTermTooltip term="GEX" /> 标线
            </button>

            {structure && (
              <div className="font-mono-num hidden items-center gap-2 text-[10.5px] xl:flex">
                <span className="text-up">Call墙 {fmtPrice(structure.call_wall, 1)}</span>
                <span className="text-down">Put墙 {fmtPrice(structure.put_wall, 1)}</span>
                <span className="text-gold">
                  <OptionTermTooltip term="Max Pain" /> {fmtPrice(structure.max_pain, 1)}
                </span>
              </div>
            )}

            {/* Sidebar Expand/Collapse Controls (prevents trapped collapsed panes) */}
            <div className="hidden items-center gap-1 lg:flex">
              <button
                type="button"
                onClick={toggleLeftPane}
                title={leftPaneCollapsed ? "展开左侧核心标的池" : "收起左侧核心标的池"}
                className={`rounded border px-1.5 py-0.5 transition-colors ${
                  leftPaneCollapsed
                    ? "border-optic/60 bg-optic/15 text-optic"
                    : "border-hairline bg-subtle text-ink2 hover:text-ink1"
                }`}
              >
                {leftPaneCollapsed ? <PanelLeftOpen className="h-3.5 w-3.5" /> : <PanelLeftClose className="h-3.5 w-3.5" />}
              </button>
              <button
                type="button"
                onClick={toggleRightPane}
                title={rightPaneCollapsed ? "展开右侧副驾驶与期权规则栏" : "收起右侧副驾驶与期权规则栏"}
                className={`rounded border px-1.5 py-0.5 transition-colors ${
                  rightPaneCollapsed
                    ? "border-optic/60 bg-optic/15 text-optic"
                    : "border-hairline bg-subtle text-ink2 hover:text-ink1"
                }`}
              >
                {rightPaneCollapsed ? <PanelRightOpen className="h-3.5 w-3.5" /> : <PanelRightClose className="h-3.5 w-3.5" />}
              </button>
            </div>
          </div>
        </div>

        {/* Simultaneous K-Line Canvas + D3 GEX Profile SVG */}
        <div className="grid shrink-0 grid-cols-1 gap-2 lg:h-[29vh] lg:min-h-[190px] lg:max-h-[250px] lg:grid-cols-12">
          <div className="h-[210px] min-h-0 lg:col-span-8 lg:h-full">
            <UsUnderlyingKlineChart
              symbol={usSelectedSymbol}
              period={usKlinePeriod}
              bars={quoteBundle?.bars ?? []}
              structure={structure}
              showGexOverlay={usShowGexOverlay}
              liveTick={liveTick}
              unavailableReason={quoteBundle?.unavailable_reason}
            />
          </div>
          <div className="h-[185px] min-h-0 lg:col-span-4 lg:h-full">
            <UsGexProfileChart structure={structure} />
          </div>
        </div>

        {/* T-Shaped Option Chain */}
        <UsOptionTChain
          expirations={expirations}
          chain={chain}
          loading={loadingChain}
        />
      </section>

      {!rightPaneCollapsed && (
        <>
          <SplitResizer
            ariaLabel="拖拽调节右侧副驾驶栏宽度，双击还原默认"
            onDragDelta={(dx) => setRightPaneWidth(useTerminalStore.getState().rightPaneWidth - dx)}
            onReset={() => {
              resetPaneWidths("right");
              pushToast({ title: "右侧期权副驾驶栏宽已还原默认", tone: "info" });
            }}
          />
          <aside
            style={{ "--pane-w": `${rightPaneWidth}px` } as CSSProperties}
            className="flex w-full shrink-0 flex-col border-l border-hairline bg-rail lg:h-full lg:w-[var(--pane-w)] lg:overflow-hidden"
          >
            <div className="grid shrink-0 grid-cols-3 border-b border-hairline bg-panel text-[11px]">
              {(
                [
                  { id: "copilot", label: "AI 副驾驶" },
                  { id: "rules", label: "期权规则" },
                  { id: "flow", label: "异动快览" },
                ] as Array<{ id: UsRightTab; label: string }>
              ).map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setUsRightTab(tab.id)}
                  className={`-mb-px border-b-2 py-2 text-center font-semibold transition-colors ${
                    usRightTab === tab.id
                      ? "border-b-optic text-optic"
                      : "border-b-transparent text-ink2 hover:text-ink1"
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            <div className="min-h-0 flex-1 overflow-hidden">
              {usRightTab === "copilot" && <UsCopilotPane underlying={usSelectedSymbol} />}
              {usRightTab === "rules" && <UsMonitorRulesPane underlying={usSelectedSymbol} />}
              {usRightTab === "flow" && <UsFlowQuickTab underlying={usSelectedSymbol} />}
            </div>
          </aside>
        </>
      )}
    </div>
  );
}
