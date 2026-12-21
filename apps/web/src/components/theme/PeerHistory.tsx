"use client";

import { useCallback, useMemo, useState } from "react";
import type { ApiPeerHistory, ApiPeerRow } from "@pgc-ai/api-contract";
import { useQuery } from "@tanstack/react-query";
import { fmtPct } from "@/lib/formatters";
import { ApiError, request } from "@/lib/httpClient";
import type { SectorConstituentItem, SectorLevelKey } from "@/lib/sectorResonanceApi";
import { CompareChart } from "./CompareChart";
import { formatTime } from "./decisionFacts";
import { setFilters, withFilters } from "./discoveryRoute";
import { HorizonTabs, type ThemeHorizonKey } from "./HorizonTabs";
import { MinuteStrip } from "./MinuteRotation";
import { tone } from "./themeDiscovery";

type Props = {
  level: SectorLevelKey;
  sector: string;
  day: string;
  stocks: SectorConstituentItem[];
  horizon: ThemeHorizonKey;
  stamp: string;
};
const colors = ["#38BDF8", "#F59E0B", "#C084FC", "#2DD4BF"];
type Mark = "news" | "shift" | "both";

function indicators(points: ApiPeerRow[]) {
  const markers = new Map<string, Mark>();
  for (const row of points) {
    const shifted = Object.values(row.prices).some((p) => p.shifts?.length);
    if (row.bulletins?.length) markers.set(row.label, shifted ? "both" : "news");
    else if (shifted) markers.set(row.label, "shift");
  }
  return markers;
}

function Overlay({ data, stocks, stamp }: Pick<Props, "stocks" | "stamp"> & { data: ApiPeerHistory }) {
  const { intraday, observations } = data;
  const [focus, setFocus] = useState(data.symbols[0]);
  const [day, setDay] = useState("");
  const [changes, setChanges] = useState(false);
  const sorted = useMemo(() => observations.map((r) => r.label), [observations]);
  const stamps = useMemo(
    () =>
      intraday && stamp && !sorted.includes(stamp) && sorted.length ? [...sorted, stamp].sort() : sorted,
    [intraday, stamp, sorted]
  );
  const cursor = intraday ? stamp || sorted.at(-1) : day || sorted.at(-1);
  const active = observations.find((r) => r.label === cursor);
  const move = useCallback(
    (value: string) => {
      if (intraday) setFilters({ at: value });
      else setDay(value);
    },
    [intraday]
  );
  const markers = useMemo(() => indicators(observations), [observations]);
  const partial = observations.some((r) => data.symbols.some((s) => r.prices[s]?.cumulative == null));
  const metric = intraday || changes || partial ? "change" : "cumulative";
  const rows = useMemo(
    () =>
      stocks.map((stock, i) => ({
        name: stock.name,
        code: stock.symbol,
        color: colors[i],
        points: new Map(
          observations.map((r) => [r.label, { pct_chg: r.prices[stock.symbol]?.[metric] ?? null }])
        ),
      })),
    [stocks, observations, metric]
  );
  if (!observations.length)
    return (
      <p role="status" className="p-4 text-xs text-ink2">
        所选个股没有可对照的分时记录。可切换日线周期。
      </p>
    );

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2 text-[11px]">
        {!intraday &&
          (partial ? (
            <p className="text-ink2">区间有缺口，按当日涨跌对照。缺失处留空。</p>
          ) : (
            <div className="flex gap-3" aria-label="个股走势口径" role="group">
              {["区间累计", "当日涨跌"].map((title, i) => (
                <button
                  key={title}
                  type="button"
                  aria-pressed={changes === !!i}
                  className="min-h-8 text-ink2 aria-pressed:font-semibold aria-pressed:text-optic"
                  onClick={() => setChanges(!!i)}
                >
                  {title}
                </button>
              ))}
            </div>
          ))}
        {cursor && (
          <div className="min-w-44 flex-1">
            <MinuteStrip stamps={stamps} cursor={cursor} onMove={move} peers />
          </div>
        )}
      </div>
      <div className="flex flex-wrap gap-2" aria-live="polite">
        {rows.map((r) => {
          const value = r.points.get(cursor ?? "")?.pct_chg;
          return (
            <button
              type="button"
              className="flex min-h-8 items-center gap-2 rounded-subtle bg-panel px-2 text-xs aria-pressed:bg-optic/10"
              key={r.code}
              aria-pressed={focus === r.code}
              onClick={() => setFocus(r.code)}
            >
              <i className="size-2 rounded-full" style={{ background: r.color }} />
              {r.name}
              <span className={"font-mono-num " + (value == null ? "text-ink2" : tone(value))}>
                {value == null ? "缺记录" : fmtPct(value)}
              </span>
            </button>
          );
        })}
      </div>
      <CompareChart
        rows={rows}
        stamps={sorted}
        cursor={cursor ?? ""}
        daily={!intraday}
        selected={focus}
        markers={markers}
        label="同板块个股走势对比"
        onMove={move}
        missing="区间内缺少可对照的有效行情。"
      />
      <div className="text-[11px] leading-5 text-ink2">
        <span className="font-mono-num">{data.trade_date}</span> 固定名单 ·{" "}
        {active?.archived ? "收盘归档" : active ? "按当日资料复算" : "所选时点无记录"}
        {!intraday && <> · {metric === "change" ? "较昨收" : "以首日收盘为基准"}</>}
      </div>
      {!intraday && (
        <div className="space-y-2 text-[11px]">
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span className="text-gold">● 公开消息</span>
            <span className="text-optic">● 核心变化</span>
            {Array.from(markers).map(([t, mark]) => (
              <button
                key={t}
                type="button"
                onClick={() => move(t)}
                className="font-mono-num min-h-8 rounded-subtle px-2 text-ink2 hover:bg-panel aria-pressed:bg-panel aria-pressed:text-ink1"
                aria-label={
                  t + (mark === "news" ? " 公开消息" : mark === "shift" ? " 核心变化" : " 公开消息和核心变化")
                }
                aria-pressed={t === cursor}
              >
                {t.slice(5)} {mark !== "shift" && <span className="text-gold">•</span>}
                {mark !== "news" && <span className="text-optic">•</span>}
              </button>
            ))}
          </div>
          {active && (
            <div aria-live="polite" className="space-y-1 leading-5">
              {rows.map((r) =>
                active.prices[r.code]?.shifts?.length ? (
                  <p key={r.code}>
                    <b className="text-optic">{r.name}</b> · {active.prices[r.code].shifts?.join("，")}
                  </p>
                ) : null
              )}
              {!active.changes_known && <p className="text-ink2">缺少连续两日的同版归档，核心变化待核。</p>}
              {active.changes_known && !rows.some((r) => active.prices[r.code]?.shifts?.length) && (
                <p className="text-ink2">当日可比样本未检出核心进出。</p>
              )}
              {!active.bulletins?.length && (
                <p className="text-ink2">截至当日收盘，所选个股暂无可核对的新增消息。</p>
              )}
              {active.bulletins?.map((story, i) => (
                <article className="rounded-card bg-panel p-2" key={i}>
                  <b className="text-gold">
                    {rows
                      .filter((r) => story.symbols.includes(r.code))
                      .map((r) => r.name)
                      .join("、")}
                  </b>{" "}
                  ·{" "}
                  {story.url ? (
                    <a href={story.url} target="_blank" rel="noreferrer" className="hover:text-optic">
                      {story.title} ↗
                    </a>
                  ) : (
                    story.title
                  )}
                  <p className="text-ink2">
                    {story.source} · 公开 <time className="font-mono-num">{formatTime(story.published)}</time>{" "}
                    · 收录 <time className="font-mono-num">{formatTime(story.first_seen)}</time>
                  </p>
                </article>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export function PeerHistory({ level, sector, day, stocks, horizon, stamp }: Props) {
  const symbols = stocks.map((s) => s.symbol).join(",");
  const data = useQuery({
    queryKey: ["theme", "peer-history", level, sector, day, horizon, symbols],
    queryFn: ({ signal }) =>
      request<ApiPeerHistory>(
        withFilters("/themes/peers", {
          level,
          sector_code: sector,
          trade_date: day,
          symbols,
          window: horizon === "intraday" ? 0 : horizon,
        }),
        { signal }
      ),
    staleTime: 60_000,
    retry: false,
  });
  return (
    <section aria-label="对比走势与事件" className="mb-3 space-y-2 rounded-card bg-subtle/60 p-3">
      <HorizonTabs value={horizon} onChange={(next) => setFilters({ horizon: next })} label="个股对比周期" />
      {data.isPending ? (
        <p className="p-3 text-xs text-ink2">正在对齐交易日和消息时间…</p>
      ) : data.isError || data.data.trade_date !== day || data.data.symbols.join(",") !== symbols ? (
        <button type="button" onClick={() => void data.refetch()} className="min-h-8 text-xs text-optic">
          {data.error instanceof ApiError && data.error.status === 422
            ? data.error.message
            : "暂时无法读取走势，点此重试"}
        </button>
      ) : (
        <Overlay key={horizon + symbols} data={data.data} stocks={stocks} stamp={stamp} />
      )}
    </section>
  );
}
