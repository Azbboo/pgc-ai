import type { MarketMode, WorkstationView } from "@/types/core";

export const VIEW_TO_PATH: Record<WorkstationView, string> = {
  watch: "/",
  plan: "/plan",
  trade: "/trade",
  research: "/research",
  agent: "/agent",
  intel: "/intel",
  screener: "/screener",
  theme: "/theme",
  echelon: "/echelon",
  review: "/review",
  replay: "/replay",
  atlas: "/atlas",
  us_options: "/us/options",
  us_flow: "/us/flow",
  us_lab: "/us/lab",
  us_stocks: "/us/stocks",
  us_review: "/us/review",
};

export const PATH_TO_VIEW: Record<string, WorkstationView> = {
  "/": "watch",
  "/plan": "plan",
  "/trade": "trade",
  "/research": "research",
  "/agent": "agent",
  "/intel": "intel",
  "/screener": "screener",
  "/theme": "theme",
  "/echelon": "echelon",
  "/review": "review",
  "/replay": "replay",
  "/atlas": "atlas",
  "/us": "us_options",
  "/us/options": "us_options",
  "/us/flow": "us_flow",
  "/us/lab": "us_lab",
  "/us/stocks": "us_stocks",
  "/us/review": "us_review",
};

export const VIEW_LABELS: Record<WorkstationView, string> = {
  watch: "实盘看盘",
  plan: "今日预案",
  trade: "我的交易",
  research: "个股研究",
  agent: "AI 精选",
  intel: "市场情报",
  screener: "选股策略",
  theme: "市场主线",
  echelon: "连板梯队",
  review: "盘后复盘",
  replay: "强弱回放",
  atlas: "产业全景",
  us_options: "美股期权",
  us_flow: "异动雷达",
  us_lab: "策略沙盘",
  us_stocks: "美股正股",
  us_review: "美股复盘",
};

export function pathToView(pathname: string | null | undefined): WorkstationView {
  if (!pathname) return "watch";
  const normalized = pathname.length > 1 && pathname.endsWith("/") ? pathname.slice(0, -1) : pathname;
  return PATH_TO_VIEW[normalized] ?? "watch";
}

export function viewToPath(view: WorkstationView): string {
  return VIEW_TO_PATH[view] ?? "/";
}

export function isUsView(view: WorkstationView): boolean {
  return view.startsWith("us_");
}

export function isUsPath(pathname: string | null | undefined): boolean {
  if (!pathname) return false;
  return pathname === "/us" || pathname.startsWith("/us/");
}

export function marketModeForView(view: WorkstationView): MarketMode {
  return isUsView(view) ? "US" : "CN_A";
}

export function isAccountPath(pathname: string | null | undefined): boolean {
  if (!pathname) return false;
  return pathname === "/account" || pathname.startsWith("/account/");
}

export function isAdminPath(pathname: string | null | undefined): boolean {
  if (!pathname) return false;
  return pathname === "/admin" || pathname.startsWith("/admin/");
}

export function isAboutPath(pathname: string | null | undefined): boolean {
  if (!pathname) return false;
  return pathname === "/about" || pathname.startsWith("/about/");
}

export function validTicker(value: unknown, market: MarketMode): value is string {
  return (
    typeof value === "string" &&
    (market === "CN_A" ? /^\d{6}\.(?:SH|SZ|BJ)$/.test(value) : /^[A-Z]{1,6}(?:[.\-][A-Z])?$/.test(value))
  );
}

export function instrumentKey(view?: WorkstationView) {
  return view && isUsView(view) && view !== "us_review" ? "us" : "symbol";
}
