import { auctionDisplayText } from "@/lib/displayText";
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

const V5_TAG_LABELS: Record<string, string> = {
  r08_weak_to_strong: "主线分歧弱转强",
  auction_hunter: "竞价精选",
  v6_steady: "竞价精选",
  r03_leader_relay: "主线龙头温和接力",
  r09_anti_nuke: "断板低开防核反抽",
};

const V5_SHORT_LABELS: Record<string, string> = {
  auction_hunter: "精选",
  v6_steady: "精选",
  r08_weak_to_strong: "弱转强",
  r03_leader_relay: "接力",
  r09_anti_nuke: "反抽",
};

function validTags(item: Pick<AuctionCandidateItem, "strategy_tags">): string[] {
  return Array.isArray(item.strategy_tags)
    ? item.strategy_tags.filter((tag): tag is string => typeof tag === "string" && tag.trim().length > 0)
    : [];
}

function sanitizeLegacyChinese(raw: string, version: AuctionScorerVersion): string {
  const cleaned = auctionDisplayText(raw);
  if (!cleaned) return "";
  const steadyName = version === "v6" ? "竞价稳健主池" : "竞价精选";
  return cleaned
    .replace(/竞价猎手抢筹/g, steadyName)
    .replace(/竞价猎手/g, steadyName);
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

export function isV6MainPoolCandidate(
  item: Pick<AuctionCandidateItem, "strategy_tags" | "is_observation" | "is_sector_supplement" | "verdict_tier">
): boolean {
  if (item.is_observation || item.is_sector_supplement || isLockedLimitItem(item)) return false;
  const tags = validTags(item);
  if (tags.includes("observation") || tags.includes("sector_supplement")) return false;
  const hasMainTag =
    tags.includes("v6_steady") || tags.includes("auction_hunter") || tags.includes("r08_weak_to_strong");
  if (tags.includes("r09_anti_nuke") && !hasMainTag) return false;
  return true;
}

export function auctionStrategyLabels(
  item: AuctionCandidateItem,
  version: AuctionScorerVersion = "v6"
): string[] {
  const tags = validTags(item);
  if (isLockedLimitItem(item)) return ["一字风向标"];
  if (item.is_sector_supplement) return ["板块领涨补充"];

  if (version === "v6") {
    if (item.is_observation) {
      return tags.includes("r09_anti_nuke") ? ["低开观察"] : ["竞价观察"];
    }
    const labels = ["竞价稳健主池"];
    const rawLabels = Array.isArray(item.strategy_labels)
      ? item.strategy_labels.filter((v): v is string => typeof v === "string")
      : [];
    const hasResonance =
      tags.includes("r08_weak_to_strong") ||
      rawLabels.some((lbl) => lbl.includes("弱转强共振") || lbl.includes("主线分歧弱转强"));
    if (hasResonance) labels.push("弱转强共振");
    return labels;
  }

  const fromTags = Array.from(new Set(tags.map((tag) => V5_TAG_LABELS[tag]).filter(Boolean)));
  if (fromTags.length > 0) return fromTags;
  if (Array.isArray(item.strategy_labels)) {
    const sanitized = Array.from(
      new Set(
        item.strategy_labels
          .filter((v): v is string => typeof v === "string")
          .map((lbl) => sanitizeLegacyChinese(lbl, "v5"))
          .filter(Boolean)
      )
    );
    if (sanitized.length > 0) return sanitized;
  }
  return ["历史竞价"];
}

export function leftAuctionShortStrategy(
  item: AuctionCandidateItem,
  version: AuctionScorerVersion
): string {
  const tags = validTags(item);
  if (isLockedLimitItem(item)) return "一字";
  if (item.is_sector_supplement) return "板块补充";
  if (version === "v6") {
    if (item.is_observation) return tags.includes("r09_anti_nuke") ? "低开观察" : "观察";
    return tags.includes("r08_weak_to_strong") ? "稳健·弱转强" : "稳健";
  }
  for (const tag of tags) {
    if (V5_SHORT_LABELS[tag]) return V5_SHORT_LABELS[tag];
  }
  return auctionStrategyLabels(item, "v5")[0] ?? "历史竞价";
}

export function resolveAuctionPlanSource(
  item: Pick<AuctionCandidateItem, "strategy_tags" | "is_observation" | "is_sector_supplement" | "verdict_tier">
): { sourceStrategy: "r08_weak_to_strong" | "v6_steady"; sourceTag: string } | null {
  if (!isV6MainPoolCandidate(item)) return null;
  const tags = validTags(item);
  if (tags.includes("r08_weak_to_strong")) {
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
  if (expectedDate && matrix.trade_date && matrix.trade_date !== expectedDate) return false;
  return true;
}

export function filterV6ImportCandidates(matrix?: AuctionMatrixPayload | null): AuctionCandidateItem[] {
  if (!matrix || matrix.scorer_version !== "v6") return [];
  return (matrix.candidates ?? [])
    .filter((row) => isV6MainPoolCandidate(row) && resolveAuctionQuantScore(row) != null)
    .sort((a, b) => (resolveAuctionQuantScore(b) ?? 0) - (resolveAuctionQuantScore(a) ?? 0))
    .slice(0, 20);
}

export function auctionImportSnapshotKey(day: string, matrix?: AuctionMatrixPayload | null): string {
  return [
    day,
    matrix?.trade_date ?? "",
    matrix?.scorer_version ?? "",
    matrix?.display_state ?? "",
    matrix?.is_historical_replay ? "replay" : "live",
  ].join(":");
}
