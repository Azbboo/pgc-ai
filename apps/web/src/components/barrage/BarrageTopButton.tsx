"use client";

import { MessageSquareText } from "lucide-react";
import { useBarrageStore } from "@/stores/useBarrageStore";
import { useTerminalStore } from "@/stores/useTerminalStore";

export function BarrageTopButton() {
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const online = useBarrageStore((s) => s.mode !== "off" && s.enabled && s.connected);
  const count = useBarrageStore((s) => s.onlineCount);
  const open = useBarrageStore((s) => s.drawerOpen);
  const toggle = useBarrageStore((s) => s.toggleDrawer);
  return (
    <button type="button" className={"desk-button relative " + (!online || hidden ? "opacity-60" : "")}
      title="实时互动弹幕 (D)" aria-label="实时互动弹幕 (D)" aria-expanded={open}
      aria-haspopup="dialog" disabled={hidden} onClick={toggle}>
      <MessageSquareText size={17} strokeWidth={1.75} />
      {online && !hidden && (
        <span className="font-mono-num absolute -right-1 -top-1 flex items-center gap-0.5 rounded-full bg-rail px-1 text-[10px] leading-3 tabular-nums text-ink1">
          <span className="h-1 w-1 rounded-full bg-statusSuccess" />{count > 99 ? "99+" : count}
        </span>
      )}
    </button>
  );
}
