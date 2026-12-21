"use client";

import { useUsDay } from "./useUsDay";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { validTicker } from "@/lib/routes";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { useSheetField } from "@/hooks/useSheetField";
import { useScrollPlace } from "@/hooks/useScrollPlace";
import { ArrowLeft, ListFilter, Radar, RefreshCw, RotateCcw } from "lucide-react";
import { usApi } from "@/lib/usApi";
import {
  mergeAndFilterFlowEvents,
  parseIntegerDteInput,
  type UsFlowFilterState,
  type UsFlowSentimentFilter,
  type UsFlowTagFilter,
} from "@/lib/usLabHelpers";
import { useRealtimeTickStore, useTerminalStore } from "@/stores/useTerminalStore";
import { flowStatus } from "./flowStatus";
import { useQuoteClock } from "./useQuoteClock";
import { UsFlowFilterBar } from "./UsFlowFilterBar";

import { FlowBoard } from "./FlowBoard";

export function UsFlowRadarView() {
  const now = useQuoteClock();
  const today = useUsDay();
  const [expanded, setExpanded] = useState(false);
  const setUsUniverse = useTerminalStore((s) => s.setUsUniverse);
  const search = useSearchParams();
  const selected = search.get("us")?.trim().toUpperCase();

  const wsFlowEvents = useRealtimeTickStore((s) => s.usFlowEvents);

  const [saved, remember] = useSheetField("us/flow/underlying", "ALL");
  const underlying = validTicker(selected, "US") ? selected : saved;
  function setUnderlying(symbol: string) {
    remember(symbol);
    const url = new URL(window.location.href);
    if (symbol === "ALL") url.searchParams.delete("us");
    else url.searchParams.set("us", symbol);
    window.history.replaceState(null, "", url.pathname + url.search);
  }
  const [minPremium, setMinPremium] = useSheetField("us/flow/minPremium", 0);
  const [sentiment, setSentiment] = useSheetField<UsFlowSentimentFilter>("us/flow/sentiment", "ALL");
  const [minDteInput, setMinDteInput] = useSheetField("us/flow/minDteInput", "");
  const [maxDteInput, setMaxDteInput] = useSheetField("us/flow/maxDteInput", "");
  const [volGtOiOnly, setVolGtOiOnly] = useSheetField("us/flow/volGtOiOnly", false);
  const [flowTag, setFlowTag] = useSheetField<UsFlowTagFilter>("us/flow/flowTag", "ALL");

  const universe = useQuery({ queryKey: ["us", "universe"], queryFn: () => usApi.universe() });
  const symbols = useMemo(
    () => (universe.data ?? []).filter((u) => u.enabled !== false).map((u) => u.symbol),
    [universe.data]
  );
  const blocked = underlying !== "ALL" && !symbols.includes(underlying);
  useEffect(() => {
    if (universe.data) setUsUniverse(universe.data);
  }, [universe.data, setUsUniverse]);

  const parsedMinDte = parseIntegerDteInput(minDteInput);
  const parsedMaxDte = parseIntegerDteInput(maxDteInput);

  const invalidRange =
    [minDteInput, maxDteInput].some((d) => d !== "" && (!Number.isInteger(Number(d)) || Number(d) < 0)) ||
    (parsedMinDte !== null && parsedMaxDte !== null && parsedMinDte > parsedMaxDte);
  const params = {
    underlying: underlying === "ALL" ? undefined : underlying,
    min_premium: minPremium > 0 ? minPremium : undefined,
    sentiment: sentiment === "ALL" ? undefined : sentiment,
    min_dte: parsedMinDte ?? undefined,
    max_dte: parsedMaxDte ?? undefined,
    vol_gt_oi_only: volGtOiOnly || undefined,
    limit: 120,
  };
  const flow = useQuery({
    queryKey: ["us", "flow", params],
    queryFn: () => usApi.flow(params),
    enabled: !invalidRange && !blocked,
  });

  const reset = () => {
    setUnderlying("ALL");
    setMinPremium(0);
    setSentiment("ALL");
    setMinDteInput("");
    setMaxDteInput("");
    setVolGtOiOnly(false);
    setFlowTag("ALL");
  };
  const filtered = Boolean(
    underlying !== "ALL" ||
      minPremium ||
      sentiment !== "ALL" ||
      minDteInput ||
      maxDteInput ||
      volGtOiOnly ||
      flowTag !== "ALL"
  );

  const filterState: UsFlowFilterState = useMemo(
    () => ({
      underlying,
      minPremium,
      sentiment,
      minDte: parsedMinDte !== null && Number.isFinite(parsedMinDte) ? parsedMinDte : null,
      maxDte: parsedMaxDte !== null && Number.isFinite(parsedMaxDte) ? parsedMaxDte : null,
      volGtOiOnly,
      flowTag,
    }),
    [underlying, minPremium, sentiment, parsedMinDte, parsedMaxDte, volGtOiOnly, flowTag]
  );

  const events = useMemo(
    () =>
      invalidRange || blocked
        ? []
        : mergeAndFilterFlowEvents(wsFlowEvents, flow.data?.events ?? [], filterState).filter((event) =>
            symbols.includes(event.underlying)
          ),
    [wsFlowEvents, flow.data, filterState, invalidRange, blocked, symbols]
  );

  const universeSymbols = blocked ? [underlying, ...symbols] : symbols;

  const noFeed = universe.isError || flow.isError || flow.data?.source_mode === "unavailable";
  const status = blocked
    ? universe.isPending
      ? "核对核心池…"
      : universe.isError
        ? "核心池读取失败"
        : underlying + " 暂未开放异动行情"
    : noFeed && !events.length
      ? "异动行情待补"
      : flowStatus(events, now);
  const activeFilters = [
    underlying !== "ALL",
    minPremium > 0,
    sentiment !== "ALL",
    minDteInput || maxDteInput,
    volGtOiOnly,
    flowTag !== "ALL",
  ].filter(Boolean).length;
  const canReset = invalidRange || filtered;
  const { element: scroll } = useScrollPlace("us/flow/filter");
  const scope = [underlying, minPremium, sentiment, minDteInput, maxDteInput, volGtOiOnly, flowTag].join("/");

  return (
    <div
      ref={scroll}
      className="pgc-workspace-frame flex h-[calc(100dvh-100px)] flex-col gap-1 overflow-auto bg-app text-xs md:h-[calc(100dvh-44px)] lg:h-full"
    >
      <div className="flex min-h-10 shrink-0 flex-wrap items-center justify-between gap-2 rounded-card border border-hairline bg-panel px-2.5 py-1">
        <div className="flex flex-wrap items-center gap-2.5">
          <Radar size={18} className="hidden text-optic sm:block" />
          <h1 className="sr-only">期权异动雷达</h1>
          {!invalidRange && (
            <span role="status" className="font-mono-num text-ink2">
              {!blocked && flow.isPending && !events.length ? "读取中…" : status}
            </span>
          )}
        </div>
        <div className="flex items-center gap-1">
          <button
            type="button"
            className="inline-flex min-h-9 items-center gap-1 rounded-subtle border border-hairline bg-rail px-2 text-ink2 aria-expanded:bg-optic/15 aria-expanded:text-optic md:hidden"
            aria-controls="flow-filters"
            aria-expanded={expanded}
            aria-label="筛选异动"
            onClick={() => setExpanded(!expanded)}
          >
            <ListFilter size={15} />
            {expanded ? "收起" : underlying === "ALL" ? "筛选" : underlying}
            {activeFilters > 0 && <b className="font-mono-num text-optic">{activeFilters}</b>}
          </button>
          <button
            type="button"
            aria-label="刷新"
            disabled={flow.isFetching || invalidRange || universe.isFetching}
            onClick={() => void (blocked || universe.isError ? universe.refetch() : flow.refetch())}
            className="inline-flex h-9 min-w-9 items-center justify-center gap-1.5 rounded-subtle border border-hairline bg-rail px-2 hover:text-optic disabled:opacity-50"
          >
            <RefreshCw size={14} className={flow.isFetching ? "animate-spin" : ""} />
            <span className="hidden sm:inline">刷新</span>
          </button>
          <Link
            href={underlying === "ALL" || blocked ? "/us/options" : "/us/options?us=" + underlying}
            className="hidden h-8 items-center gap-1.5 rounded-subtle px-2 text-ink2 sm:inline-flex hover:bg-subtle hover:text-ink1"
          >
            <ArrowLeft size={14} /> 期权看盘
          </Link>
        </div>
      </div>

      <div id="flow-filters" className={expanded ? "shrink-0" : "hidden shrink-0 md:block"}>
        <UsFlowFilterBar
          underlying={underlying}
          setUnderlying={setUnderlying}
          universeSymbols={universeSymbols}
          minPremium={minPremium}
          setMinPremium={setMinPremium}
          sentiment={sentiment}
          setSentiment={setSentiment}
          minDteInput={minDteInput}
          setMinDteInput={setMinDteInput}
          maxDteInput={maxDteInput}
          setMaxDteInput={setMaxDteInput}
          volGtOiOnly={volGtOiOnly}
          setVolGtOiOnly={setVolGtOiOnly}
          reset={reset}
          filtered={filtered}
          flowTag={flowTag}
          setFlowTag={setFlowTag}
        />
      </div>

      <div className="min-h-[310px] flex-1 overflow-auto">
        {(universe.isPending || (flow.isPending && !blocked)) && !invalidRange && events.length === 0 ? (
          <div className="space-y-2 p-3">
            {Array.from({ length: 8 }).map((_, i) => (
              <div key={i} className="pgc-skeleton h-8 w-full" />
            ))}
          </div>
        ) : events.length === 0 ? (
          <div className="flex h-full min-h-[280px] rounded-card border border-hairline bg-panel flex-col items-center justify-center px-6 py-8 text-center">
            <div className="grid size-24 place-items-center rounded-full border border-optic/10 bg-optic/5 text-optic">
              <div className="grid size-16 place-items-center rounded-full border border-optic/15 bg-optic/5">
                <Radar size={36} strokeWidth={1.4} />
              </div>
            </div>
            <h2 role="status" className="mt-5 text-base font-semibold">
              {invalidRange
                ? "请检查剩余天数"
                : blocked
                  ? status
                  : noFeed
                    ? "暂无实时异动行情"
                    : filtered
                      ? "没有符合条件的异动"
                      : "暂无期权异动"}
            </h2>
            <p className="mt-2 max-w-xs text-[13px] leading-relaxed text-ink2">
              {invalidRange
                ? "天数须为非负整数，最小值不能超过最大值。"
                : blocked
                  ? "请选择其他核心标的或清空筛选。"
                  : noFeed
                    ? "当前无法读取美股期权异动，请稍后刷新。"
                    : filtered
                      ? "试试放宽权利金门槛或扩大到期范围。"
                      : "出现符合条件的异动后会在这里列出。"}
            </p>
            <button
              type="button"
              onClick={canReset ? reset : () => void (universe.isError ? universe.refetch() : flow.refetch())}
              className="mt-5 inline-flex h-9 items-center gap-2 rounded-subtle bg-optic/10 px-4 font-semibold text-optic hover:bg-optic/20"
            >
              {canReset ? (
                <>
                  <RotateCcw size={14} /> 清空筛选
                </>
              ) : (
                <>
                  <RefreshCw size={14} /> 重新载入
                </>
              )}
            </button>
          </div>
        ) : (
          <FlowBoard scope={scope} rows={events} today={today} />
        )}
      </div>
    </div>
  );
}
