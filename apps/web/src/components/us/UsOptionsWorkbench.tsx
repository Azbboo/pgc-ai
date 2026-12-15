"use client";

import Link from "next/link";
import styles from "./OptionsDesk.module.css";

import { useSheetField } from "@/hooks/useSheetField";
import { useEffect, useState, type CSSProperties } from "react";
import {
  Bell,
  ChartCandlestick,
  ListFilter,
  PanelLeftClose,
  PanelLeftOpen,
  PanelRightClose,
  PanelRightOpen,
  Radar,
  RefreshCw,
  Sparkles,
} from "lucide-react";
import { SplitResizer } from "@/components/shared/SplitResizer";
import { fmtPct } from "@/lib/formatters";
import { fmtUsd } from "@/lib/usOptionsHelpers";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { OptionTermTooltip } from "./OptionTermTooltip";
import { UsCopilotPane } from "./UsCopilotPane";
import { UsElitePoolPane } from "./UsElitePoolPane";
import { UsFlowQuickTab } from "./UsFlowQuickTab";
import { UsGexProfileChart } from "./UsGexProfileChart";
import { UsMonitorRulesPane } from "./UsMonitorRulesPane";
import { UsOptionTChain } from "./UsOptionTChain";
import { UsUnderlyingKlineChart } from "./UsUnderlyingKlineChart";
import { marketStatus } from "./usMarketState";
import { chainViews } from "@/lib/usChainLayout";
import { ChainFilters } from "./ChainFilters";
import { StructureStudy } from "./StructureStudy";
import { easternStamp } from "./usSession";
import { useUsOptionQuotes } from "./useUsOptionQuotes";

const MOBILE_PANES = [
  { id: "pool", label: "标的", Icon: ListFilter },
  { id: "quotes", label: "期权链", Icon: ChartCandlestick },
  { id: "tools", label: "期权工具", Icon: Sparkles },
] as const;
const PERIODS = [
  { id: "intraday", label: "分时" },
  { id: "day", label: "日K" },
  { id: "week", label: "周K" },
] as const;
const TOOLS = [
  { id: "copilot", label: "副驾驶", Icon: Sparkles },
  { id: "rules", label: "盯盘规则", Icon: Bell },
  { id: "flow", label: "异动快览", Icon: Radar },
] as const;

export function UsOptionsWorkbench() {
  const prefill = useTerminalStore((s) => s.usPrefillRuleSymbol);
  const view = useTerminalStore((s) => s.usChainView);
  const patch = useTerminalStore((s) => s.setUsChainLayout);
  const chart = view === "chart" || view === "balanced";
  const open = useTerminalStore((s) => s.setActiveView);
  const symbol = useTerminalStore((s) => s.usSelectedSymbol);
  const period = useTerminalStore((s) => s.usKlinePeriod);
  const setPeriod = useTerminalStore((s) => s.setUsKlinePeriod);
  const usRightTab = useTerminalStore((s) => s.usRightTab);
  const setUsRightTab = useTerminalStore((s) => s.setUsRightTab);
  const usShowGexOverlay = useTerminalStore((s) => s.usShowGexOverlay);
  const toggleUsGexOverlay = useTerminalStore((s) => s.toggleUsGexOverlay);
  const usUniverse = useTerminalStore((s) => s.usUniverse);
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
  const [mobilePane, setMobilePane] = useSheetField<(typeof MOBILE_PANES)[number]["id"]>(
    "us/options/phone",
    "quotes"
  );

  useEffect(() => {
    if (prefill) setMobilePane("tools");
  }, [prefill, setMobilePane]);
  const {
    universe,
    allowed,
    expirations,
    liveTick,
    quote,
    bundle,
    chain,
    structure,
    mismatch,
    loadingQuote,
    loadingChain,
    refreshing,
    refresh,
  } = useUsOptionQuotes();
  const [pin, setPin] = useState<number | null>(null);
  useEffect(() => {
    setPin(null);
  }, [symbol, chain?.expiration]);
  const located = pin != null && chain?.contracts?.some((c) => c.strike === pin) ? pin : null;
  const locate = (strike: number | null) => setPin(strike === located ? null : strike);
  const unavailable = universe.isError ? "核心池暂时无法读取" : symbol + " 暂未开放期权行情";
  const name = bundle?.name_cn || usUniverse.find((u) => u.symbol === symbol)?.name_cn;
  const empty = allowed && !loadingQuote && !loadingChain && view !== "structure"
    && !bundle?.bars?.length && !chain?.contracts?.length;
  const change = quote?.pct_chg;
  const dividerControl =
    "grid size-7 place-items-center rounded-md text-ink2 hover:bg-subtle hover:text-ink1";

  return (
    <div className="pgc-workspace-frame flex h-[calc(100dvh-100px)] min-h-[380px] w-full flex-col overflow-hidden bg-app md:h-[calc(100dvh-44px)] lg:h-full lg:min-h-0 lg:flex-row lg:gap-[var(--desk-gap)]">
      <div
        role="group"
        aria-label="期权工作台"
        className="flex h-9 shrink-0 gap-1 border-b border-hairline bg-panel px-1 lg:hidden"
      >
        {MOBILE_PANES.map(({ id, label, Icon }) => (
          <button
            key={id}
            type="button"
            onClick={() => setMobilePane(id)}
            aria-pressed={mobilePane === id}
            className="flex flex-1 items-center justify-center gap-1.5 border-b-2 border-transparent text-xs font-medium text-ink2 aria-pressed:border-optic aria-pressed:font-semibold aria-pressed:text-ink1"
          >
            <Icon size={15} />
            {label}
          </button>
        ))}
      </div>
      <div
        style={{ "--pane-w": `${leftPaneWidth}px` } as CSSProperties}
        className={`${mobilePane === "pool" ? "block" : "hidden"} ${leftPaneCollapsed ? "lg:hidden" : "lg:block"} min-h-0 w-full flex-1 lg:h-full lg:w-[var(--pane-w)] lg:max-w-[25%] lg:flex-none`}
      >
        <UsElitePoolPane
          universe={usUniverse}
          loading={universe.isFetching}
          onRetry={() => void universe.refetch()}
          onSelected={() => setMobilePane("quotes")}
          activeStructure={structure}
          activeSpot={quote?.price ?? null}
          activePctChg={change ?? null}
        />
      </div>
      {!leftPaneCollapsed && (
        <SplitResizer
          ariaLabel="拖拽调节标的栏宽度，双击还原默认"
          onDragDelta={(dx) => setLeftPaneWidth(useTerminalStore.getState().leftPaneWidth + dx)}
          onReset={() => {
            resetPaneWidths("left");
            pushToast({ title: "标的栏已还原默认宽度", tone: "info" });
          }}
        />
      )}

      <section
        aria-label="标的行情和期权链"
        className={`${styles.quotes} ${mobilePane === "quotes" ? "flex" : "hidden"} min-h-0 min-w-0 flex-1 flex-col gap-1 overflow-y-auto rounded-md bg-app lg:flex`}
      >
        {!allowed && !universe.isPending ? (
          <div className="flex min-h-60 flex-1 flex-col items-center justify-center gap-3 rounded-md border border-hairline bg-panel text-ink2">
            <p className="text-sm text-ink1">{unavailable}</p>
            {universe.isError ? (
              <button onClick={() => void universe.refetch()} className="desk-button">
                重新读取
              </button>
            ) : (
              <Link
                href={"/us/stocks?zone=directory&us=" + encodeURIComponent(symbol)}
                className="desk-button"
              >
                核对证券目录
              </Link>
            )}
            <button
              className="desk-button !text-optic"
              onClick={() => {
                if (leftPaneCollapsed) toggleLeftPane();
                setMobilePane("pool");
              }}
            >
              从核心池选择标的
            </button>
          </div>
        ) : (
          <>
            <div className="shrink-0 rounded-md border border-hairline bg-panel">
              <div
                className={
                  styles.identity + " flex min-h-10 shrink-0 flex-wrap items-center gap-x-3 gap-y-1 border-b border-hairline px-2.5 py-1"
                }
              >
                <button
                  type="button"
                  onClick={toggleLeftPane}
                  aria-expanded={!leftPaneCollapsed}
                  title={leftPaneCollapsed ? "展开标的栏" : "收起标的栏"}
                  className={`${dividerControl} max-lg:hidden`}
                >
                  {leftPaneCollapsed ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
                </button>
                <h1 className="flex items-baseline gap-2">
                  <button
                    type="button"
                    onClick={() => open("us_stocks")}
                    title="查看正股行情"
                    className="font-mono-num text-lg font-bold hover:text-optic"
                  >
                    {symbol}
                  </button>
                  <span className={styles.company + " max-w-40 truncate text-xs text-ink2"}>{name}</span>
                </h1>
                {quote && (
                  <div className="font-mono-num flex items-baseline gap-2">
                    <b className="text-lg">{fmtUsd(quote.price)}</b>
                    {change != null && (
                      <span
                        className={`text-sm ${change > 0 ? "text-up" : change < 0 ? "text-down" : "text-ink2"}`}
                      >
                        {fmtPct(change)}
                      </span>
                    )}
                  </div>
                )}
                <span
                  className={`${styles.stamp} font-mono-num text-xs ${!quote ? "text-ink2" : quote.is_delayed === false ? "text-optic" : "text-gold"}`}
                >
                  {loadingQuote && !quote ? "读取行情…" : marketStatus(quote)}{" "}
                  {easternStamp(quote?.timestamp_et) || quote?.trade_date}
                </span>
                <div className={styles.tools + " ml-auto flex items-center gap-1"}>
                  {symbol && (
                    <Link
                      href={"/us/review?account=actual&symbol=" + encodeURIComponent(symbol)}
                      className="inline-flex h-8 items-center rounded-md px-2 text-xs text-optic hover:bg-optic/10"
                    >
                      个人成交
                    </Link>
                  )}
                  <button
                    type="button"
                    disabled={refreshing}
                    onClick={refresh}
                    className={dividerControl}
                    title="刷新行情和期权链"
                  >
                    <RefreshCw size={15} className={refreshing ? "animate-spin" : ""} />
                  </button>
                  <button
                    type="button"
                    onClick={toggleRightPane}
                    aria-expanded={!rightPaneCollapsed}
                    title={rightPaneCollapsed ? "展开副驾驶" : "收起副驾驶"}
                    className={`${dividerControl} max-lg:hidden`}
                  >
                    {rightPaneCollapsed ? <PanelRightOpen size={16} /> : <PanelRightClose size={16} />}
                  </button>
                </div>
              </div>

              <div
                className={
                  styles.settings +
                  " flex shrink-0 flex-wrap items-center gap-x-3 gap-y-1 bg-rail/50 px-2 py-1 text-xs"
                }
              >
                <div className="flex rounded-[5px] border border-hairline bg-rail p-0.5" role="group" aria-label="期权布局">
                  {(Object.keys(chainViews) as (keyof typeof chainViews)[]).map((key) => (
                    <button
                      key={key}
                      type="button"
                      onClick={() => patch({ usChainView: key })}
                      aria-pressed={view === key}
                      className="h-7 rounded-[3px] px-2.5 text-ink2 hover:text-ink1 aria-pressed:bg-panel aria-pressed:text-optic"
                    >
                      {chainViews[key]}
                    </button>
                  ))}
                </div>
                {chart && (
                  <>
                    <div className="flex gap-1" role="group" aria-label="行情周期">
                      {PERIODS.map((p) => (
                        <button
                          key={p.id}
                          type="button"
                          onClick={() => setPeriod(p.id)}
                          aria-pressed={period === p.id}
                          className="h-7 rounded-md px-2.5 font-medium text-ink2 hover:bg-subtle aria-pressed:bg-optic/15 aria-pressed:text-optic"
                        >
                          {p.label}
                        </button>
                      ))}
                    </div>
                    <button
                      type="button"
                      onClick={toggleUsGexOverlay}
                      aria-pressed={usShowGexOverlay}
                      className="flex h-7 items-center gap-2 pl-1 text-ink2 hover:text-ink1"
                    >
                      <span className="flex gap-1">
                        <OptionTermTooltip term="GEX" />
                        标线
                      </span>
                      <span
                        className={`flex h-4 w-7 items-center rounded-full px-0.5 ${usShowGexOverlay ? "justify-end bg-optic" : "bg-ink2/40"}`}
                      >
                        <span className="size-3 rounded-full bg-panel" />
                      </span>
                    </button>
                    {structure?.has_walls && (
                      <div
                        className="font-mono-num ml-auto flex flex-wrap gap-x-2"
                        role="group"
                        aria-label="定位结构价位"
                      >
                        {(
                          [
                            ["Call", "看涨墙", structure.call_wall, "text-up"],
                            ["Put", "看跌墙", structure.put_wall, "text-down"],
                            ["Max Pain", "最大痛点", structure.max_pain, "text-gold"],
                          ] as const
                        ).map(([term, name, price, color]) =>
                          price && price > 0 && Number.isFinite(price) ? (
                            <span key={term} className={color}>
                              <OptionTermTooltip term={term} />
                              {term !== "Max Pain" && " 墙"}
                              <button
                                type="button"
                                title="在图表与合约表中定位"
                                aria-label={"定位" + name + " " + price}
                                aria-pressed={located === price}
                                onClick={() => locate(price)}
                                className="ml-0.5 h-6 rounded-md px-1 hover:bg-subtle aria-pressed:bg-optic/15 aria-pressed:text-optic"
                              >
                                {price}
                              </button>
                            </span>
                          ) : null
                        )}
                      </div>
                    )}
                  </>
                )}
              </div>
              {mismatch && view !== "structure" && (
                <p className="px-3 pb-1.5 text-xs text-gold">快照已更新，刷新后核对墙位</p>
              )}
              {view === "chart" && <ChainFilters {...{ chain, expirations, loading: loadingChain }} />}
            </div>
            {empty && (
              <div className="grid min-h-64 flex-1 place-items-center p-3">
                <section
                  aria-label="行情指引"
                  className="w-full max-w-md rounded-[var(--card-radius)] border border-hairline bg-panel px-5 py-7 text-center shadow-sm"
                >
                  <p className="font-mono-num text-sm font-semibold text-optic">{symbol} {name}</p>
                  <h2 className="mt-2 text-base font-semibold text-ink1">暂未取得标的走势与期权报价</h2>
                  <p className="mx-auto mt-2 max-w-xs text-xs leading-5 text-ink2">
                    可在策略沙盘中设置假设价格和波动率，推演盈亏与 Greeks 风险指标。
                  </p>
                  <div className="mt-5 flex flex-wrap items-center justify-center gap-2">
                    <button
                      type="button"
                      onClick={() => open("us_lab")}
                      className="rounded-[var(--subtle-radius)] bg-optic px-3 py-2 text-xs font-semibold text-[var(--control-ink)]"
                    >
                      进入策略沙盘 →
                    </button>
                    <Link href={"/us/stocks?zone=directory&us=" + encodeURIComponent(symbol)}
                      className="desk-button border border-line-strong !text-ink1">
                      核对证券目录
                    </Link>
                  </div>
                  <button type="button" className="desk-button mt-2" disabled={refreshing} onClick={refresh}>
                    <RefreshCw size={13} className={refreshing ? "animate-spin" : ""} /> 重试
                  </button>
                </section>
              </div>
            )}
            {!empty && chart && (
              <div
                className={[
                  styles.plot,
                  view === "chart" ? "min-h-[220px] flex-1" : styles.balanced,
                  structure?.has_gex ? styles.withProfile : "",
                ].join(" ")}
              >
                <div className="min-h-0 min-w-0 overflow-hidden rounded-md border border-hairline bg-panel">
                  <UsUnderlyingKlineChart
                    area="options"
                    located={located}
                    symbol={symbol}
                    period={period}
                    bars={bundle?.bars ?? []}
                    structure={structure}
                    showGexOverlay={usShowGexOverlay}
                    liveTick={liveTick}
                    loading={loadingQuote}
                    unavailableReason={bundle?.unavailable_reason}
                  />
                </div>
                {structure?.has_gex && (
                  <div
                    className={
                      styles.profile + " min-h-0 min-w-0 overflow-hidden rounded-md border border-hairline bg-panel"
                    }
                  >
                    <UsGexProfileChart key={symbol + chain?.expiration} {...{ structure, located, locate }} />
                  </div>
                )}
              </div>
            )}
            {view === "structure" && (
              <StructureStudy
                {...{
                  chain,
                  expirations,
                  loading: loadingChain,
                  structure,
                  mismatch,
                  refresh,
                  located,
                  locate,
                }}
              />
            )}
            {!empty && (view === "chain" || view === "balanced") && (
              <UsOptionTChain
                {...{ located, locate }}
                expirations={expirations}
                chain={chain}
                loading={loadingChain}
                onRule={() => setMobilePane("tools")}
              />
            )}
          </>
        )}
      </section>

      {!rightPaneCollapsed && (
        <SplitResizer
          ariaLabel="拖拽调节副驾驶宽度，双击还原默认"
          onDragDelta={(dx) => setRightPaneWidth(useTerminalStore.getState().rightPaneWidth - dx)}
          onReset={() => {
            resetPaneWidths("right");
            pushToast({ title: "副驾驶已还原默认宽度", tone: "info" });
          }}
        />
      )}
      <aside
        style={{ "--pane-w": `${rightPaneWidth}px` } as CSSProperties}
        className={`${mobilePane === "tools" ? "flex" : "hidden"} ${rightPaneCollapsed ? "lg:hidden" : "lg:flex"} min-h-0 w-full flex-1 flex-col overflow-hidden rounded-md border border-hairline bg-panel lg:h-full lg:w-[var(--pane-w)] lg:max-w-[32%] lg:flex-none`}
      >
        <div
          role="group"
          aria-label="期权工具"
          className="grid h-9 shrink-0 grid-cols-3 gap-1 border-b border-hairline bg-rail/60 px-1 text-xs"
        >
          {TOOLS.map(({ id, label, Icon }) => (
            <button
              key={id}
              type="button"
              onClick={() => setUsRightTab(id)}
              aria-pressed={usRightTab === id}
              className="flex items-center justify-center gap-1.5 border-b-2 border-transparent font-medium text-ink2 hover:text-ink1 aria-pressed:border-optic aria-pressed:font-semibold aria-pressed:text-ink1"
            >
              <Icon size={15} />
              {label}
            </button>
          ))}
        </div>
        <div className="min-h-0 flex-1 overflow-hidden">
          {!allowed && (
            <p className="p-5 text-xs text-ink2">{universe.isPending ? "正在核对核心池…" : unavailable}</p>
          )}
          {allowed && usRightTab === "copilot" && <UsCopilotPane key={symbol} underlying={symbol} status={loadingQuote && !quote ? "读取行情…" : marketStatus(quote)} />}
          {allowed && usRightTab === "rules" && <UsMonitorRulesPane underlying={symbol} />}
          {allowed && usRightTab === "flow" && <UsFlowQuickTab key={symbol} underlying={symbol} />}
        </div>
      </aside>
    </div>
  );
}
