import type { QueryClient, QueryKey } from "@tanstack/react-query";
import { isAuctionMatrixCurrent } from "@/lib/screenerQueries";
import type {
  AuctionCandidateItem,
  AuctionMatrixPayload,
  AuctionScorerVersion,
  AuctionStrategyFilter,
} from "@/types/callAuction";

export const HISTORICAL_LEGACY_LABEL = "历史旧口径只读归档";

export const V6_STRATEGY_PILLS: Array<{ key: AuctionStrategyFilter; label: string }> = [
  { key: "all", label: "全部主池" },
  { key: "r08_weak_to_strong", label: "弱转强共振" },
];

export type AuctionRowRole =
  | "locked_limit"
  | "sector_supplement"
  | "observation_low_open"
  | "observation"
  | "v6_main"
  | "v5_legacy"
  | "unknown";

const V5_TAG_LABELS: Record<string, string> = {
  r08_weak_to_strong: "主线分歧弱转强",
  auction_hunter: "竞价精选",
  v6_steady: "竞价精选",
  r03_leader_relay: "主线龙头温和接力",
  r09_anti_nuke: "断板低开防核反抽",
  locked_limit: "一字风向标",
  sector_supplement: "板块领涨补充",
};

const V5_CHINESE_WHITELIST: Record<string, string> = {
  竞价猎手抢筹: "竞价精选",
  竞价猎手: "竞价精选",
  竞价精选: "竞价精选",
  竞价稳健主池: "竞价精选",
  竞价稳健: "竞价精选",
  主线分歧弱转强: "主线分歧弱转强",
  弱转强共振: "主线分歧弱转强",
  主线龙头温和接力: "主线龙头温和接力",
  断板低开防核反抽: "断板低开防核反抽",
  一字风向标: "一字风向标",
  板块领涨补充: "板块领涨补充",
  历史竞价: "历史竞价",
};

const V5_SHORT_BY_TAG: Record<string, string> = {
  auction_hunter: "精选",
  v6_steady: "精选",
  r08_weak_to_strong: "弱转强",
  r03_leader_relay: "接力",
  r09_anti_nuke: "反抽",
  locked_limit: "一字",
  sector_supplement: "板块补充",
};

const V5_SHORT_BY_LABEL: Record<string, string> = {
  竞价精选: "精选",
  主线分歧弱转强: "弱转强",
  主线龙头温和接力: "接力",
  断板低开防核反抽: "反抽",
  一字风向标: "一字",
  板块领涨补充: "板块补充",
  历史竞价: "历史竞价",
};

export function isValidIsoDay(day?: string | null): day is string {
  if (typeof day !== "string" || !/^\d{4}-\d{2}-\d{2}$/.test(day)) return false;
  const parsed = new Date(`${day}T00:00:00Z`);
  return Number.isFinite(parsed.getTime()) && parsed.toISOString().slice(0, 10) === day;
}

function validTags(item: Pick<AuctionCandidateItem, "strategy_tags">): string[] {
  return Array.isArray(item.strategy_tags)
    ? item.strategy_tags
        .filter((tag): tag is string => typeof tag === "string" && tag.trim().length > 0)
        .map((tag) => tag.trim())
    : [];
}

function projectV5Label(raw: string): string | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  const byId = V5_TAG_LABELS[trimmed.toLowerCase()];
  if (byId) return byId;
  return V5_CHINESE_WHITELIST[trimmed] ?? null;
}

export function resolveAuctionQuantScore(
  item: Pick<AuctionCandidateItem, "v6_score" | "hunter_score">
): number | null {
  if (typeof item.v6_score === "number" && Number.isFinite(item.v6_score)) {
    return item.v6_score;
  }
  if (typeof item.hunter_score === "number" && Number.isFinite(item.hunter_score)) {
    return item.hunter_score;
  }
  return null;
}

export function isLockedLimitItem(
  item: Pick<AuctionCandidateItem, "verdict_tier" | "strategy_tags">
): boolean {
  return item.verdict_tier === "LOCKED_LIMIT" || validTags(item).includes("locked_limit");
}

type RoleInspectable = Pick<
  AuctionCandidateItem,
  "strategy_tags" | "is_observation" | "is_sector_supplement" | "verdict_tier" | "main_pool_rank"
> & { observation_only?: boolean };

export function resolveAuctionRowRole(
  item: RoleInspectable,
  version: AuctionScorerVersion = "v6"
): AuctionRowRole {
  const tags = validTags(item);
  if (isLockedLimitItem(item)) return "locked_limit";
  if (item.is_sector_supplement === true || tags.includes("sector_supplement")) return "sector_supplement";

  const explicitObs = item.is_observation === true || item.observation_only === true || tags.includes("observation");
  if (explicitObs) {
    return tags.includes("r09_anti_nuke") ? "observation_low_open" : "observation";
  }

  if (version !== "v6") return "v5_legacy";

  // In V6, r09_anti_nuke is strictly low-open observation even if boolean flags are absent.
  if (tags.includes("r09_anti_nuke")) return "observation_low_open";

  const hasPositiveV6Tag =
    tags.includes("v6_steady") || tags.includes("auction_hunter") || tags.includes("r08_weak_to_strong");
  if (tags.includes("r03_leader_relay") && !hasPositiveV6Tag) return "unknown";
  if (hasPositiveV6Tag) return "v6_main";

  const hasValidRank =
    typeof item.main_pool_rank === "number" && Number.isInteger(item.main_pool_rank) && item.main_pool_rank >= 1;
  if (tags.length === 0 && hasValidRank) return "v6_main";
  return "unknown";
}

export function isV6MainPoolCandidate(item: RoleInspectable): boolean {
  return resolveAuctionRowRole(item, "v6") === "v6_main";
}

export function hasV6Resonance(item: RoleInspectable): boolean {
  return isV6MainPoolCandidate(item) && validTags(item).includes("r08_weak_to_strong");
}

export function auctionStrategyLabels(
  item: AuctionCandidateItem,
  version: AuctionScorerVersion = "v6"
): string[] {
  const role = resolveAuctionRowRole(item, version);
  if (role === "locked_limit") return ["一字风向标"];
  if (role === "sector_supplement") return ["板块领涨补充"];
  if (role === "observation_low_open") return ["低开观察"];
  if (role === "observation") return ["竞价观察"];

  if (version === "v6") {
    if (role !== "v6_main") return ["竞价观察"];
    return hasV6Resonance(item) ? ["竞价稳健主池", "弱转强共振"] : ["竞价稳健主池"];
  }

  const tags = validTags(item);
  const fromTags = Array.from(new Set(tags.map((tag) => V5_TAG_LABELS[tag.toLowerCase()]).filter(Boolean)));
  if (fromTags.length > 0) return fromTags;
  if (Array.isArray(item.strategy_labels)) {
    const projected = Array.from(
      new Set(
        item.strategy_labels
          .filter((v): v is string => typeof v === "string")
          .map(projectV5Label)
          .filter((v): v is string => Boolean(v))
      )
    );
    if (projected.length > 0) return projected;
  }
  return ["历史竞价"];
}

export function leftAuctionShortStrategy(
  item: AuctionCandidateItem,
  version: AuctionScorerVersion
): string {
  const role = resolveAuctionRowRole(item, version);
  if (role === "locked_limit") return "一字";
  if (role === "sector_supplement") return "板块补充";
  if (role === "observation_low_open") return "低开观察";
  if (role === "observation") return "观察";
  if (version === "v6") {
    if (role !== "v6_main") return "观察";
    return hasV6Resonance(item) ? "稳健·弱转强" : "稳健";
  }
  for (const tag of validTags(item)) {
    const short = V5_SHORT_BY_TAG[tag.toLowerCase()];
    if (short) return short;
  }
  const firstLabel = auctionStrategyLabels(item, "v5")[0];
  return (firstLabel && V5_SHORT_BY_LABEL[firstLabel]) || "历史竞价";
}

export function resolveAuctionPlanSource(
  item: RoleInspectable
): { sourceStrategy: "r08_weak_to_strong" | "v6_steady"; sourceTag: string } | null {
  if (!isV6MainPoolCandidate(item)) return null;
  if (hasV6Resonance(item)) {
    return { sourceStrategy: "r08_weak_to_strong", sourceTag: "09:25 竞价弱转强" };
  }
  return { sourceStrategy: "v6_steady", sourceTag: "09:25 竞价精选" };
}

export interface LiveAuctionActionContext {
  matrix?: AuctionMatrixPayload | null;
  expectedDate?: string;
  isHistoricalView?: boolean;
  isPlaceholderData?: boolean;
  isError?: boolean;
  isCurrent?: boolean;
}

export function canRunLiveAuctionActions(ctx: LiveAuctionActionContext): boolean {
  const { matrix, expectedDate, isHistoricalView, isPlaceholderData, isError, isCurrent = true } = ctx;
  if (!matrix || isPlaceholderData || isError || !isCurrent) return false;
  if (matrix.scorer_version !== "v6") return false;
  if (matrix.is_historical_replay || isHistoricalView) return false;
  if (matrix.display_state === "corrupted_archive") return false;
  if (!isValidIsoDay(matrix.trade_date)) return false;
  if (!isValidIsoDay(expectedDate) || matrix.trade_date !== expectedDate) return false;
  return true;
}

export function verifyLiveMatrixFromCache(
  client: QueryClient,
  queryKey: QueryKey,
  selectedDate: string,
  expectedDate: string
): AuctionMatrixPayload | null {
  const query = client.getQueryCache().find({ queryKey, exact: true });
  if (!query) return null;
  const { state } = query;
  if (state.status !== "success" || state.error != null || state.fetchStatus === "fetching") return null;
  const data = state.data as AuctionMatrixPayload | undefined;
  const isHistorical = Boolean(selectedDate || data?.is_historical_replay);
  const ok = canRunLiveAuctionActions({
    matrix: data,
    expectedDate,
    isHistoricalView: isHistorical,
    isPlaceholderData: false,
    isError: false,
    isCurrent: isAuctionMatrixCurrent(client, data, selectedDate),
  });
  return ok && data ? data : null;
}

export function verifyLiveCandidateFromCache(
  client: QueryClient,
  queryKey: QueryKey,
  selectedDate: string,
  expectedDate: string,
  symbol: string
): AuctionCandidateItem | null {
  const live = verifyLiveMatrixFromCache(client, queryKey, selectedDate, expectedDate);
  if (!live) return null;
  const cand = (live.candidates ?? []).find((row) => row.symbol === symbol);
  return cand && isV6MainPoolCandidate(cand) ? cand : null;
}

export function verifyLeftAuctionRowFromCache(
  client: QueryClient,
  queryKey: QueryKey,
  expectedDay: string,
  symbol: string
): boolean {
  const q = client.getQueryCache().find({ queryKey, exact: true });
  if (!q || q.state.status !== "success" || q.state.error != null || q.state.fetchStatus === "fetching") {
    return false;
  }
  const latest = q.state.data as
    | {
        day?: string;
        scorer_version?: string;
        is_historical_replay?: boolean;
        display_state?: string;
        rows?: Array<{ symbol: string; item: AuctionCandidateItem | null }>;
      }
    | undefined;
  if (!latest || latest.scorer_version !== "v6" || latest.is_historical_replay) return false;
  if (latest.display_state === "corrupted_archive") return false;
  if (!isValidIsoDay(latest.day) || !isValidIsoDay(expectedDay) || latest.day !== expectedDay) return false;
  const hit = latest.rows?.find((r) => r.symbol === symbol)?.item;
  return Boolean(hit && isV6MainPoolCandidate(hit));
}

export function filterV6ImportCandidates(matrix?: AuctionMatrixPayload | null): AuctionCandidateItem[] {
  if (!matrix || matrix.scorer_version !== "v6") return [];
  return (matrix.candidates ?? [])
    .filter((row) => isV6MainPoolCandidate(row) && resolveAuctionQuantScore(row) != null)
    .sort((a, b) => (resolveAuctionQuantScore(b) ?? 0) - (resolveAuctionQuantScore(a) ?? 0))
    .slice(0, 20);
}

export function auctionImportSnapshotKey(
  day: string,
  matrix?: AuctionMatrixPayload | null,
  validSnapshot = false,
  isError = false
): string {
  return [
    day,
    matrix?.trade_date ?? "",
    matrix?.scorer_version ?? "",
    matrix?.display_state ?? "",
    matrix?.is_historical_replay ? "replay" : "live",
    validSnapshot ? "valid" : "readonly",
    isError ? "err" : "ok",
  ].join(":");
}
