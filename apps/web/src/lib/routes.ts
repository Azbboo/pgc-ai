import type { MarketMode, WorkstationView } from "@/types/core";

export const VIEW_TO_PATH: Record<WorkstationView, string> = {
  watch: "/",
  agent: "/agent",
  screener: "/screener",
  theme: "/theme",
  echelon: "/echelon",
  review: "/review",
  atlas: "/atlas",
  us_options: "/us/options",
  us_flow: "/us/flow",
  us_lab: "/us/lab",
  us_stocks: "/us/stocks",
  us_review: "/us/review",
};

export const PATH_TO_VIEW: Record<string, WorkstationView> = {
  "/": "watch",
  "/agent": "agent",
  "/intel": "agent",
  "/screener": "screener",
  "/theme": "theme",
  "/echelon": "echelon",
  "/review": "review",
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
  agent: "情报作战室",
  screener: "选股入池",
  theme: "题材异动",
  echelon: "连板梯队",
  review: "盘后复盘",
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
