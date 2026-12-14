"use client";

import { Clock, PanelLeft } from "lucide-react";
import { useTerminalStore } from "@/stores/useTerminalStore";

export function NavModeSwitch({ className, children }: { className?: string; children?: string }) {
  const flight = useTerminalStore((s) => s.navMode === "flight");
  const Icon = flight ? PanelLeft : Clock;
  const label = flight ? "切换为经典侧栏" : "切换为时间轨导航";

  function switchMode() {
    const store = useTerminalStore.getState();
    store.setNavMode(flight ? "classic" : "flight");
    store.pushToast({
      tone: "info",
      title: flight
        ? "已切换至经典侧栏"
        : "已切换至时间轨模式，可在工具箱或设置中随时切回",
    });
  }

  return (
    <button type="button" onClick={switchMode} title={label} aria-label={label} className={className}>
      <Icon aria-hidden size={16} />
      {children ?? label}
    </button>
  );
}
