import type { WorkstationView } from "@/types/core";

export const VIEW_TO_PATH: Record<WorkstationView, string> = {
  watch: "/",
  screener: "/screener",
  theme: "/theme",
  echelon: "/echelon",
  review: "/review",
};

export const PATH_TO_VIEW: Record<string, WorkstationView> = {
  "/": "watch",
  "/screener": "screener",
  "/theme": "theme",
  "/echelon": "echelon",
  "/review": "review",
};

export function pathToView(pathname: string | null | undefined): WorkstationView {
  if (!pathname) return "watch";
  const normalized = pathname.length > 1 && pathname.endsWith("/") ? pathname.slice(0, -1) : pathname;
  return PATH_TO_VIEW[normalized] ?? "watch";
}

export function viewToPath(view: WorkstationView): string {
  return VIEW_TO_PATH[view] ?? "/";
}
