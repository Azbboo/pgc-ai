import type { IChartApi } from "lightweight-charts";
import { useTerminalStore } from "@/stores/useTerminalStore";

function axisSize(level: string) {
  return level === "large" ? 13 : level === "small" ? 10 : 11;
}

/** Resize text on the current chart without resetting the viewport or the active series. */
export function followChartType(chart: Pick<IChartApi, "applyOptions">, host: HTMLElement) {
  const fontFamily = getComputedStyle(host).getPropertyValue("--font-mono").trim() || '"JetBrains Mono", monospace';
  chart.applyOptions({ layout: { fontFamily, fontSize: axisSize(useTerminalStore.getState().fontLevel) } });
  return useTerminalStore.subscribe(({ fontLevel }, previous) => {
    if (previous.fontLevel !== fontLevel) chart.applyOptions({ layout: { fontSize: axisSize(fontLevel) } });
  });
}
