import type { AdvisorPreferences } from "@/types/tradingAgent";

export const tiers = [
  ["SMALL", "小额"],
  ["MID", "中等"],
  ["LARGE", "大额"],
] as const;
const settings = [
  ["capital_tier", "资金规模"],
  ["max_single_pos_pct", "单只上限"],
  ["auto_sync_enabled", "盘后同步"],
  ["sync_watchlist", "自选精选"],
  ["sync_research_pool", "待买预案候选"],
  ["sync_review_plan", "复盘备选"],
  ["watchlist_retention_days", "自选保留"],
] as const;
type Key = keyof AdvisorPreferences;
export type ProfileForm = Omit<AdvisorPreferences, "max_single_pos_pct"> & { max_single_pos_pct: string };
export function profileForm(value: AdvisorPreferences): ProfileForm {
  return {
    capital_tier: value.capital_tier,
    max_single_pos_pct: String(value.max_single_pos_pct),
    auto_sync_enabled: value.auto_sync_enabled,
    sync_watchlist: value.sync_watchlist,
    sync_research_pool: value.sync_research_pool,
    sync_review_plan: value.sync_review_plan,
    watchlist_retention_days: value.watchlist_retention_days,
  };
}
function printed(data: AdvisorPreferences, key: Key) {
  if (key === "capital_tier") return tiers.find(([id]) => id === data[key])?.[1] ?? "未设置";
  if (key === "max_single_pos_pct") return Number.isFinite(data[key]) ? data[key] + "%" : "未设置";
  if (key === "watchlist_retention_days") return data[key] + " 个交易日";
  return data[key] ? "开" : "关";
}
export function differences(before: AdvisorPreferences, after: AdvisorPreferences) {
  return settings
    .filter(([key]) => before[key] !== after[key])
    .map(([key, label]) => ({ key, label, old: printed(before, key), next: printed(after, key) }));
}

export function checkProfile(current: AdvisorPreferences, form: ProfileForm) {
  const value = { ...form, max_single_pos_pct: Number(form.max_single_pos_pct.trim()) };
  const changed = differences(current, value);
  const permission =
    value.auto_sync_enabled &&
    changed.some(
      (c) =>
        c.key === "auto_sync_enabled" || c.key.startsWith("sync_") || c.key === "watchlist_retention_days"
    );
  let error = "";
  if (
    !/^(?:\d{1,2}(?:\.\d{1,2})?|\.\d{1,2})$/.test(form.max_single_pos_pct.trim()) ||
    value.max_single_pos_pct > 50
  )
    error = "请填写 0 到 50 之间的数，最多两位小数";
  else if (
    !Number.isInteger(value.watchlist_retention_days) ||
    value.watchlist_retention_days < 1 ||
    value.watchlist_retention_days > 7
  )
    error = "请选择保留 1 至 7 个交易日";
  else if (
    value.auto_sync_enabled &&
    !(value.sync_watchlist || value.sync_research_pool || value.sync_review_plan)
  )
    error = "请选择至少一个接收位置，或关闭同步";
  return { value, changed, permission, error };
}
