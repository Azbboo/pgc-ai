import { LineStyle } from "lightweight-charts";
import type { ThemePalette } from "@/lib/themeColors";
import type { TacticalLevels } from "./tacticalModel";

export function planLines(levels: TacticalLevels, colors: ThemePalette) {
  return [
    [levels.low === levels.high ? 0 : levels.low ?? 0, colors.gold, "下沿", LineStyle.Dotted],
    [levels.high ?? 0, colors.gold, levels.low === levels.high ? "观察" : "上沿", LineStyle.Dashed],
    [levels.stop ?? 0, colors.down, "防守", LineStyle.Dotted],
    [levels.target ?? 0, colors.up, "目标", LineStyle.Dashed],
  ] as const;
}
