"use client";

import { ArrowRight, Route } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type { AnatomyActiveTrack, AtlasColorMode, ColorScheme } from "@/types/terminal";
import { computePartHeatStyle } from "./atlasHeatmap";
import styles from "./AtlasFlow.module.css";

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
    <section className={styles.flow} aria-label={track.name + "传导路径"}>
      <div className={styles.paths}>
        <div className={styles.origin}>
          <span className="inline-flex items-center gap-1.5 text-[11px] text-optic">
            <Route size={15} /> 传导假设
          </span>
          <h3 className="mt-2 text-base font-semibold leading-snug text-ink1">
            {track.causal_root || track.name}
          </h3>
          <p className="mt-2 leading-relaxed text-ink2">{track.causal_root_sub || track.subtitle}</p>
          {track.unit_cost_ref && (
            <p className="mt-3 text-[11px] leading-relaxed text-ink3">{track.unit_cost_ref}</p>
          )}
        </div>
        <div className={styles.branches}>
          {track.parts.map((part) => {
            const st = computePartHeatStyle(part, colorMode, colorScheme, isDark);
            const selected = selectedPartId === part.part_id;
            const focus = hoverPartId === part.part_id || selected;
            const lag = part.lag_vs_track_5d;
            return (
              <button
                className={styles.branch}
                key={part.part_id}
                type="button"
                onMouseEnter={() => onHoverPart(part.part_id)}
                onMouseLeave={() => onHoverPart(null)}
                onClick={() => onSelectPart(part.part_id)}
                aria-pressed={selected}
              >
                <div className={styles.bridge}>
                  <span className="text-[10px] text-ink2">{part.tier_label}</span>
                  <strong className="font-semibold text-ink1">
                    {part.causal_bridge || part.barrier_tag}
                  </strong>
                  <span className="text-[11px] leading-relaxed text-ink2">
                    {part.causal_effect || part.stage_label}
                  </span>
                </div>
                <ArrowRight
                  className={styles.arrow}
                  size={15}
                  style={{ color: focus ? st.hex : undefined }}
                />
                <div className={styles.part} style={{ backgroundColor: st.hex + (focus ? "1D" : "0A") }}>
                  <div className="flex flex-wrap items-baseline justify-between gap-x-2 gap-y-1">
                    <strong className="inline-flex items-center gap-2 text-[13px] text-ink1">
                      <i
                        className="inline-block h-2 w-2 shrink-0 rounded-full"
                        style={{ background: st.hex }}
                      />
                      {part.name}
                    </strong>
                    <b className="font-mono-num text-[11px] text-ink1">
                      {colorMode === "today_pct" ? fmtPct(part.pct_chg) : st.metricTag}
                    </b>
                  </div>
                  <div className="font-mono-num mt-1 flex flex-wrap gap-x-3 gap-y-1 text-[10.5px] text-ink2">
                    <span>5日 {fmtPct(part.cum_5d_pct)}</span>
                    {lag != null && (
                      <span>
                        {lag > 0 ? "落后" : lag < 0 ? "领先" : "同步"}
                        {lag !== 0 && " " + Math.abs(lag).toFixed(1) + " 个百分点"}
                      </span>
                    )}
                  </div>
                  <div className="mt-1 text-[11px] text-ink2">
                    {part.leader_name ? (
                      <>
                        领涨 {part.leader_name}{" "}
                        <span className="font-mono-num">{fmtPct(part.leader_pct)}</span>
                      </>
                    ) : (
                      "领涨待核验"
                    )}
                  </div>
                </div>
              </button>
            );
          })}
        </div>
      </div>
    </section>
  );
}
