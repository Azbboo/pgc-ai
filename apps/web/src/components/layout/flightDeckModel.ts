import { isLocalDay } from "@/lib/decisionSource";
import { cnSession } from "@/lib/domesticSession";
import { VIEW_LABELS, viewToPath } from "@/lib/routes";
import type { WorkstationView } from "@/types/terminal";
import { US_NAV_ITEMS } from "./navItems";

export const CN_FLIGHT_ACTS = [
  { id: "auction", time: "08:45", label: "早盘竞价", shortLabel: "竞价", href: "/screener?mode=auction", keyHint: "1" },
  { id: "watch", time: "09:30", label: "盘中看盘", shortLabel: "看盘", href: "/", keyHint: "2" },
  { id: "research", time: "策略", label: "选股策略", shortLabel: "策略", href: "/screener", keyHint: "3" },
  { id: "review", time: "15:00", label: "盘后复盘", shortLabel: "复盘", href: "/review", keyHint: "4" },
] as const;

export const US_FLIGHT_ACTS = US_NAV_ITEMS.map((item) => ({
  ...item,
  href: viewToPath(item.id),
  label: item.id === "us_options" ? "期权链" : item.label,
}));

export type CnAct = (typeof CN_FLIGHT_ACTS)[number]["id"];
export type CnLocation = { act: CnAct; specialistLabel?: string };

const personal = [
  { mode: "study", label: "研究任务" },
  { mode: "library", label: "资料库" },
  { mode: "methods", label: "个人方法" },
  { mode: "memory", label: "记忆与纪律" },
];
const clips = { label: "观点剪藏", href: "/review?tab=clips" };
const circle = { label: "圈内分享", href: "/research?tab=circle" };

export const PERSONAL_RESEARCH_LINKS = [
  ...personal.map(({ mode, label }) => ({ label, href: "/agent?mode=" + mode })),
  { label: "个股研究", href: "/research" }, circle, clips,
];

export const TOOLBOX_GROUPS = [
  {
    title: "盘面切片",
    items: (["atlas", "replay"] as const).map((id) => ({
      label: VIEW_LABELS[id], href: viewToPath(id),
    })),
  },
  {
    title: "个人投研库",
    items: PERSONAL_RESEARCH_LINKS,
  },
];

export function toolHref(path: string, symbol: string | null) {
  return path === "/replay" && symbol ? path + "?focus=" + encodeURIComponent(symbol) : path;
}

export function resolveCnAct(view: WorkstationView, search = ""): CnLocation {
  if (view === "plan") return { act: "auction" };
  const params = new URLSearchParams(search);
  if (view === "screener" && params.get("mode") === "auction") return { act: "auction" };
  if (view === "review" && params.get("tab") === "clips") return { act: "review", specialistLabel: clips.label };
  if (view === "review" || view === "trade") return { act: "review" };
  if (view === "atlas" || view === "replay")
    return { act: "watch", specialistLabel: VIEW_LABELS[view] };
  if (view === "research")
    return { act: "research", specialistLabel: params.get("tab") === "circle" ? circle.label : "个股研究" };
  if (view === "screener" || view === "intel") return { act: "research" };
  if (view === "agent") {
    const specialist = personal.find((item) => item.mode === params.get("mode"));
    return specialist ? { act: "research", specialistLabel: specialist.label } : { act: "research" };
  }
  return { act: "watch" };
}

// An unresolved cutoff is still historical. Never show a live clock until it is cleared.
export function historicalStamp(day: string | null) {
  return day ? (isLocalDay(day) ? day.slice(5) : "待核") : null;
}

function phaseLabel(minute: number, trading: boolean) {
  if (!trading) return "休市研究";
  if (minute < 555) return "盘前准备";
  if (minute < 566) return "集合竞价";
  if (minute < 570) return "盘前准备";
  if (minute < 690) return "早盘交易";
  if (minute < 780) return "午间休市";
  if (minute < 900) return "午盘交易";
  return "盘后复盘";
}

export function cnFlightPhase(now = new Date()) {
  const { state, minute } = cnSession(now);
  const isTradingDay = state === "trading";
  let liveAct: CnAct = "research";
  if (isTradingDay && minute >= 510) {
    liveAct = minute < 566 ? "auction" : minute <= 901 ? "watch" : "review";
  }
  const progressPct = isTradingDay ? Math.min(100, Math.max(0, ((minute - 525) / 375) * 100)) : null;
  return {
    isTradingDay,
    liveAct,
    pulseAuction: isTradingDay && minute >= 555 && minute < 566,
    progressPct,
    phaseLabel: phaseLabel(minute, isTradingDay),
  };
}
