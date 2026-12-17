"use client";

import { useSyncExternalStore, type CSSProperties } from "react";
import { BARRAGE_MOBILE_QUERY, barrageLaneCount, useBarrageStore } from "@/stores/useBarrageStore";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { mentionList, ReactButton, StanceBadge, StockChip } from "./BarrageParts";
import styles from "./Barrage.module.css";

const reducedQuery = "(prefers-reduced-motion: reduce)";
function watchMedia(query: string) {
  return (notify: () => void) => {
    const media = window.matchMedia(query);
    media.addEventListener("change", notify);
    return () => media.removeEventListener("change", notify);
  };
}
const watchMobile = watchMedia(BARRAGE_MOBILE_QUERY);
const watchReduced = watchMedia(reducedQuery);

export function BarrageStage() {
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch || s.activeView === "replay");
  const visible = useBarrageStore((s) => s.mode === "overlay" && s.enabled && s.floatingQueue.length > 0);
  return hidden || !visible ? null : <Lanes />;
}

function Lanes() {
  const mobile = useSyncExternalStore(watchMobile, () => window.matchMedia(BARRAGE_MOBILE_QUERY).matches, () => false);
  const reduced = useSyncExternalStore(watchReduced, () => window.matchMedia(reducedQuery).matches, () => false);
  const queue = useBarrageStore((s) => s.floatingQueue);
  const lanes = useBarrageStore((s) => s.lanes);
  const opacity = useBarrageStore((s) => s.opacity);
  const finish = useBarrageStore((s) => s.finishFlight);
  // Only the background is translucent. Keep glyphs and numbers fully opaque.
  const alpha = opacity === 0.95 ? 1 : opacity === 0.8 ? 0.85 : opacity;
  const visibleLanes = reduced ? 1 : barrageLaneCount(lanes, mobile);
  const lanePitch = 40;
  return (
    <div className={styles.stage} data-barrage-stage="" aria-label="实时弹幕"
      style={{ "--glass-opacity": alpha, height: visibleLanes * lanePitch, maxHeight: "calc(100% - 12px)" } as CSSProperties}>
      {queue.map(({ item, lane, delayMs, durationSec }, index) => {
        if (reduced && index !== 0) return null;
        const stock = mentionList(item)[0];
        return (
          <div key={item.message_id} data-barrage-capsule="" title={item.content}
            className={styles.capsule + " flex items-center gap-2 rounded-full border pl-1.5 pr-1 text-xs " +
              (item.is_resonance || item.like_count >= 3 ? "border-gold/70" :
                item.stance === "SIGNAL" ? "border-optic/55" : "border-line-strong")}
            style={{
              top: (lane % visibleLanes) * lanePitch,
              animationDuration: durationSec + "s",
              animationDelay: reduced ? "0ms" : delayMs + "ms",
            }}
            onAnimationEnd={() => finish(item.message_id)}>
            <StanceBadge stance={item.stance} resonance={item.is_resonance} compact />
            <span className={"shrink-0 truncate text-ink2 max-w-[6em] " +
              (item.stance === "SIGNAL" ? "max-sm:max-w-[5em]" : "max-sm:max-w-[3.5em]")}>{item.author_label}</span>
            <span className="truncate font-medium text-ink1" data-barrage-text="">{item.content}</span>
            {stock && <StockChip stock={stock} />}
            <ReactButton item={item} />
          </div>
        );
      })}
    </div>
  );
}
