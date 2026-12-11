"use client";

import { Search } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type {
  SectorLifecycleStage,
  SectorResonanceItem,
  SectorResonanceSortKey,
} from "@/lib/sectorResonanceApi";

export type ThemeDimKey = "CONCEPT" | "INDUSTRY";

const SORT_PILLS: Array<{ id: SectorResonanceSortKey; label: string }> = [
  { id: "resonance", label: "综合共振" },
  { id: "pct_1d", label: "今日领涨" },
  { id: "rs_5d", label: "5日趋势" },
  { id: "rs_20d", label: "20日主线" },
  { id: "mf_net", label: "资金净流" },
  { id: "intraday", label: "盘中异动" },
];

export function themeStageBadgeCls(stage?: SectorLifecycleStage): string {
  if (stage === "EMERGING") return "border-gold/45 bg-gold/15 text-gold";
  if (stage === "FERMENTING") return "border-up/45 bg-up/15 text-up";
  if (stage === "CROWDED") return "border-purpleWarn/45 bg-purpleWarn/15 text-purpleWarn";
  return "border-hairline bg-subtle text-ink2";
}

export function fmtYiSigned(v: number | undefined): string {
  const n = Number(v ?? 0);
  if (!Number.isFinite(n) || Math.abs(n) < 0.005) return "0.0亿";
  return `${n > 0 ? "+" : ""}${n.toFixed(1)}亿`;
}

function MiniSparkline({ values }: { values?: number[] }) {
  if (!values || values.length < 2) return null;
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
  dimension: ThemeDimKey;
  sortBy: SectorResonanceSortKey;
  searchQ: string;
  sectors: SectorResonanceItem[];
  selectedCode: string;
  loading: boolean;
  onChangeDimension: (d: ThemeDimKey) => void;
  onChangeSortBy: (s: SectorResonanceSortKey) => void;
  onChangeSearchQ: (q: string) => void;
  onSelectSector: (code: string) => void;
}

/** Left sector list pane for unified Theme & Industry Master-Detail workspace. */
export function ThemeSectorSidebar({
  dimension,
  sortBy,
  searchQ,
  sectors,
  selectedCode,
  loading,
  onChangeDimension,
  onChangeSortBy,
  onChangeSearchQ,
  onSelectSector,
}: ThemeSectorSidebarProps) {
  return (
    <aside className="flex w-full shrink-0 flex-col border-b border-hairline bg-rail/40 lg:h-full lg:w-[348px] lg:border-b-0 lg:border-r">
      <div className="space-y-2 border-b border-hairline p-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="inline-flex rounded-lg border border-hairline bg-subtle p-0.5 text-[11px]">
            <button
              type="button"
              onClick={() => onChangeDimension("CONCEPT")}
              className={`rounded-md px-2.5 py-1 font-semibold transition-colors ${
                dimension === "CONCEPT" ? "bg-panel text-ink1 shadow-sm" : "text-ink2 hover:text-ink1"
              }`}
            >
              实战题材
            </button>
            <button
              type="button"
              onClick={() => onChangeDimension("INDUSTRY")}
              className={`rounded-md px-2.5 py-1 font-semibold transition-colors ${
                dimension === "INDUSTRY" ? "bg-panel text-ink1 shadow-sm" : "text-ink2 hover:text-ink1"
              }`}
            >
              标准行业
            </button>
          </div>
          <span className="font-mono-num text-[10.5px] text-ink2">共 {sectors.length} 个</span>
        </div>

        <div className="relative">
          <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-ink2" />
          <input
            type="text"
            value={searchQ}
            onChange={(e) => onChangeSearchQ(e.target.value)}
            placeholder="搜索题材或细分行业..."
            className="w-full rounded-md border border-hairline bg-panel py-1.5 pl-8 pr-2.5 text-[11.5px] text-ink1 placeholder:text-ink2/60 focus:border-optic focus:outline-none"
          />
        </div>

        <div className="flex flex-wrap gap-1">
          {SORT_PILLS.map((sp) => (
            <button
              key={sp.id}
              type="button"
              onClick={() => onChangeSortBy(sp.id)}
              className={`rounded-md border px-2 py-0.5 text-[10.5px] transition-colors ${
                sortBy === sp.id
                  ? "border-optic/60 bg-optic/15 font-semibold text-optic"
                  : "border-hairline bg-subtle text-ink2 hover:text-ink1"
              }`}
            >
              {sp.label}
            </button>
          ))}
        </div>
      </div>

      <div className="max-h-[340px] flex-1 space-y-1.5 overflow-y-auto p-2 lg:max-h-none">
        {loading && sectors.length === 0 ? (
          <div className="py-12 text-center text-xs text-ink2">正在聚合全市场题材与资金流向...</div>
        ) : sectors.length === 0 ? (
          <div className="py-12 text-center text-xs text-ink2">未找到匹配的题材或行业</div>
        ) : (
          sectors.map((sec, idx) => {
            const active = sec.sector_code === selectedCode;
            return (
              <button
                key={sec.sector_code}
                type="button"
                onClick={() => onSelectSector(sec.sector_code)}
                className={`w-full rounded-xl border p-2.5 text-left transition-all ${
                  active
                    ? "border-optic bg-panel shadow-sm"
                    : "border-hairline/70 bg-panel/50 hover:border-optic/40 hover:bg-panel"
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-1.5">
                    <span className="font-mono-num w-4 shrink-0 text-[10px] text-ink2">{idx + 1}</span>
                    <span className="truncate text-xs font-bold text-ink1">{sec.sector_name}</span>
                    <span className={`shrink-0 rounded border px-1 py-0.2 text-[9px] font-semibold ${themeStageBadgeCls(sec.lifecycle_stage)}`}>
                      {sec.lifecycle_label}
                    </span>
                  </div>
                  <MiniSparkline values={sec.sparkline} />
                  <span className={`font-mono-num shrink-0 text-xs font-bold ${sec.avg_pct >= 0 ? "text-up" : "text-down"}`}>
                    {fmtPct(sec.avg_pct)}
                  </span>
                </div>

                <div className="font-mono-num mt-1.5 flex items-center justify-between text-[10px] text-ink2">
                  <span>
                    5日 <b className={sec.rs_5d_pct >= 0 ? "text-up" : "text-down"}>{fmtPct(sec.rs_5d_pct)}</b>
                  </span>
                  <span>
                    主力 <b className={sec.mf_net_yi >= 0 ? "text-up" : "text-down"}>{fmtYiSigned(sec.mf_net_yi)}</b>
                  </span>
                  <span>
                    涨停 <b className="text-up">{sec.zt_cnt}</b>
                  </span>
                  <span>红盘 {sec.red_ratio_pct.toFixed(0)}%</span>
                </div>
              </button>
            );
          })
        )}
      </div>
    </aside>
  );
}
