import { isLocalDay } from "@/lib/decisionSource";
import { cnSession } from "@/lib/domesticSession";
import type { WorkstationView } from "@/types/terminal";

export const CN_FLIGHT_ACTS = [
  { id: "auction", time: "08:45", label: "早盘", shortLabel: "早盘", href: "/trade?tab=plan", keyHint: "1" },
  { id: "watch", time: "09:30", label: "盘中", shortLabel: "盘中", href: "/", keyHint: "2" },
  { id: "research", time: "策略", label: "选股与 AI", shortLabel: "选股", href: "/screener?mode=radar", keyHint: "3" },
  { id: "review", time: "15:00", label: "盘后", shortLabel: "盘后", href: "/review", keyHint: "4" },
] as const;

export type CnAct = (typeof CN_FLIGHT_ACTS)[number]["id"];
export type CnLocation = { act: CnAct };

export const CN_ACT_DESTINATIONS: Record<CnAct, ReadonlyArray<readonly [string, string, string]>> = {
  auction: [
    ["plan", "今日预案", "/trade?tab=plan"],
    ["auction", "09:25 竞价", "/screener?mode=auction"],
    ["briefs", "每日简报", "/agent?tab=briefs"],
  ],
  watch: [
    ["watch", "实盘看盘", "/"],
    ["overview", "今日总览", "/?panel=overview"],
    ["theme", "市场全景", "/theme"],
  ],
  research: [
    ["radar", "选股雷达", "/screener?mode=radar"],
    ["evolution", "策略进化", "/screener?mode=evolution"],
    ["agent", "AI 情报室", "/agent?tab=picks"],
  ],
  review: [
    ["review", "盘后复盘", "/review"],
    ["hotmoney", "游资龙虎榜", "/review?tab=hotmoney"],
    ["positions", "持仓与账本", "/trade?tab=positions"],
  ],
};

export function resolveCnAct(view: WorkstationView, search = ""): CnLocation {
  const params = new URLSearchParams(search);
  if (view === "trade") {
    const tab = (params.get("tab") ?? "").toLowerCase();
    const isLedgerLink =
      Boolean(params.get("record") || params.get("focusStock") || params.get("historyStock") || params.get("fill")) ||
      (tab !== "" && tab !== "plan" && tab !== "plans");
    return { act: isLedgerLink ? "review" : "auction" };
  }
  if (view === "screener") {
    return { act: params.get("mode") === "auction" ? "auction" : "research" };
  }
  if (view === "agent") {
    const tab = (params.get("tab") ?? "").toLowerCase();
    const mode = (params.get("mode") ?? "").toLowerCase();
    if (tab === "briefs" || mode === "brief" || mode === "briefs") return { act: "auction" };
    return { act: "research" };
  }
  if (view === "review") return { act: "review" };
  return { act: "watch" };
}

export function resolveCnDestination(view: WorkstationView, act: CnAct, search = ""): string {
  const params = new URLSearchParams(search);
  if (act === "auction") {
    if (view === "trade") return "plan";
    if (view === "screener") return "auction";
    if (view === "agent") return "briefs";
  }
  if (act === "research") {
    if (view === "agent") return "agent";
    return params.get("mode") === "evolution" ? "evolution" : "radar";
  }
  if (act === "review") {
    if (view === "trade") return "positions";
    return params.get("tab") === "hotmoney" ? "hotmoney" : "review";
  }
  return view;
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
