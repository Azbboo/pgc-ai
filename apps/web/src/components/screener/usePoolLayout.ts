import { useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { setFilters } from "@/components/theme/discoveryRoute";
import type { ScreenerWorkspaceMode } from "./ScreenerModeBar";

export function usePoolLayout(mode: ScreenerWorkspaceMode, historical: boolean) {
  const showQueue = useSearchParams().get("pool") === "check" && !historical;
  const [poolCollapsed, setCollapsed] = useState(!showQueue);

  // Both the deck and classic tabs can change the route without remounting the workspace.
  useEffect(() => {
    setCollapsed(!showQueue);
  }, [mode, showQueue, historical]);

  useEffect(() => {
    if (historical || poolCollapsed || window.innerWidth >= 1024) return;
    const frame = window.requestAnimationFrame(() =>
      document.getElementById("screen-pool")?.scrollIntoView({ block: "start" })
    );
    return () => window.cancelAnimationFrame(frame);
  }, [poolCollapsed, historical, mode]);

  return {
    poolCollapsed,
    togglePool: () => setCollapsed((value) => !value),
    handleModeChange: (next: ScreenerWorkspaceMode) => setFilters({ mode: next, pool: null }),
  };
}
