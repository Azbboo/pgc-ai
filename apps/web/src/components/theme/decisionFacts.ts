import type {
  SectorCoreLeader,
  SectorTrendLeader,
  SectorLevelKey,
  SectorResonanceItem,
} from "@/lib/sectorResonanceApi";
import { withFilters } from "./discoveryRoute";

export type Scope = Pick<SectorResonanceItem, "trade_date" | "sector_code" | "level">;
export type Gate = { condition: string; state: "pass" | "unknown" | "miss"; actual: string };
type Change = { symbol: string; name: string; change: "进入" | "退出" };
export type Assessment = Scope & {
  sector_name: string;
  archived: boolean;
  member_date: string | null;
  member_total: number;
  member_count: number;
  phase: string;
  published_at: string | null;
  prior_phase: string | null;
  prior_day: string | null;
  digest: string;
  rank_today: number;
  resonance_score: number;
  summary: { short: string; trend: string; flow: string; conflict: string | null };
  decision: { early: Gate[]; confirmed: Gate[]; version: string };
  core_leaders: SectorCoreLeader[];
  changes: Change[];
  trend_leaders?: SectorTrendLeader[];
  trend_changes?: Change[];
  trend_count?: number;
  trend_comparable?: number;
} & Connections;

export type Relation = {
  level: SectorLevelKey;
  code: string;
  name: string;
  overlap: number;
  covered: number;
  total: number;
  date: string | null;
  source: string;
  inference: string;
  examples: string[];
  mentions: { event: number; symbols: string[] }[];
  path: { parent: string; child: string; tier: string; stage: string } | null;
};
export type Connections = {
  related: Relation[];
  events: {
    title: string;
    source: string;
    url: string;
    published: string;
    first_seen: string;
    basis: string;
    symbols: string[];
  }[];
  connection_total: number;
  connection_counts: Record<SectorLevelKey, number>;
  examples: Record<string, string>;
};
export type ConnectionPage = Scope & Connections & { offset: number; has_more: boolean };
export type SectorRef = Scope & { sector_name: string };

export const sectorLabels: Record<SectorLevelKey, string> = {
  CONCEPT: "题材",
  INDUSTRY: "行业",
  SUPER: "大类",
};

export const outcomeNames = {
  follow: "加入观察",
  confirmed: "确认有效",
  invalid: "线索失效",
  miss: "漏判",
  false: "误判",
};
export const reasonNames = {
  coverage: "数据缺失",
  threshold: "条件未达",
  rotation: "轮动变化",
  evidence: "新增证据",
  other: "其他",
};
export type CaseForm = { outcome: keyof typeof outcomeNames; reason: keyof typeof reasonNames; note: string };
export type Entry = Scope & CaseForm & { revision: number; snapshot: Assessment; recorded_at: string };

export function scopeOf({ trade_date, level, sector_code }: Scope): Scope {
  return { trade_date, level, sector_code };
}
export const decisionUrl = (scope: Scope) => withFilters("/themes/decision", scopeOf(scope));
export const caseUrl = "/user/workspace/sector-cases";
export const detailHref = (level: SectorLevelKey, code: string, day: string) =>
  withFilters("/theme", { panel: "detail", level, sector: code, pick: code, day });

export function gateStatus(items: Gate[]) {
  if (!items.length) return "待补资料";
  if (items.some((i) => i.state === "miss")) return "未入选";
  if (items.some((i) => i.state === "unknown")) return "待补资料";
  return "符合条件";
}

export function formatTime(at: string) {
  const d = new Date(at);
  if (!Number.isFinite(d.getTime())) return "时间待补";
  return new Intl.DateTimeFormat("zh-CN", {
    timeZone: "Asia/Shanghai",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(d);
}
