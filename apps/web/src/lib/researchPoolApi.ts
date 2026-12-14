import type { ApiSelectionRef } from "@pgc-ai/api-contract";
import { saveMemberList } from "./memberChanges";
import { request } from "./httpClient";
import type { ResearchPoolItem } from "@/types/terminal";

export interface ResearchPoolTransitionPayload {
  version?: string;
  action:
    | "CONFIRM_ENTRY"
    | "MARK_EXITED"
    | "ELIMINATE"
    | "RESET_WATCH"
    | "SET_ENTRY_MODE"
    | "EVALUATE_V3";
  entry_price?: number;
  entry_mode?: "RIGHT_DIP" | "BREAKOUT_RETEST" | "AUC_CONFIRM";
  exit_reason?: string;
  mount_defense_alert?: boolean;
}

export const researchPoolApi = {
  getResearchPool: (token?: string | null) =>
    request<ResearchPoolItem[]>("/research-pool", { token }),
  addResearchPool: (
    token: string | null,
    symbols: string[],
    source_tag: string,
    opts?: { source_strategy?: string; planned_pct?: number; selection?: ApiSelectionRef }
  ) =>
    saveMemberList<ResearchPoolItem[]>("/research-pool/add", {
      method: "POST",
      token,
      body: JSON.stringify({
        symbols,
        source_tag,
        selection: opts?.selection,
        source_strategy: opts?.source_strategy ?? "",
        planned_pct: opts?.planned_pct,
      }),
    }),
  updateBattlePlanMeta: (
    token: string | null,
    symbol: string,
    payload: { version?: string; plan_status?: string; planned_pct?: number; alerts_mounted?: boolean }
  ) =>
    saveMemberList<ResearchPoolItem[]>(`/research-pool/${encodeURIComponent(symbol)}/meta`, {
      method: "PATCH",
      token,
      body: JSON.stringify(payload),
    }),
  auditBattlePlan: (token?: string | null) =>
    saveMemberList<{ audited: number; items: ResearchPoolItem[] }>("/research-pool/audit", {
      method: "POST",
      token,
    }),
  reanalyzeResearchPool: (token?: string | null) =>
    saveMemberList<ResearchPoolItem[]>("/research-pool/reanalyze", { method: "POST", token }),
  deleteResearchPool: (token: string | null, poolId: string, version?: string) =>
    saveMemberList<ResearchPoolItem[]>(`/research-pool/${encodeURIComponent(poolId)}` + (version?"?version="+encodeURIComponent(version):""), {
      method: "DELETE",
      token,
    }),
  transitionResearchPool: (
    token: string | null,
    poolId: string,
    payload: ResearchPoolTransitionPayload
  ) =>
    saveMemberList<ResearchPoolItem[]>(`/research-pool/${encodeURIComponent(poolId)}/transition`, {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    }),
};
