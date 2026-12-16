"use client";

import { useSyncExternalStore, type CSSProperties } from "react";
import { useBarrageStore } from "@/stores/useBarrageStore";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { mentionList, ReactButton, stances, StockChip } from "./BarrageParts";
import styles from "./Barrage.module.css";

const compact = "(max-width: 639px), (prefers-reduced-motion: reduce)";
function watchCompact(notify: () => void) {
  const media = window.matchMedia(compact);
  media.addEventListener("change", notify);
  return () => media.removeEventListener("change", notify);
}

export function BarrageStage() {
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch || s.activeView === "replay");
  const visible = useBarrageStore((s) => s.mode === "overlay" && s.enabled && s.floatingQueue.length > 0);
  return hidden || !visible ? null : <Lanes />;
}

function Lanes() {
  const single = useSyncExternalStore(watchCompact, () => window.matchMedia(compact).matches, () => false);
  const queue = useBarrageStore((s) => s.floatingQueue);
  const lanes = useBarrageStore((s) => s.lanes);
  const opacity = useBarrageStore((s) => s.opacity);
  const finish = useBarrageStore((s) => s.finishFlight);
  // Only the background is translucent. Keep glyphs and numbers fully opaque.
  const alpha = opacity === 0.95 ? 1 : opacity === 0.8 ? 0.85 : opacity;
  return (
    <div className={styles.stage} data-barrage-stage="" aria-label="实时弹幕"
      style={{ "--glass-opacity": alpha, height: (single ? 1 : lanes) * 36 } as CSSProperties}>
      {queue.map(({ item, lane }, index) => {
        if (single ? index !== 0 : queue.findIndex((entry) => entry.lane === lane) !== index) return null;
        const stock = mentionList(item)[0];
        const stance = stances[item.stance];
        return (
          <div key={item.message_id} data-barrage-capsule="" title={item.content}
            className={styles.capsule + " flex items-center gap-2 rounded-full border pl-3 pr-1 text-xs " +
              (item.like_count >= 3 ? "border-gold/70" : "border-line-strong")}
            style={{ top: single ? 0 : lane * 36, animationDuration: 14 + Math.min(4, item.content.length / 15) + "s" }}
            onAnimationEnd={() => finish(item.message_id)}>
            <span aria-label={stance.label} className={"h-1.5 w-1.5 shrink-0 rounded-full " + stance.dot} />
            <span className="max-w-[6em] shrink-0 truncate text-ink2 max-sm:max-w-[3em]">{item.author_label}</span>
            <span className="truncate font-medium text-ink1" data-barrage-text="">{item.content}</span>
            {stock && <StockChip stock={stock} />}
            <ReactButton item={item} />
          </div>
        );
      })}
    </div>
  );
}
