import type { WorkstationView } from "@/types/terminal";

export type PrimaryNavIconKey =
  | "watch"
  | "agent"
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
  {
    id: "watch",
    label: "实盘看盘",
    shortLabel: "看盘",
    keyHint: "1",
    iconKey: "watch",
    group: "trade",
  },
  {
    id: "agent",
    label: "情报作战室",
    shortLabel: "情报",
    keyHint: "2",
    iconKey: "agent",
    group: "trade",
  },
  {
    id: "screener",
    label: "选股入池",
    shortLabel: "选股",
    keyHint: "3",
    iconKey: "screener",
    group: "monitor",
  },
  {
    id: "theme",
    label: "题材异动",
    shortLabel: "题材",
    keyHint: "4",
    iconKey: "theme",
    group: "monitor",
  },
  {
    id: "echelon",
    label: "连板梯队",
    shortLabel: "梯队",
    keyHint: "5",
    iconKey: "echelon",
    group: "monitor",
  },
  {
    id: "review",
    label: "盘后复盘",
    shortLabel: "复盘",
    keyHint: "6",
    iconKey: "review",
    group: "review",
  },
  {
    id: "atlas",
    label: "产业全景",
    shortLabel: "全景",
    keyHint: "7",
    iconKey: "atlas",
    group: "review",
  },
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
];
