import { queryOptions, type QueryClient, type QueryKey } from "@tanstack/react-query";
import { exactDay, option, stripSectorPrefix } from "@/components/theme/discoveryRoute";
import type { AuctionMatrixPayload, AuctionStrategyFilter } from "@/types/callAuction";
import type { StrategyArenaSelectionId } from "@/types/terminal";
import { api } from "./api";
import { ApiError, request } from "./httpClient";
import type { SectorLevelKey } from "./sectorResonanceApi";
import { strategyTimeline, type TimelineParams } from "./timelineApi";

const policy = { staleTime: 30_000, retry: false };

type DayAuthority = { signature: string; version: "v5" | "v6"; committedSeq: number };
type InFlightEntry = { reqSeq: number; requestedDay: string };
type ClientAuctionState = {
  nextReqSeq: number;
  byDay: Map<string, DayAuthority>;
  defaultDay: string | null;
  defaultDaySeq: number;
  inFlight: Map<string, InFlightEntry>;
};

const auctionStateByClient = new WeakMap<QueryClient, ClientAuctionState>();

function getAuctionState(client: QueryClient): ClientAuctionState {
  let state = auctionStateByClient.get(client);
  if (!state) {
    state = { nextReqSeq: 0, byDay: new Map(), defaultDay: null, defaultDaySeq: 0, inFlight: new Map() };
    auctionStateByClient.set(client, state);
  }
  return state;
}

function abortError(): DOMException {
  return new DOMException("Aborted", "AbortError");
}

export function raceWithAbort<T>(promise: Promise<T>, signal?: AbortSignal): Promise<T> {
  if (!signal) return promise;
  if (signal.aborted) return Promise.reject(abortError());
  return new Promise<T>((resolve, reject) => {
    const onAbort = () => reject(abortError());
    signal.addEventListener("abort", onAbort, { once: true });
    promise.then(
      (value) => {
        signal.removeEventListener("abort", onAbort);
        if (signal.aborted) reject(abortError());
        else resolve(value);
      },
      (error) => {
        signal.removeEventListener("abort", onAbort);
        reject(signal.aborted ? abortError() : error);
      }
    );
  });
}

function matrixAuthoritySignature(payload: AuctionMatrixPayload): { version: "v5" | "v6"; signature: string } {
  const version: "v5" | "v6" = payload.scorer_version === "v6" ? "v6" : "v5";
  const displayState = payload.display_state ?? "";
  return { version, signature: `${version}:${Boolean(payload.is_frozen)}:${displayState}` };
}

function sameQueryKey(a: readonly unknown[], b: readonly unknown[]): boolean {
  return a.length === b.length && a.every((v, i) => v === b[i]);
}

function matchesLogicalDay(
  keyDay: unknown,
  cached: AuctionMatrixPayload | undefined,
  resolvedDay: string,
  defaultDay: string | null
): boolean {
  if (cached?.trade_date) return cached.trade_date === resolvedDay;
  if (keyDay === resolvedDay) return true;
  if (keyDay === "") return defaultDay === resolvedDay;
  return false;
}

export function isAuctionMatrixCurrent(
  client: QueryClient,
  payload: AuctionMatrixPayload | undefined,
  requestedDay: string
): boolean {
  if (!payload) return false;
  if (requestedDay && payload.trade_date && payload.trade_date !== requestedDay) return false;
  const td = payload.trade_date || requestedDay;
  if (!td) return true;
  const authority = getAuctionState(client).byDay.get(td);
  return !authority || authority.signature === matrixAuthoritySignature(payload).signature;
}

function reconcileAuctionMatrix(
  client: QueryClient,
  queryKey: QueryKey,
  requestedDay: string,
  payload: AuctionMatrixPayload,
  reqSeq: number
): void {
  const state = getAuctionState(client);
  const td = payload.trade_date || requestedDay;
  if (!td) return;
  const { version, signature } = matrixAuthoritySignature(payload);

  // Older default-day request returning a previous date after a newer default-day resolved must not overwrite.
  if (!requestedDay && state.defaultDay && state.defaultDay !== td && reqSeq < state.defaultDaySeq) {
    throw abortError();
  }

  const prev = state.byDay.get(td);
  if (prev && reqSeq < prev.committedSeq) {
    if (prev.signature !== signature) throw abortError();
    return;
  }

  const changed = Boolean(prev && prev.signature !== signature);
  const versionChanged = Boolean(prev && prev.version !== version);
  const defaultChanged = !requestedDay && Boolean(state.defaultDay && state.defaultDay !== td);
  state.byDay.set(td, { signature, version, committedSeq: reqSeq });
  if (!requestedDay && reqSeq >= state.defaultDaySeq) {
    state.defaultDay = td;
    state.defaultDaySeq = reqSeq;
  }

  let sawSiblingVersionDrift = versionChanged;
  const queries = client.getQueryCache().findAll({ queryKey: ["auction", "matrix"] });
  for (const q of queries) {
    if (sameQueryKey(q.queryKey, queryKey)) continue;
    const sibInFlight = state.inFlight.get(JSON.stringify(q.queryKey));
    // Never cancel or evict a sibling request initiated AFTER this one.
    if (sibInFlight && sibInFlight.reqSeq > reqSeq) continue;

    const keyDay = q.queryKey[2];
    const cached = q.state.data as AuctionMatrixPayload | undefined;
    const sameDay = matchesLogicalDay(keyDay, cached, td, state.defaultDay);
    const cachedSig = cached ? matrixAuthoritySignature(cached) : null;
    const staleCached = Boolean(cachedSig && cachedSig.signature !== signature);
    if (sameDay && cachedSig && cachedSig.version !== version) sawSiblingVersionDrift = true;
    const staleDefault = defaultChanged && keyDay === "" && (!cached || cached.trade_date !== td);
    const staleOlderFetching = Boolean(changed && sibInFlight && sibInFlight.reqSeq < reqSeq);
    if ((sameDay && (staleCached || staleOlderFetching)) || staleDefault) {
      const hasLiveObservers = q.getObserversCount() > 0;
      void client.cancelQueries({ queryKey: q.queryKey, exact: true });
      if (hasLiveObservers) {
        void client.resetQueries({ queryKey: q.queryKey, exact: true });
      } else {
        client.removeQueries({ queryKey: q.queryKey, exact: true });
      }
    }
  }
  if (changed || sawSiblingVersionDrift) {
    const sectorFilter = {
      queryKey: ["auction", "sector"] as QueryKey,
      predicate: ({ queryKey: key }: { queryKey: QueryKey }) => key[3] === td,
    };
    void client.cancelQueries(sectorFilter);
    client.removeQueries(sectorFilter);
  }
  if (sawSiblingVersionDrift) {
    const outcomesFilter = {
      queryKey: ["auction", "outcomes"] as QueryKey,
      predicate: ({ queryKey: key }: { queryKey: QueryKey }) => key[3] !== version,
    };
    void client.cancelQueries(outcomesFilter);
    client.removeQueries(outcomesFilter);
  }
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
    queryFn: async ({ signal, client, queryKey }) => {
      // Synchronously consume signal and allocate monotonic initiation order before any await.
      if (signal.aborted) throw abortError();
      const state = getAuctionState(client);
      const reqSeq = ++state.nextReqSeq;
      const keyId = JSON.stringify(queryKey);
      state.inFlight.set(keyId, { reqSeq, requestedDay: day });
      try {
        const sp = new URLSearchParams();
        if (day) sp.set("trade_date", day);
        if (strategy) sp.set("strategy", strategy);
        if (sector) sp.set("sector", sector);
        sp.set("include_preview", String(!day));
        const raw = await raceWithAbort(
          request<AuctionMatrixPayload>(`/auction/matrix?${sp.toString()}`, { signal }),
          signal
        );
        if (signal.aborted) throw abortError();
        const payload = exactDay(raw, day);
        reconcileAuctionMatrix(client, queryKey, day, payload, reqSeq);
        return payload;
      } finally {
        if (state.inFlight.get(keyId)?.reqSeq === reqSeq) {
          state.inFlight.delete(keyId);
        }
      }
    },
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
