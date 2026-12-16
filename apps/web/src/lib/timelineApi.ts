import type { StrategyArenaSelectionId, StrategyTimelineResponse, TimelineFilter, TimelineSort } from "@/types/terminal";
import { request } from "./httpClient";
import type { SectorLevelKey } from "./sectorResonanceApi";

export interface TimelineParams {
  strategy_id?: StrategyArenaSelectionId;
  trade_date?: string;
  sector_code?: string;
  sector_level?: SectorLevelKey;
  status?: TimelineFilter;
  hide_flash?: boolean;
  sort_by?: TimelineSort;
}

export function strategyTimeline(params: TimelineParams = {}, signal?: AbortSignal) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") query.set(key, String(value));
  }
  return request<StrategyTimelineResponse>("/strategy/timeline" + (query.size ? "?" + query : ""), { signal });
}
