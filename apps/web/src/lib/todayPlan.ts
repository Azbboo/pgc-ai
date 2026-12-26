import type {
  ApiFormalPlanRef, ApiTodayPlanDecision, ApiTodayPlanDeskPayload, ApiTodayPlanEdit,
  ApiTodayPlanMutationReceipt, ApiTodayPlanQuickAdd,
} from "@pgc-ai/api-contract";
import { queryOptions, type QueryClient } from "@tanstack/react-query";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { isReadOnlySession } from "./authSession";
import { request } from "./httpClient";
import { publishMemberChange } from "./memberChanges";

const base = "/plans/today-desk";
export function todayPlanQuery(owner: string, token: string, day: string | null = null) {
  return queryOptions({
    queryKey: ["today-plan-desk", owner, day] as const,
    queryFn: ({ signal }) => request<ApiTodayPlanDeskPayload>(
      base + (day ? "?day=" + encodeURIComponent(day) : ""), { token, signal, cache: "no-store" }
    ),
    staleTime: 10_000,
    retry: false,
  });
}

export type DeskChange =
  | { kind: "add"; body: ApiTodayPlanQuickAdd }
  | { kind: "levels"; symbol: string; body: ApiTodayPlanEdit }
  | { kind: "decision"; symbol: string; body: ApiTodayPlanDecision }
  | { kind: "remove"; symbol: string; archive?: ApiFormalPlanRef[] };

export function deskRequest(change: DeskChange) {
  const path = change.kind === "add" ? "/quick-add" : "/" + encodeURIComponent(change.symbol);
  const tail = change.kind === "decision" ? "/ai-decision" : change.kind === "levels" ? "/levels"
    : change.kind === "remove" && change.archive
      ? "?archive_formal=true&formal_revisions=" + encodeURIComponent(
          change.archive.map(({ plan_id, revision }) => plan_id + ":" + revision).join(",")
        ) : "";
  const method = change.kind === "remove" ? "DELETE" : change.kind === "levels" ? "PATCH" : "POST";
  return { path: base + path + tail, method, body: "body" in change ? JSON.stringify(change.body) : undefined };
}

export async function changeTodayPlan(client: QueryClient, owner: string, change: DeskChange) {
  const auth = useAuthStore.getState();
  const state = useTerminalStore.getState();
  if (isReadOnlySession(owner, auth.accessToken) || owner !== auth.authUser?.user_id ||
    state.privacyMode || state.hideSymbols || state.hideResearch || state.marketMode !== "CN_A") {
    throw Error("请核对当前账户和隐私设置");
  }
  const { path, ...options } = deskRequest(change);
  const receipt = await request<ApiTodayPlanMutationReceipt>(path, { ...options, token: auth.accessToken });
  if (auth.generation !== useAuthStore.getState().generation) throw Error("账户已切换");
  if (change.kind === "remove") {
    const current = useTerminalStore.getState();
    current.setSopFields({ sopPicks: current.sopPicks.filter((s) => s.toUpperCase() !== change.symbol) });
    current.setResearchPool(current.researchPool.filter((p) => p.symbol !== change.symbol));
  }
  publishMemberChange(owner, "plans");
  publishMemberChange(owner, "book");
  // TerminalShell applies this validated bundle to the pool, slots and editable review notes.
  const bundle = { queryKey: ["user", "session-bundle", owner] };
  const desk = { queryKey: ["today-plan-desk", owner] };
  await Promise.all([client.cancelQueries(bundle), client.cancelQueries(desk)]);
  void client.invalidateQueries(bundle);
  for (const key of ["personal-plans", "plan-history", "trade-journal", "close-preparation"])
    void client.invalidateQueries({ queryKey: [key, owner] });
  await client.invalidateQueries(desk);
  if (auth.generation !== useAuthStore.getState().generation) throw Error("账户已切换");
  return receipt;
}
