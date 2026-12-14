import type { RiskBookResponse } from "@/types/core";

export interface BookBase {
  owner: string;
  revision: number;
  regime: string;
  theme: string;
  picks: string[];
}

interface BookDraft {
  bookBase: BookBase | null;
  sopPicks: string[];
  sopRegime: string;
  sopTheme: string;
}

/** A refresh in another window can arrive during typing, or after a newer local save. */
export function mergeBook(st: BookDraft, rb: RiskBookResponse) {
  const last = st.bookBase;
  if (last && (last.owner !== rb.user_id || last.revision > rb.revision)) return {};
  const editedRegime = st.sopRegime !== (last?.regime ?? "") && st.sopRegime !== rb.sop_regime;
  const editedTheme = st.sopTheme !== (last?.theme ?? "") && st.sopTheme !== rb.sop_theme;
  const prior = last?.picks ?? [];
  const pending = st.sopPicks.filter(v => !prior.includes(v));
  const removed = new Set(prior.filter(v => !st.sopPicks.includes(v)));
  return {
    bookBase: {
      owner: rb.user_id, revision: rb.revision,
      regime: editedRegime ? (last?.regime ?? "") : rb.sop_regime,
      theme: editedTheme ? (last?.theme ?? "") : rb.sop_theme,
      picks: rb.sop_picks,
    },
    sopRegime: editedRegime ? st.sopRegime : rb.sop_regime,
    sopTheme: editedTheme ? st.sopTheme : rb.sop_theme,
    sopPicks: Array.from(new Set([...rb.sop_picks.filter(v => !removed.has(v)), ...pending])),
    slots: rb.slots,
    tradeLogs: rb.trade_logs,
  };
}

export function reviewEdits(st: BookDraft) {
  const base = st.bookBase;
  if (!base) throw new Error("请等待个人计划载入后再保存");
  return {
    kind: "notes" as const,
    previous_regime: base.regime, previous_theme: base.theme,
    regime: st.sopRegime, theme: st.sopTheme,
    add: st.sopPicks.filter(v => !base.picks.includes(v)),
    remove: base.picks.filter(v => !st.sopPicks.includes(v)),
  };
}
