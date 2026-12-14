import type { ApiResearchEvent, ApiSummaryFeed } from "@pgc-ai/api-contract";
import { request } from "@/lib/httpClient";

export type ResearchHorizon = "general" | "short" | "trend";

export type ResearchPreferences = {
  horizon: ResearchHorizon;
  revision: number;
  depth: "auto" | "quick" | "standard" | "deep";
  style: "general" | "fast" | "leader" | "trend" | "industry" | "quant" | "risk" | "custom";
  framework: string;
  memory: boolean;
  discipline: boolean;
};
export type ThesisState = "new" | "supported" | "stronger" | "diverged" | "weaker" | "refuted" | "unresolved";
export type ResearchEvent = ApiResearchEvent & {
  origin: "public" | "plan" | "signal" | "note";
  detail?: string;
};
export type Timeline = { symbol: string; until: string; events: ResearchEvent[]; truncated: boolean };
export type ThesisChange = {
  from_revision?: number;
  state: ThesisState;
  revision: number;
  reason: string;
  draft: ResearchNoteDraft;
};
export type ThesisVersion = ThesisChange & { recorded_at: string; sources: ResearchEvent[] };

export type ResearchNoteDraft = {
  horizon?: ResearchHorizon;
  symbol: string;
  title: string;
  thesis: string;
  counter: string;
  opposing?: string;
  references?: string[];
  evidence: string;
  deadline: string | null;
};

export type ShareDraft = { title: string; summary: string };

export type ShareScope = { scope: "members" | "circle"; members: string[] };
export type ShareReceipt = ShareDraft &
  ShareScope & {
    id: string;
    note_id: string;
    shared_at: string;
    revoked_at: string | null;
  };

export type ResearchCheck = {
  active: boolean;
  status: "waiting" | "updated" | "due" | "stopped";
  as_of: string | null;
  evidence: string;
};

export type CloseObservation = {
  as_of: string;
  evidence: string;
  checked_at: string | null;
  status: "updated" | "due" | "archived";
  close: number | null;
  prev_close: number | null;
  change_pct: number | null;
};

export type ResearchNote = ResearchNoteDraft & {
  current_name?: string | null;
  history_count?: number;
  sources?: ResearchEvent[];
  revision?: number;
  state?: ThesisState;
  updated_at?: string;
  last_attempt?: {
    as_of: string | null;
    checked_at: string;
    issue: "missing_stock" | "invalid_close" | "no_snapshot" | "history_unavailable" | null;
  } | null;
  id: string;
  created_at: string;
  shared: ShareDraft | null;
  share_id?: string | null;
  share_members?: string[];
  tracking: ResearchCheck | null;
};

export type SharedResearchNote = ShareDraft & {
  id: string;
  shared_at: string;
  mine: boolean;
};

export type ResearchNotebook = {
  notes: ResearchNote[];
  shared: SharedResearchNote[];
};

const base = "/user/research-notes";
function post(token: string, path: string, body: object) {
  return request<ResearchNotebook>(base + path + "?include_shared=false", {
    token,
    method: "POST",
    body: JSON.stringify(body),
  });
}

export const researchNotesApi = {
  list(token: string, signal?: AbortSignal) {
    return request<ResearchNotebook>(base + "?include_shared=false", { token, signal });
  },
  feed(token: string, audience: "all" | "circle" | "direct", page: number, signal: AbortSignal) {
    const params = new URLSearchParams({ audience, offset: String(page * 20), limit: "20" });
    return request<ApiSummaryFeed>(base + "/shares/feed?" + params, { token, signal });
  },
  preferences(token: string, signal: AbortSignal) {
    return request<ResearchPreferences>(base + "/preferences", { token, signal });
  },
  savePreferences(token: string, preferences: ResearchPreferences) {
    return request<ResearchPreferences>(base + "/preferences", {
      token,
      method: "PUT",
      body: JSON.stringify(preferences),
    });
  },
  versions(token: string, id: string, signal: AbortSignal, before?: number) {
    return request<ThesisVersion[]>(
      base + "/" + encodeURIComponent(id) + "/versions" + (before ? "?before=" + before : ""),
      { token, signal }
    );
  },
  update(token: string, id: string, change: ThesisChange) {
    return post(token, "/" + encodeURIComponent(id) + "/versions", change);
  },
  events(token: string | null | undefined, symbol: string, since: string, signal: AbortSignal, day?: string) {
    const query = new URLSearchParams({ symbol, since, ...(day ? { day } : {}) });
    return request<Timeline>(base + "/events?" + query, { token: token || undefined, signal });
  },
  checks(token: string, id: string, offset: number, signal: AbortSignal) {
    const path = base + "/" + encodeURIComponent(id) + "/checks?limit=8&offset=" + offset;
    return request<{ total: number; checks: CloseObservation[] }>(path, { token, signal });
  },
  create(token: string, draft: ResearchNoteDraft) {
    return post(token, "", draft);
  },
  shares(token: string, signal: AbortSignal) {
    return request<{ items: ShareReceipt[] }>(base + "/shares/history", { token, signal });
  },
  share(
    token: string,
    id: string,
    draft: ShareDraft | null,
    target?: ShareScope,
    expectedId?: string | null
  ) {
    return post(token, "/" + encodeURIComponent(id) + "/share", {
      draft,
      ...target,
      expected_share_id: expectedId,
    });
  },
  track(token: string, id: string, active: boolean) {
    return post(token, "/" + encodeURIComponent(id) + "/track", { active });
  },
};
