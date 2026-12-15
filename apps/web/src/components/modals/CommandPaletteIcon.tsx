"use client";

import {
  Columns2,
  Compass,
  Crown,
  GitBranch,
  Grid2x2,
  Keyboard,
  Maximize2,
  Network,
  Palette,
  Radar,
  Radio,
  ShieldAlert,
  Sparkles,
  Sun,
  TrendingUp,
  Users,
} from "lucide-react";
import type { PaletteCommand } from "./commandPaletteCommands";

export function CommandIcon({ name }: { name: PaletteCommand["icon"] }) {
  const cls = "h-3.5 w-3.5 shrink-0";
  switch (name) {
    case "watch":
      return <TrendingUp className={`${cls} text-optic`} />;
    case "screener":
      return <Sparkles className={`${cls} text-gold`} />;
    case "theme":
      return <Radar className={`${cls} text-up`} />;
    case "echelon":
      return <GitBranch className={`${cls} text-gold`} />;
    case "review":
      return <Crown className={`${cls} text-up`} />;
    case "intel":
      return <Radio className={cls + " text-optic"} />;
    case "flow":
      return <Network className={`${cls} text-gold`} />;
    case "lhb":
      return <Users className={`${cls} text-optic`} />;
    case "noodle":
      return <ShieldAlert className={`${cls} text-down`} />;
    case "plan":
      return <Compass className={`${cls} text-up`} />;
    case "quad":
      return <Grid2x2 className={`${cls} text-optic`} />;
    case "dual":
      return <Columns2 className={`${cls} text-gold`} />;
    case "focus":
      return <Maximize2 className={`${cls} text-purpleWarn`} />;
    case "skin":
      return <Palette className={`${cls} text-optic`} />;
    case "themeMode":
      return <Sun className={`${cls} text-gold`} />;
    default:
      return <Keyboard className={`${cls} text-ink2`} />;
  }
}
