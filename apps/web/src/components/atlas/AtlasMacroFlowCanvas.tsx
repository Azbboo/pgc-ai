"use client";

import { motion } from "motion/react";
import { ArrowRight, Flame, Layers, Sparkles } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type { AnatomyActiveTrack, AtlasColorMode, ColorScheme } from "@/types/terminal";
import { computePartHeatStyle } from "./atlasHeatmap";

interface AtlasMacroFlowCanvasProps {
  track: AnatomyActiveTrack;
  selectedPartId: string | null;
  hoverPartId: string | null;
  colorMode: AtlasColorMode;
  colorScheme: ColorScheme;
  isDark: boolean;
  onSelectPart: (partId: string) => void;
  onHoverPart: (partId: string | null) => void;
}

/**
 * Interactive 3-Tier Macro Causal Transmission Flat Graph (for non-physical policy/liquidity cycles).
 * Maps Trigger Source -> First-Order Pricing Mechanism -> Heat-Colored A-Share Beneficiary Branches.
 */
export function AtlasMacroFlowCanvas({
  track,
  selectedPartId,
  hoverPartId,
  colorMode,
  colorScheme,
  isDark,
  onSelectPart,
  onHoverPart,
}: AtlasMacroFlowCanvasProps) {
  return (
    <div
      className={`relative flex h-full w-full flex-col overflow-auto rounded-xl border border-hairline p-4 ${
        isDark
          ? "bg-[radial-gradient(ellipse_at_left,#16243D_0%,#09111E_75%)]"
          : "bg-[radial-gradient(ellipse_at_left,#FFFFFF_0%,#EDF2F8_80%)]"
      }`}
    >
      {/* Top 3-Stage Column Legend */}
      <div className="mb-3 grid grid-cols-[minmax(190px,0.9fr)_minmax(180px,0.85fr)_minmax(260px,1.35fr)] gap-4 px-1 text-[11px] font-bold text-ink2">
        <span className="flex items-center gap-1.5 text-ink1">
          <Sparkles className="h-3.5 w-3.5 text-gold" />
          1. 核心宏观驱动源
        </span>
        <span className="flex items-center gap-1.5 text-ink1">
          <ArrowRight className="h-3.5 w-3.5 text-optic" />
          2. 定价与传导机制
        </span>
        <span className="flex items-center gap-1.5 text-ink1">
          <Layers className="h-3.5 w-3.5 text-up" />
          3. A 股细分落点（热力着色 · 点击右侧看标的）
        </span>
      </div>

      {/* Main 3-Column Causal Transmission Layout */}
      <div className="grid min-h-0 flex-1 grid-cols-1 items-center gap-4 lg:grid-cols-[minmax(190px,0.9fr)_minmax(440px,2.2fr)]">
        {/* LEFT: Macro Trigger Root Card */}
        <motion.div
          initial={{ opacity: 0, x: -12 }}
          animate={{ opacity: 1, x: 0 }}
          transition={{ type: "spring", stiffness: 260, damping: 24 }}
          className="panel-card flex flex-col justify-between rounded-2xl border-l-4 border-l-gold p-4 shadow-lg"
        >
          <div>
            <span className="inline-flex items-center gap-1 rounded-full border border-gold/45 bg-gold/15 px-2 py-0.5 text-[10px] font-bold text-gold">
              <Flame className="h-3 w-3" />
              宏观传导源头
            </span>
            <h3 className="mt-2.5 text-lg font-extrabold tracking-tight text-ink1">
              {track.causal_root || track.name}
            </h3>
            <p className="mt-1.5 text-[11px] leading-relaxed text-ink2">
              {track.causal_root_sub || track.subtitle}
            </p>
          </div>

          <div className="font-mono-num mt-4 grid grid-cols-2 gap-2">
            <div className="rounded-lg border border-hairline bg-subtle/70 px-2.5 py-2">
              <div className="text-[9.5px] text-ink2">赛道今日均值</div>
              <div className={`mt-0.5 text-sm font-extrabold ${track.pct_chg >= 0 ? "text-up" : "text-down"}`}>
                {fmtPct(track.pct_chg)}
              </div>
            </div>
            <div className="rounded-lg border border-hairline bg-subtle/70 px-2.5 py-2">
              <div className="text-[9.5px] text-ink2">近 5 日累计</div>
              <div className={`mt-0.5 text-sm font-extrabold ${track.cum_5d_pct >= 0 ? "text-up" : "text-down"}`}>
                {fmtPct(track.cum_5d_pct)}
              </div>
            </div>
            <div className="rounded-lg border border-hairline bg-subtle/70 px-2.5 py-2">
              <div className="text-[9.5px] text-ink2">近 20 日累计</div>
              <div className={`mt-0.5 text-xs font-bold ${track.cum_20d_pct >= 0 ? "text-up" : "text-down"}`}>
                {fmtPct(track.cum_20d_pct)}
              </div>
            </div>
            <div className="rounded-lg border border-hairline bg-subtle/70 px-2.5 py-2">
              <div className="text-[9.5px] text-ink2">核心成分池</div>
              <div className="mt-0.5 text-xs font-bold text-optic">{track.stock_count} 只</div>
            </div>
          </div>

          <div className="mt-4 rounded-lg border border-hairline bg-rail/80 px-2.5 py-2 text-[10.5px] text-ink2">
            {track.unit_cost_ref}
          </div>
        </motion.div>

        {/* RIGHT: 5 Animated Causal Transmission Rows (Mechanism Bridge -> Heat-Colored Beneficiary Card) */}
        <div className="space-y-2.5">
          {track.parts.map((part, idx) => {
            const st = computePartHeatStyle(part, colorMode, colorScheme, isDark);
            const isSel = selectedPartId === part.part_id;
            const isHov = hoverPartId === part.part_id;
            const focus = isSel || isHov;

            return (
              <motion.button
                key={part.part_id}
                type="button"
                initial={{ opacity: 0, y: 8 }}
                animate={{ opacity: focus ? 1 : st.opacityDim, y: 0 }}
                transition={{ delay: idx * 0.04, type: "spring", stiffness: 280, damping: 24 }}
                whileHover={{ x: 4 }}
                onMouseEnter={() => onHoverPart(part.part_id)}
                onMouseLeave={() => onHoverPart(null)}
                onClick={() => onSelectPart(part.part_id)}
                style={{
                  borderColor: focus ? st.hex : undefined,
                  boxShadow: focus ? `0 0 0 1px ${st.hex}55, 0 8px 24px -10px ${st.hex}66` : undefined,
                }}
                className="panel-card grid w-full grid-cols-[minmax(150px,0.8fr)_24px_minmax(220px,1.35fr)] items-center gap-2 rounded-xl border p-2.5 text-left transition-colors"
              >
                {/* Stage 2: Pricing / Transmission Bridge */}
                <div className="min-w-0 rounded-lg border border-hairline bg-subtle/75 px-2.5 py-2">
                  <div className="text-[9.5px] font-semibold text-ink2">{part.tier_label}</div>
                  <div className="mt-0.5 truncate text-[11.5px] font-bold text-ink1">
                    {part.causal_bridge || part.barrier_tag}
                  </div>
                  <div className="mt-0.5 truncate text-[10px] text-ink2">
                    ➔ {part.causal_effect || part.stage_label}
                  </div>
                </div>

                {/* Animated Directional Beam */}
                <div className="flex items-center justify-center">
                  <div
                    style={{ backgroundColor: st.hex }}
                    className="flex h-6 w-6 items-center justify-center rounded-full text-white shadow-sm"
                  >
                    <ArrowRight className="h-3.5 w-3.5" />
                  </div>
                </div>

                {/* Stage 3: Heat-Colored Beneficiary Sector Card */}
                <div
                  style={{ borderLeftColor: st.hex }}
                  className="min-w-0 rounded-lg border border-hairline border-l-4 bg-panel/90 px-3 py-2"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex min-w-0 items-center gap-1.5">
                      <span
                        style={{ backgroundColor: st.hex }}
                        className="font-mono-num flex h-5 w-5 shrink-0 items-center justify-center rounded-full text-[10px] font-extrabold text-white"
                      >
                        {part.code}
                      </span>
                      <span className="truncate text-[13px] font-extrabold text-ink1">{part.name}</span>
                    </div>
                    <span
                      style={{ color: st.hex, borderColor: `${st.hex}55`, backgroundColor: `${st.hex}1A` }}
                      className="font-mono-num shrink-0 rounded-full border px-2 py-0.5 text-[11px] font-extrabold"
                    >
                      {colorMode === "today_pct" ? fmtPct(part.pct_chg) : st.metricTag}
                    </span>
                  </div>

                  <div className="font-mono-num mt-1.5 flex flex-wrap items-center justify-between gap-2 text-[10px] text-ink2">
                    <span>
                      5日 <b className={part.cum_5d_pct >= 0 ? "text-up" : "text-down"}>{fmtPct(part.cum_5d_pct)}</b>
                      {" · "}
                      较赛道 {part.lag_vs_track_5d >= 0 ? `滞涨 ${part.lag_vs_track_5d.toFixed(1)}%` : `超涨 ${Math.abs(part.lag_vs_track_5d).toFixed(1)}%`}
                    </span>
                    <span className="truncate text-ink1">
                      领涨：{part.leader_name} ({fmtPct(part.leader_pct)})
                    </span>
                  </div>
                </div>
              </motion.button>
            );
          })}
        </div>
      </div>
    </div>
  );
}
