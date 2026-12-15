import type { WorkstationView } from "@/types/terminal";

export type PrimaryNavIconKey =
  | "watch"
  | "trade"
  | "agent"
  | "intel"
  | "screener"
  | "theme"
  | "echelon"
  | "review"
  | "atlas"
  | "us_options"
  | "us_flow"
  | "us_lab";

export interface PrimaryNavItem {
  id: WorkstationView;
  label: string;
  shortLabel: string;
  keyHint: string;
  iconKey: PrimaryNavIconKey;
  group?: "trade" | "monitor" | "review";
}

export const CN_NAV_ITEMS: PrimaryNavItem[] = [
  { id: "watch", label: "实盘看盘", shortLabel: "看盘", keyHint: "1", iconKey: "watch", group: "trade" },
  { id: "theme", label: "市场主线", shortLabel: "市场", keyHint: "2", iconKey: "theme", group: "trade" },
  {
    id: "screener",
    label: "选股策略",
    shortLabel: "选股",
    keyHint: "3",
    iconKey: "screener",
    group: "monitor",
  },
  { id: "agent", label: "AI 精选", shortLabel: "精选", keyHint: "4", iconKey: "agent", group: "monitor" },
  { id: "intel", label: "市场情报", shortLabel: "情报", keyHint: "0", iconKey: "intel", group: "monitor" },
  { id: "trade", label: "我的交易", shortLabel: "交易", keyHint: "5", iconKey: "trade", group: "review" },
  { id: "review", label: "盘后复盘", shortLabel: "复盘", keyHint: "6", iconKey: "review", group: "review" },
];

export const US_NAV_ITEMS: PrimaryNavItem[] = [
  {
    id: "us_options",
    label: "期权看盘",
    shortLabel: "期权",
    keyHint: "1",
    iconKey: "us_options",
  },
  {
    id: "us_flow",
    label: "异动雷达",
    shortLabel: "异动",
    keyHint: "2",
    iconKey: "us_flow",
  },
  {
    id: "us_lab",
    label: "策略沙盘",
    shortLabel: "沙盘",
    keyHint: "3",
    iconKey: "us_lab",
  },
  { id: "us_stocks", label: "核心正股", shortLabel: "正股", keyHint: "4", iconKey: "watch" },
  { id: "us_review", label: "美股复盘", shortLabel: "复盘", keyHint: "5", iconKey: "review" },
];
