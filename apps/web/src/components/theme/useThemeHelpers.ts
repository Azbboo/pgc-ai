"use client";

import { useState } from "react";

export interface HeatmapHoverInfo {
  theme_name: string;
  trade_date: string;
  gain_pct: number;
  net_inflow_yi: number;
  catalyst: string;
}

export function useTerminalTooltip() {
  const [hovered, setHovered] = useState<HeatmapHoverInfo | null>(null);
  return { hovered, setHovered };
}
