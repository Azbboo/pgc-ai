import { useTerminalStore } from "@/stores/useTerminalStore";
import { useResearchDrafts } from "@/stores/researchDrafts";
import { researchNotesApi, type ResearchHorizon, type ResearchNotebook } from "@/lib/researchNotesApi";
import { draftKey, type Filter } from "./notebookModel";
import { ResearchForm } from "./ResearchForm";

interface EntryProps {
  symbol: string;
  period: ResearchHorizon;
  common?: ResearchHorizon;
  makeCommon?: () => void;
  choosePeriod: (period: ResearchHorizon) => void;
  sourceEvidence?: string;
  evidence: string;
  saving: boolean;
  act: (run: (token: string) => Promise<ResearchNotebook>, message: string, after?: () => void) => Promise<void>;
  reset: () => void;
  setFilter: (filter: Filter) => void;
  onView: (view: "mine") => void;
}

export function NotebookEntry({
  symbol, period, common, makeCommon, choosePeriod, sourceEvidence, evidence, saving, act, reset, setFilter, onView,
}: EntryProps) {
  return (
    <ResearchForm
      key={draftKey(symbol, period)}
      symbol={symbol}
      horizon={period}
      keepPeriod={() => choosePeriod(period)}
      choosePeriod={choosePeriod}
      common={common}
      makeCommon={makeCommon}
      sourceEvidence={sourceEvidence}
      evidence={evidence}
      busy={saving}
      onSubmit={(e) => {
        e.preventDefault();
        const form = e.currentTarget;
        const data = new FormData(form);
        const text = (key: string) => String(data.get(key) ?? "").trim();
        const draft = {
          symbol,
          horizon: period,
          title: text("title"),
          thesis: text("thesis"),
          counter: text("counter"),
          evidence: text("evidence"),
          opposing: text("opposing"),
          references: useResearchDrafts.getState().bySymbol[draftKey(symbol, period)]?.sources?.map((s) => s.id) ?? [],
          deadline: text("deadline") || null,
        };
        const key = draftKey(symbol, period);
        const saved = useResearchDrafts.getState().bySymbol[key];
        void act(
          (t) => researchNotesApi.create(t, draft),
          "已存入个人档案",
          () => {
            const drafts = useResearchDrafts.getState();
            if (drafts.bySymbol[key] !== saved) return;
            drafts.remove(key);
            if (useTerminalStore.getState().activeSymbol !== symbol) return;
            reset();
            setFilter(period === "general" ? "all" : period);
            onView("mine");
          }
        );
      }}
    />
  );
}
