import type { MarketMode, WorkstationView } from "@/types/core";

export const VIEW_TO_PATH: Record<WorkstationView, string> = {
  watch: "/",
  theme: "/theme",
  screener: "/screener",
  agent: "/agent",
  review: "/review",
  trade: "/trade",
};

export const PATH_TO_VIEW: Record<string, WorkstationView> = {
  "/": "watch",
  "/theme": "theme",
  "/screener": "screener",
  "/agent": "agent",
  "/review": "review",
  "/trade": "trade",
};

export const VIEW_LABELS: Record<WorkstationView, string> = {
  watch: "实盘看盘",
  theme: "市场全景",
  screener: "选股策略",
  agent: "AI 情报室",
  review: "盘后复盘",
  trade: "计划与账本",
};

export function pathToView(pathname: string | null | undefined): WorkstationView {
  if (!pathname) return "watch";
  const normalized = pathname.length > 1 && pathname.endsWith("/") ? pathname.slice(0, -1) : pathname;
  return PATH_TO_VIEW[normalized] ?? "watch";
}

export function viewToPath(view: WorkstationView): string {
  return VIEW_TO_PATH[view] ?? "/";
}

export function marketModeForView(_view: WorkstationView): MarketMode {
  return "CN_A";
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

export function validTicker(value: unknown, market: MarketMode = "CN_A"): value is string {
  return (
    typeof value === "string" &&
    (market === "CN_A" ? /^\d{6}\.(?:SH|SZ|BJ)$/.test(value) : /^[A-Z]{1,6}(?:[.\-][A-Z])?$/.test(value))
  );
}
