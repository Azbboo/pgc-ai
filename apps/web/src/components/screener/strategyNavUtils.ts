import type { StrategyArenaSummaryItem, StrategyCategoryMeta, StrategyId } from "@/types/screener";

export const DEFAULT_STRATEGY_CATEGORIES: StrategyCategoryMeta[] = [
  { key: "auction", label: "早盘竞价", order: 1, default_collapsed: false },
  { key: "breakout", label: "盘中突破打板", order: 2, default_collapsed: false },
  { key: "pullback", label: "分歧反包低吸", order: 3, default_collapsed: false },
  { key: "trend_rotation", label: "趋势轮动（波段）", order: 4, default_collapsed: false },
  { key: "flow", label: "资金共振", order: 5, default_collapsed: false },
  { key: "observation", label: "观察位策略", order: 6, default_collapsed: true },
];

export interface StrategyCategoryGroup {
  key: string;
  label: string;
  order: number;
  defaultCollapsed: boolean;
  items: StrategyArenaSummaryItem[];
}

export function suitabilityRank(suitability: string): number {
  if (suitability === "今日主推") return 4;
  if (suitability === "适度参与") return 3;
  if (suitability === "轻仓观察") return 2;
  if (suitability === "慎出手") return 1;
  return 0;
}

export function suitabilityPillClass(tone: "up" | "gold" | "optic" | "down"): string {
  if (tone === "up") return "bg-up/15 text-up border-up/40";
  if (tone === "gold") return "bg-gold/15 text-gold border-gold/40";
  if (tone === "down") return "bg-down/15 text-down border-down/40";
  return "bg-optic/15 text-optic border-optic/40";
}

export function sortStrategiesForSidebar(items: StrategyArenaSummaryItem[]): StrategyArenaSummaryItem[] {
  return [...items].sort((a, b) => {
    const obsDiff = Number(Boolean(a.is_observation_demoted)) - Number(Boolean(b.is_observation_demoted));
    if (obsDiff !== 0) return obsDiff;
    const rankDiff = suitabilityRank(b.suitability) - suitabilityRank(a.suitability);
    if (rankDiff !== 0) return rankDiff;
    const hitDiff = (b.today_hit_count ?? 0) - (a.today_hit_count ?? 0);
    if (hitDiff !== 0) return hitDiff;
    return b.win_rate - a.win_rate;
  });
}

export function buildStrategySidebarModel(params: {
  strategies: StrategyArenaSummaryItem[];
  categories?: StrategyCategoryMeta[];
  pinnedIds: StrategyId[];
  query: string;
  onlyRecommended: boolean;
}): {
  pinnedItems: StrategyArenaSummaryItem[];
  groups: StrategyCategoryGroup[];
  totalMatched: number;
} {
  const { strategies, categories, pinnedIds, query, onlyRecommended } = params;
  const cleanQ = query.trim().toLowerCase();

  const filtered = strategies.filter((s) => {
    if (onlyRecommended && s.suitability !== "今日主推") return false;
    if (!cleanQ) return true;
    const hay = `${s.name} ${s.short_name} ${s.tagline} ${s.category_label ?? ""}`.toLowerCase();
    return hay.includes(cleanQ);
  });

  const pinnedSet = new Set(pinnedIds);
  const pinnedItems = sortStrategiesForSidebar(
    filtered.filter((s) => pinnedSet.has(s.strategy_id))
  );

  const catList = categories && categories.length > 0 ? categories : DEFAULT_STRATEGY_CATEGORIES;
  const catMap = new Map<string, StrategyCategoryMeta>();
  for (const c of catList) catMap.set(c.key, c);

  const bucket = new Map<string, StrategyArenaSummaryItem[]>();
  for (const s of filtered) {
    const key = s.is_observation_demoted ? "observation" : (s.category || "pullback");
    const arr = bucket.get(key) ?? [];
    arr.push(s);
    bucket.set(key, arr);
  }

  const groups: StrategyCategoryGroup[] = [];
  for (const [key, items] of bucket.entries()) {
    const meta = catMap.get(key) ?? {
      key,
      label: items[0]?.category_label || "其他策略",
      order: items[0]?.category_order ?? 99,
      default_collapsed: key === "observation",
    };
    groups.push({
      key: meta.key,
      label: meta.label,
      order: meta.order,
      defaultCollapsed: Boolean(meta.default_collapsed),
      items: sortStrategiesForSidebar(items),
    });
  }

  groups.sort((a, b) => a.order - b.order);
  return { pinnedItems, groups, totalMatched: filtered.length };
}
