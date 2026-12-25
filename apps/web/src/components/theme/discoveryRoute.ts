import { isSubthemeCode } from "@/lib/crossMarketApi";
import { discoveryFilters, sectorMinute } from "@/lib/decisionSource";
import type { SectorLevelKey, SectorResonanceSortKey, SectorTrack } from "@/lib/sectorResonanceApi";
import type { StrategyArenaSelectionId } from "@/types/terminal";
import type { ThemeHorizonKey } from "./HorizonTabs";

type Params = Pick<URLSearchParams, "get">;
type Patch = Record<string, string | number | undefined | null>;

export function option<T extends string>(key: string | null, options: readonly T[], fallback: T): T {
  return options.find((v) => v === key) ?? fallback;
}

export function dayIsValid(day: string) {
  if (!/^\d{4}-\d{2}-\d{2}$/.test(day) || !Number.isFinite(Date.parse(day))) return false;
  return new Date(day).toISOString().slice(0, 10) === day;
}

export function withFilters(href: string, patch: Patch) {
  const url = new URL(href, "http://localhost");
  for (const [key, value] of Object.entries(patch)) {
    if (value == null || value === "") url.searchParams.delete(key);
    else url.searchParams.set(key, String(value));
  }
  return url.pathname + url.search + url.hash;
}

// App Router observes native replacements. Keep back navigation for page transitions.
export function setFilters(patch: Patch) {
  const next = withFilters(window.location.href, patch);
  if (next !== window.location.pathname + window.location.search + window.location.hash) {
    window.history.replaceState(null, "", next);
  }
}

export function researchHref(
  source: "theme" | "screener",
  symbol: string,
  day: string,
  reason: string,
  sector?: string,
  level?: string,
  params?: Params
) {
  const observed = params && !params.get("day") ? day : undefined;
  return withFilters("/research", {
    symbol,
    day,
    observed,
    source,
    sector,
    level,
    ...discoveryFilters(source, params),
    reason: Array.from(reason.trim()).slice(0, 160).join(""),
  });
}

export function replayStock(symbol: string, day: string) {
  return withFilters("/replay", { focus: symbol, day });
}

export function stripSectorPrefix(code: string): string {
  return code.trim().replace(/^kpl:/i, "");
}

export function readTheme(params: Params) {
  const jump = params.get("sector") || params.get("name") || "";
  const subtheme = params.get("subtheme")?.trim();
  const sector = params.get("sector");
  const showSubtheme = params.get("panel") === "subtheme" || isSubthemeCode(subtheme) || isSubthemeCode(sector);
  const code = subtheme || (isSubthemeCode(sector) ? sector!.trim() : "");
  const selectedSubtheme = showSubtheme && code ? (isSubthemeCode(code) ? code : "SUB:" + code).toUpperCase() : "";
  const keyword = (params.get("q") ?? (params.get("sector") ? "" : jump)).trim().slice(0, 64);
  return {
    keyword,
    dimension: option<SectorLevelKey>(params.get("level"), ["INDUSTRY", "SUPER"], "CONCEPT"),
    track: option<SectorTrack>(
      params.get("track"),
      ["short", "trend", "emerging", "confirmed", "rotation", "crowded"],
      "all"
    ),
    sortBy: option<SectorResonanceSortKey>(
      params.get("sort"),
      ["pct_1d", "rs_5d", "rs_20d", "mf_net", "intraday", "red_ratio", "vol_ratio", "amount"],
      "resonance"
    ),
    selectedCode: stripSectorPrefix(params.get("pick") || jump).slice(0, 64),
    stamp: sectorMinute(params),
    horizon: option<ThemeHorizonKey>(params.get("horizon"), ["5", "10", "60", "intraday"], "20"),
    showSubtheme,
    selectedSubtheme,
    showMap: !showSubtheme && (params.get("panel") === "map" || (!params.get("panel") && !jump)),
    mobileDetail: showSubtheme ? !!selectedSubtheme : params.get("panel") === "detail" || (!params.get("panel") && !!jump),
    day: params.get("day") || "",
  };
}

const liveStrategies: StrategyArenaSelectionId[] = [
  "opportunities",
  "resonance",
  "vol_breakout",
  "first_board",
  "r08_weak_to_strong",
  "inst_vcp_breakout",
  "trend_core_dip_v2",
  "consumer_dividend_rotation",
];

const strategies: StrategyArenaSelectionId[] = [
  ...liveStrategies,
  "first_board_pullback",
  "mainline_leader_dip",
  "weak_to_strong",
  "hotmoney_resonance",
  "broken_board_rebound",
  "auction_hunter",
  "r03_leader_relay",
  "r09_anti_nuke",
  "sector_resonance_trend",
  "chan_structure_buy", "breakout_pullback_vcp",
];

export function readScreen(params: Params, morning: boolean) {
  const sector = params.get("sector")?.trim().slice(0, 80);
  const day = params.get("day") || "";
  const origin = params.get("observed") || "";
  const level = option<SectorLevelKey>(params.get("level"), ["INDUSTRY", "SUPER"], "CONCEPT");
  const mode = option(
    params.get("mode"),
    ["auction", "radar", "evolution"] as const,
    sector || day || params.get("display") === "timeline" || !morning ? "radar" : "auction"
  );
  return {
    day,
    origin,
    mode,
    cluster: params.get("cluster")?.trim().slice(0, 64) || "",
    drillSector: sector ? { code: sector, level, name: params.get("name")?.trim().slice(0, 64) } : null,
    selectionId: option<StrategyArenaSelectionId>(
      params.get("scene"),
      day && mode !== "evolution" ? strategies : liveStrategies,
      params.get("scene") ? "r08_weak_to_strong" : "opportunities"
    ),
    scope: option(params.get("scope"), ["focus", "core", "all"] as const, sector ? "all" : "focus"),
    displayMode: option(params.get("display"), ["chart", "table", "split", "timeline"] as const, "split"),
    manualSort: ["pct_chg", "score", "amount_yi", "sector_zt_count"].includes(params.get("sort") ?? ""),
    sortCol: option(
      params.get("sort"),
      ["pct_chg", "score", "amount_yi", "sector_zt_count"] as const,
      "score"
    ),
    sortAsc: params.get("direction") === "asc",
  };
}

export function exactDay<T extends { trade_date: string }>(payload: T, day?: string): T {
  if (day && payload.trade_date !== day) throw new Error("所选交易日没有对应记录");
  return payload;
}

// Selection is a separate concern from the search field. Preserve the board
// and never silently substitute a similar name when the exact ID is absent.
export function sectorTarget<T extends { sector_code: string; sector_name: string }>(
  rows: T[],
  selected: string,
  complete: boolean
) {
  if (!selected) return;
  const direct = rows.find((s) => stripSectorPrefix(s.sector_code) === stripSectorPrefix(selected));
  if (direct || !complete) return direct;
  const matches = rows.filter((s) => s.sector_name === selected);
  return matches.length === 1 ? matches[0] : undefined;
}
