import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import { setFilters } from "@/components/theme/discoveryRoute";
import type { ScreenerWorkspaceMode } from "./ScreenerModeBar";

export function usePoolLayout(mode: ScreenerWorkspaceMode, historical: boolean, empty: boolean) {
  const showQueue = useSearchParams().get("pool") === "check" && !historical;
  const [poolCollapsed, setCollapsed] = useState(!showQueue && (mode !== "radar" || empty));
  const beforeWide = useRef<boolean | null>(mode !== "radar" ? false : null);
  const reveal = useRef(showQueue);

  useEffect(() => {
    if (showQueue) {
      reveal.current = true;
      setCollapsed(false);
    }
  }, [showQueue]);

  useEffect(() => {
    if (poolCollapsed || !reveal.current) return;
    reveal.current = false;
    if (window.innerWidth >= 1024) return;
    const frame = window.requestAnimationFrame(() =>
      document.getElementById("screen-pool")?.scrollIntoView({ block: "start" })
    );
    return () => window.cancelAnimationFrame(frame);
  }, [poolCollapsed, showQueue]);

  function handleModeChange(next: ScreenerWorkspaceMode) {
    if (next !== "radar" && mode === "radar") {
      beforeWide.current = poolCollapsed;
      setCollapsed(true);
    } else if (next === "radar" && mode !== "radar" && beforeWide.current !== null) {
      setCollapsed(beforeWide.current);
      beforeWide.current = null;
    }
    setFilters({ mode: next });
  }

  function togglePool() {
    reveal.current = poolCollapsed;
    setCollapsed(!poolCollapsed);
  }

  return { poolCollapsed, togglePool, handleModeChange };
}
