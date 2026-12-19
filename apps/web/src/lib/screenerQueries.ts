import { queryOptions } from "@tanstack/react-query";
import { exactDay, option, stripSectorPrefix } from "@/components/theme/discoveryRoute";
import type { AuctionStrategyFilter } from "@/types/callAuction";
import type { StrategyArenaSelectionId } from "@/types/terminal";
import { api } from "./api";
import { callAuctionApi } from "./callAuctionApi";
import { cnSession } from "./domesticSession";
import { ApiError } from "./httpClient";
import type { SectorLevelKey } from "./sectorResonanceApi";
import { strategyTimeline, type TimelineParams } from "./timelineApi";

const policy = { staleTime: 30_000, retry: false };

export function isMorningAuctionFocusWindow() {
  const { state, minute } = cnSession(new Date());
  return state === "trading" && minute >= 510 && minute <= 600;
}

export function auctionFilters(params: Pick<URLSearchParams, "get">) {
  return {
    strategyFilter: option<AuctionStrategyFilter>(
      params.get("auctionScene"),
      ["r08_weak_to_strong", "r03_leader_relay", "r09_anti_nuke", "auction_hunter"],
      "all"
    ),
    selectedSector: params.get("auctionSector")?.slice(0, 80) || null,
  };
}

export function matrixQuery(day: string, strategy: AuctionStrategyFilter, sector: string | null) {
  return queryOptions({
    ...policy,
    queryKey: ["auction", "matrix", day, strategy, sector] as const,
    queryFn: async () => exactDay(await callAuctionApi.getAuctionMatrix({
      trade_date: day || undefined, strategy, sector, include_preview: !day,
    }), day),
  });
}

export type ArenaSector = { code: string; level: SectorLevelKey } | null;

export function arenaQuery(
  selection: StrategyArenaSelectionId, sector: ArenaSector, day: string, origin: string, refresh = false
) {
  const code = sector?.code;
  const level = sector?.level;
  return queryOptions({
    ...policy,
    staleTime: refresh ? 0 : policy.staleTime,
    queryKey: ["screener", "arena", selection, day, origin, code ?? "", level ?? ""] as const,
    queryFn: async () => {
      const res = await api.strategyArena(selection, day || undefined, {
        refresh, sector_code: code, sector_level: level,
      }).catch((error: unknown) => {
        throw new Error(day && error instanceof ApiError && error.status === 404
          ? day + " 没有可核对的选股快照，请选择其他交易日。"
          : "选股结果加载失败，请重试。");
      });
      if ((day || origin) && res.trade_date !== (day || origin)) {
        throw new Error(day
          ? "该日没有可核对的选股快照，请切换日期。"
          : "板块与选股的交易日不一致，请切到对应日期回看。");
      }
      if (code && (res.sector_scope?.unavailable || res.sector_scope?.sector_code?.toUpperCase() !== code.toUpperCase())) {
        throw new Error("无法取得指定板块的成分，请重试或清除板块限定。");
      }
      if (res.selected_strategy.strategy_id !== selection) throw new Error("当前场景暂不可用，请切换其他策略。");
      return res;
    },
  });
}

export function timelineQuery(params: TimelineParams, origin = "") {
  return queryOptions({
    queryKey: ["screener", "timeline", params, origin] as const,
    staleTime: 20_000,
    retry: false,
    queryFn: async ({ signal }) => {
      const payload = exactDay(await strategyTimeline(params, signal), params.trade_date || origin);
      if (payload.strategy_id !== (params.strategy_id ?? "opportunities")) {
        throw new Error("策略与时间轴不一致，请刷新重试。");
      }
      if (params.sector_code && stripSectorPrefix(payload.sector_scope?.sector_code ?? "").toUpperCase()
        !== stripSectorPrefix(params.sector_code).toUpperCase()) {
        throw new Error("无法核对该板块的盘中信号，请清除板块限定后重试。");
      }
      return payload;
    },
  });
}

export function performanceQuery(days = 45, asOf?: string) {
  return queryOptions({
    ...policy,
    queryKey: ["signals/performance", days, ...(asOf ? [asOf] : [])] as const,
    queryFn: () => api.strategyPerformance(days, undefined, asOf),
  });
}

export function evolutionQuery() {
  return queryOptions({
    ...policy,
    queryKey: ["screener", "evolution"] as const,
    queryFn: () => api.strategyEvolution(),
  });
}

export function evolutionHistoryQuery(days = 45, strategy = "ALL", stage = "ALL", outcome = "ALL", asOf?: string) {
  return queryOptions({
    ...policy,
    queryKey: ["screener", "history", days, strategy, stage, outcome, ...(asOf ? [asOf] : [])] as const,
    queryFn: () => api.strategyHistory({
      strategy_id: strategy, stage_key: stage, outcome_filter: outcome, days, limit: 120, as_of: asOf,
    }),
  });
}
