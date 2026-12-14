import type { ApiOverseasLayout } from "@pgc-ai/api-contract";

export type ChainLayout = Required<
  Pick<ApiOverseasLayout, "usChainMetrics" | "usChainRange" | "usChainSide" | "usChainView">
>;
export type Metric = ChainLayout["usChainMetrics"][number];
export const allMetrics: Metric[] = [
  "Bid",
  "Ask",
  "Mid",
  "Last",
  "Spread",
  "IV",
  "Delta",
  "Gamma",
  "Theta",
  "Vega",
  "Vol",
  "OI",
];
export const baseMetrics: Metric[] = ["Bid", "Ask", "IV", "Delta"];
export const chainViews = { balanced: "图链", chain: "合约", chart: "主图", structure: "结构研究" };
export const chainRanges = { all: "全部行权价", "5": "上下 5 档", "10": "上下 10 档", "20": "上下 20 档" };
export const chainDefaults: ChainLayout = {
  usChainMetrics: baseMetrics,
  usChainView: "balanced",
  usChainSide: "both",
  usChainRange: "all",
};

// The only part of a chain that can be restored from a saved layout is its presentation.
export function chainLayout(raw: Partial<ChainLayout>): ChainLayout {
  const metrics = Array.isArray(raw.usChainMetrics)
    ? [...new Set(raw.usChainMetrics)].filter((m) => allMetrics.includes(m))
    : [];
  return {
    usChainMetrics: metrics.length ? metrics : baseMetrics,
    usChainSide: raw.usChainSide === "call" || raw.usChainSide === "put" ? raw.usChainSide : "both",
    usChainView: raw.usChainView && Object.hasOwn(chainViews, raw.usChainView) ? raw.usChainView : "balanced",
    usChainRange: raw.usChainRange && Object.hasOwn(chainRanges, raw.usChainRange) ? raw.usChainRange : "all",
  };
}

export function nearMoney<T extends { isAtm: boolean }>(rows: T[], range: ChainLayout["usChainRange"]) {
  const i = rows.findIndex((r) => r.isAtm);
  return i < 0 || range === "all" ? rows : rows.slice(Math.max(0, i - Number(range)), i + Number(range) + 1);
}
