"use client";

import { useScrollPlace } from "@/hooks/useScrollPlace";

import { Search, X } from "lucide-react";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import type {
  SectorLevelKey,
  SectorLifecycleStage,
  SectorTrack,
  SectorResonanceItem,
  SectorResonanceSortKey,
} from "@/lib/sectorResonanceApi";

import { signedFlow, stageName, tone, TRACKS } from "./themeDiscovery";

export type ThemeDimKey = SectorLevelKey;
const dimensions = [
  ["CONCEPT", "实战题材"],
  ["INDUSTRY", "标准行业"],
  ["SUPER", "产业大类"],
] as const;

const SORT_PILLS: Array<{ id: SectorResonanceSortKey; label: string }> = [
  { id: "resonance", label: "综合共振" },
  { id: "pct_1d", label: "当日领涨" },
  { id: "rs_5d", label: "5日超额" },
  { id: "rs_20d", label: "20日超额" },
  { id: "mf_net", label: "资金净流" },
  { id: "intraday", label: "量价异动" },
  { id: "red_ratio", label: "红盘占比" },
  { id: "vol_ratio", label: "成交放量" },
  { id: "amount", label: "成交规模" },
];

export function themeStageBadgeCls(stage?: SectorLifecycleStage): string {
  if (stage === "EMERGING") return "border-gold/45 bg-gold/15 text-gold";
  if (stage === "FERMENTING") return "border-up/45 bg-up/15 text-up";
  if (stage === "CROWDED") return "border-purpleWarn/45 bg-purpleWarn/15 text-purpleWarn";
  return "border-hairline bg-subtle text-ink2";
}

function MiniSparkline({ values }: { values?: number[] }) {
  if (!values || values.length < 2 || !values.every(Number.isFinite)) return null;
  const min = Math.min(...values);
  const max = Math.max(...values);
  const span = Math.max(0.1, max - min);
  const w = 54;
  const h = 20;
  const pts = values
    .map((v, i) => {
      const x = (i / (values.length - 1)) * (w - 4) + 2;
      const y = h - 2 - ((v - min) / span) * (h - 4);
      return `${x.toFixed(1)},${y.toFixed(1)}`;
    })
    .join(" ");
  const up = (values[values.length - 1] ?? 0) >= (values[0] ?? 0);
  return (
    <svg viewBox={`0 0 ${w} ${h}`} className="h-5 w-[54px] shrink-0 overflow-visible" aria-hidden="true">
      <polyline
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinecap="round"
        strokeLinejoin="round"
        points={pts}
        className={up ? "text-up" : "text-down"}
      />
    </svg>
  );
}

interface ThemeSectorSidebarProps {
  track: SectorTrack;
  counts?: Record<SectorTrack, number>;
  fallback: boolean;
  missing?: string;
  onTrack: (track: SectorTrack) => void;
  hasMore: boolean;
  fetchingMore: boolean;
  onMore: () => void;
  dimension: ThemeDimKey;
  sortBy: SectorResonanceSortKey;
  searchQ: string;
  sectors: SectorResonanceItem[];
  selectedCode: string;
  loading: boolean;
  error: boolean;
  onRetry: () => void;
  onChangeDimension: (d: ThemeDimKey) => void;
  onChangeSortBy: (s: SectorResonanceSortKey) => void;
  onChangeSearchQ: (q: string) => void;
  onSelectSector: (code: string) => void;
}

/** Left sector list pane for unified Theme & Industry Master-Detail workspace. */
export function ThemeSectorSidebar({
  track,
  counts,
  fallback,
  missing,
  onTrack,
  hasMore,
  fetchingMore,
  onMore,
  dimension,
  sortBy,
  searchQ,
  sectors,
  selectedCode,
  loading,
  error,
  onRetry,
  onChangeDimension,
  onChangeSortBy,
  onChangeSearchQ,
  onSelectSector,
}: ThemeSectorSidebarProps) {
  const { element } = useScrollPlace(["sectors", dimension, sortBy, searchQ, track].join("/"));
  const filtered = Boolean(searchQ || track !== "all");
  const activeTrack = TRACKS.find((t) => t.id === track);
  const reset = () => {
    onTrack("all");
    onChangeSearchQ("");
  };
  return (
    <aside className="pgc-surface flex h-full w-full flex-col bg-panel">
      <div className="space-y-1.5 border-b border-hairline p-2">
        <div className="flex flex-wrap items-center justify-between gap-x-1 gap-y-2">
          <div
            role="group"
            aria-label="板块分类"
            className="flex flex-1 items-center justify-between rounded-md border border-hairline bg-rail p-0.5 text-xs"
          >
            {dimensions.map(([key, label]) => (
              <button
                type="button"
                key={key}
                aria-pressed={dimension === key}
                className="min-h-8 flex-1 whitespace-nowrap rounded-[4px] px-2 text-ink2 transition-colors hover:text-ink1 aria-pressed:bg-panel aria-pressed:font-semibold aria-pressed:text-optic"
                onClick={() => onChangeDimension(key)}
              >
                {label}
              </button>
            ))}
          </div>
          <select
            aria-label="板块排序"
            value={sortBy}
            onChange={(e) => onChangeSortBy(e.target.value as SectorResonanceSortKey)}
            className="h-9 min-w-0 rounded-md border border-hairline bg-rail px-1 text-xs text-ink1"
          >
            {SORT_PILLS.map((sp) => (
              <option key={sp.id} value={sp.id}>
                {sp.label}
              </option>
            ))}
          </select>
        </div>

        <div className="relative">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink2" />
          <input
            type="text"
            maxLength={64}
            value={searchQ}
            onChange={(e) => onChangeSearchQ(e.target.value)}
            aria-label="搜索板块"
            placeholder="搜索题材或行业"
            className="h-9 w-full rounded-md border border-hairline bg-rail py-1.5 pl-8 pr-9 text-xs text-ink1 placeholder:text-ink2/75 focus:outline-none focus:ring-1 focus:ring-optic"
          />
          {searchQ && (
            <button
              type="button"
              aria-label="清空板块搜索"
              onClick={() => onChangeSearchQ("")}
              className="absolute inset-y-0 right-0 grid w-8 place-items-center text-ink2 hover:text-ink1"
            >
              <X size={14} />
            </button>
          )}
        </div>

        <div className="flex items-center gap-1">
          {TRACKS.slice(0, 3).map(({ id, label, description }) => (
            <button
              key={id}
              type="button"
              aria-pressed={track === id}
              title={description}
              disabled={!loading && !counts && id !== "all"}
              className="flex h-8 flex-1 items-center justify-center gap-1.5 rounded border border-hairline disabled:opacity-50 bg-subtle text-xs text-ink2 hover:text-ink1 aria-pressed:bg-optic/15 aria-pressed:font-semibold aria-pressed:text-optic"
              onClick={() => onTrack(id)}
            >
              {label}
              <span className="font-mono-num text-[11px]">{counts?.[id] ?? "—"}</span>
            </button>
          ))}
        </div>
        <div className="flex gap-1">
          {TRACKS.slice(3).map(({ id, label, description }) => (
            <button
              key={id}
              type="button"
              aria-pressed={track === id}
              title={description}
              disabled={!loading && !counts && id !== "all"}
              className="flex h-8 flex-1 items-center justify-center gap-1 rounded text-xs text-ink2 hover:bg-subtle hover:text-ink1 disabled:opacity-50 aria-pressed:bg-optic/10 aria-pressed:text-optic"
              onClick={() => onTrack(track === id ? "all" : id)}
            >
              {label}
              <span className="font-mono-num text-[11px]">{counts?.[id] ?? "—"}</span>
            </button>
          ))}
        </div>
        <div className="flex items-center justify-between text-[11px] text-ink2">
          <span>
            {!counts && !loading ? "本期暂无分组统计，可搜索板块或切换排序。" : activeTrack?.description}
          </span>
          {filtered && (
            <button type="button" className="shrink-0 text-optic" onClick={reset}>
              重置
            </button>
          )}
        </div>
        {fallback && (
          <p role="status" className="text-xs text-gold">
            暂无题材样本，当前显示标准行业。
          </p>
        )}
      </div>
      <div
        ref={element}
        key={dimension + sortBy + searchQ + track}
        aria-busy={loading}
        className="min-h-0 flex-1 overflow-y-auto"
      >
        {loading && !sectors.length ? (
          <div role="status" className="space-y-2 p-3 text-center text-xs text-ink2">
            <p className="py-3">正在计算板块共振…</p>
            {[1, 2, 3, 4].map((row) => (
              <div key={row} className="pgc-skeleton h-14" />
            ))}
          </div>
        ) : !sectors.length ? (
          <div role="status" className="px-4 py-12 text-center text-xs leading-5 text-ink2">
            {error
              ? "暂时无法读取板块行情"
              : missing
                ? missing
                : searchQ
                  ? "没有匹配的题材或行业"
                  : track === "all"
                    ? "暂无板块行情"
                    : "本期无符合条件的板块，样本不足时暂不判定阶段。"}
            <button
              type="button"
              onClick={error || !filtered ? onRetry : reset}
              className="mx-auto mt-3 block rounded-md bg-optic/10 px-3 py-2 text-optic"
            >
              {error || !filtered ? "重新载入" : "查看全部"}
            </button>
          </div>
        ) : (
          sectors.map((sec, idx) => {
            const active = sec.sector_code === selectedCode;
            const shortHistory = sec.history_count != null && sec.history_count < 21;
            const flow =
              sec.has_mf === false || (sec.has_mf == null && !sec.mf_net_yi) ? undefined : sec.mf_net_yi;
            return (
              <button
                key={sec.sector_code}
                type="button"
                onClick={() => onSelectSector(sec.sector_code)}
                aria-pressed={active}
                className="relative w-full border-b border-hairline px-3 py-2 text-left transition-colors hover:bg-subtle aria-pressed:bg-optic/10"
              >
                {active && <span className="absolute inset-y-2 left-0 w-0.5 bg-optic" />}
                <div className="flex items-center justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-1.5">
                    <span className="font-mono-num w-5 shrink-0 text-[10px] text-ink2">{idx + 1}</span>
                    <span title={sec.sector_name} className="truncate text-[13px] font-semibold text-ink1">
                      {sec.sector_name}
                    </span>
                    <span
                      className={`shrink-0 rounded border px-1 text-[10px] ${themeStageBadgeCls(shortHistory ? undefined : sec.lifecycle_stage)}`}
                    >
                      {stageName(sec)}
                    </span>
                  </div>
                  <MiniSparkline values={sec.sparkline} />
                  <span className={`font-mono-num shrink-0 text-xs font-bold ${tone(sec.avg_pct)}`}>
                    {fmtPct(sec.avg_pct)}
                  </span>
                </div>
                <div className="font-mono-num mt-1.5 flex flex-wrap items-center justify-between gap-1 text-[11px] text-ink2">
                  <span>
                    共振 <b className="text-ink1">{fmtPrice(sec.resonance_score, 0)}</b>
                  </span>
                  <span>
                    主力 <b className={tone(flow)}>{signedFlow(flow)}</b>
                  </span>
                  <span>
                    涨停 <b className="text-ink1">{sec.has_limits === false ? "—" : sec.zt_cnt}</b>
                  </span>
                  <span>红盘 {fmtPct(sec.red_ratio_pct, 0, false)}</span>
                </div>
              </button>
            );
          })
        )}
        {hasMore && (
          <button
            type="button"
            className="font-mono-num w-full py-3 text-xs text-optic"
            disabled={fetchingMore}
            onClick={onMore}
          >
            {error
              ? "载入失败，点此重试"
              : fetchingMore
                ? "正在载入…"
                : `继续载入 · 已显示 ${sectors.length} / ${counts?.[track]}`}
          </button>
        )}
      </div>
    </aside>
  );
}
