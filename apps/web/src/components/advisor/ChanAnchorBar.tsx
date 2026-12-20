"use client";

import type { ChanChartAnchorItem, ChanMeta } from "@/lib/chanApi";
import { useChanOverlayStore } from "@/stores/chanOverlayStore";
import { readable } from "./advisorTypes";

export function ChanAnchorBar({ anchors, meta, onOpen }: {
  anchors?: ChanChartAnchorItem[];
  meta: ChanMeta;
  onOpen?: () => void;
}) {
  const focus = useChanOverlayStore(s => s.focusChanAnchor);
  if (!anchors?.length) return null;
  return <div role="group" aria-label="定位缠论结构" className="flex flex-wrap gap-1.5 py-1">
    {anchors.map(a => <button key={a.kind + a.end_date + a.signal_id} type="button"
      className="font-mono-num rounded-lg border border-line-strong bg-subtle px-2 py-1 text-[11px] text-ink1 hover:border-optic"
      onClick={() => {
        focus({ ...meta, ...a }, { navigate: !!onOpen });
        onOpen?.();
      }}>定位{readable(a.label_cn)}</button>)}
  </div>;
}
