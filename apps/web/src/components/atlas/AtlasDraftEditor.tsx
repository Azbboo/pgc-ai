import type { Dispatch, SetStateAction } from "react";
import { Compass, Globe2, Plus, Search, Trash2, X } from "lucide-react";
import type { MarketSearchHit, PanoramicDraftPart, PanoramicTrackDraft } from "@/types/terminal";

interface AtlasDraftEditorProps {
  draft: PanoramicTrackDraft;
  setDraft: Dispatch<SetStateAction<PanoramicTrackDraft | null>>;
  searchingPartIdx: number | null;
  setSearchingPartIdx: (idx: number | null) => void;
  stockQuery: string;
  setStockQuery: (query: string) => void;
  stockHits: MarketSearchHit[];
  setStockHits: (hits: MarketSearchHit[]) => void;
}

export function AtlasDraftEditor({
  draft, setDraft, searchingPartIdx, setSearchingPartIdx,
  stockQuery, setStockQuery, stockHits, setStockHits,
}: AtlasDraftEditorProps) {
  const updatePart = (idx: number, patch: Partial<PanoramicDraftPart>) => {
    setDraft((prev) => {
      if (!prev) return prev;
      const next = [...prev.parts];
      next[idx] = { ...next[idx], ...patch };
      return { ...prev, parts: next };
    });
  };

  const removeStockFromPart = (partIdx: number, symbol: string) => {
    setDraft((prev) => {
      if (!prev) return prev;
      const next = [...prev.parts];
      next[partIdx] = {
        ...next[partIdx],
        stocks: next[partIdx].stocks.filter((s) => s.symbol !== symbol),
      };
      return { ...prev, parts: next };
    });
  };

  const addStockToPart = (partIdx: number, hit: MarketSearchHit) => {
    setDraft((prev) => {
      if (!prev) return prev;
      const next = [...prev.parts];
      if (next[partIdx].stocks.some((s) => s.symbol === hit.symbol)) return prev;
      next[partIdx] = {
        ...next[partIdx],
        stocks: [
          ...next[partIdx].stocks,
          { symbol: hit.symbol, name: hit.name, part_note: hit.industry || "核心受益标的" },
        ],
      };
      return { ...prev, parts: next };
    });
    setStockQuery("");
    setStockHits([]);
  };

  const addBlankPart = () => {
    setDraft((prev) => {
      if (!prev || prev.parts.length >= 6) return prev;
      const n = prev.parts.length + 1;
      return {
        ...prev,
        parts: [
          ...prev.parts,
          {
            part_id: `new_p${n}_${Date.now()}`,
            code: `0${n}`,
            name: `新增细分环节 ${n}`,
            tier_label: "受益环节",
            cost_share_pct: 15,
            barrier_tag: "题材催化",
            description: "自定义细分传导环节",
            causal_bridge: `${prev.short_name}外溢催化`,
            causal_effect: "板块资金轮动补涨",
            stocks: [],
          },
        ],
      };
    });
  };

  return (
    <div className="space-y-3">
      <div className="grid grid-cols-1 gap-2 rounded-card border border-hairline bg-subtle/40 p-3 sm:grid-cols-3">
        <div>
          <label className="mb-0.5 block text-[10px] font-semibold text-ink2">图谱全称</label>
          <input
            type="text"
            value={draft.name}
            onChange={(e) => setDraft({ ...draft, name: e.target.value })}
            className="w-full rounded-subtle border border-hairline bg-panel px-2 py-1 text-[11px] font-bold text-ink1 focus:border-optic focus:outline-none"
          />
        </div>
        <div>
          <label className="mb-0.5 block text-[10px] font-semibold text-ink2">菜单简称</label>
          <input
            type="text"
            value={draft.short_name}
            onChange={(e) => setDraft({ ...draft, short_name: e.target.value })}
            className="w-full rounded-subtle border border-hairline bg-panel px-2 py-1 text-[11px] font-bold text-ink1 focus:border-optic focus:outline-none"
          />
        </div>
        <div>
          <label className="mb-0.5 block text-[10px] font-semibold text-ink2">展示引擎</label>
          <div className="grid grid-cols-2 gap-1 rounded-subtle border border-hairline bg-panel p-0.5 text-[11px]">
            <button
              type="button"
              onClick={() => setDraft({ ...draft, kind: "macro_flow" })}
              className={`flex items-center justify-center gap-1 rounded-subtle py-0.5 font-semibold ${
                draft.kind === "macro_flow" ? "bg-optic/15 text-optic" : "text-ink2"
              }`}
            >
              <Compass className="h-3 w-3" />
              因果传导
            </button>
            <button
              type="button"
              onClick={() => setDraft({ ...draft, kind: "geo_map" })}
              className={`flex items-center justify-center gap-1 rounded-subtle py-0.5 font-semibold ${
                draft.kind === "geo_map" ? "bg-gold/15 text-gold" : "text-ink2"
              }`}
            >
              <Globe2 className="h-3 w-3" />
              地理地图
            </button>
          </div>
        </div>
        <div className="sm:col-span-3">
          <label className="mb-0.5 block text-[10px] font-semibold text-ink2">核心驱动源标题</label>
          <input
            type="text"
            value={draft.causal_root}
            onChange={(e) => setDraft({ ...draft, causal_root: e.target.value })}
            className="w-full rounded-subtle border border-hairline bg-panel px-2 py-1 text-[11px] text-ink1 focus:border-optic focus:outline-none"
          />
        </div>
      </div>

      {/* Editable Branches */}
      <div className="flex items-center justify-between">
        <span className="text-[11px] font-bold text-ink1">
          细分传导分支与核验标的（{draft.parts.length}/6）
        </span>
        {draft.parts.length < 6 && (
          <button
            type="button"
            onClick={addBlankPart}
            className="flex items-center gap-1 rounded-subtle border border-optic/50 bg-optic/10 px-2 py-0.5 text-[11px] font-semibold text-optic hover:bg-optic/20"
          >
            <Plus className="h-3 w-3" />
            新增细分环节
          </button>
        )}
      </div>

      <div className="space-y-2">
        {draft.parts.map((part, idx) => (
          <div
            key={part.part_id}
            className="rounded-card border border-hairline bg-app/50 p-2.5"
          >
            <div className="mb-2 flex flex-wrap items-center gap-2">
              <span className="font-mono-num rounded-subtle bg-optic/15 px-1.5 py-0.5 text-[10px] font-extrabold text-optic">
                0{idx + 1}
              </span>
              <input
                type="text"
                value={part.name}
                onChange={(e) => updatePart(idx, { name: e.target.value })}
                className="min-w-[140px] flex-1 rounded-subtle border border-hairline bg-panel px-2 py-0.5 text-[12px] font-bold text-ink1 focus:border-optic focus:outline-none"
              />
              <input
                type="text"
                value={part.barrier_tag}
                onChange={(e) => updatePart(idx, { barrier_tag: e.target.value })}
                placeholder="核心看点"
                className="w-28 rounded-subtle border border-hairline bg-panel px-2 py-0.5 text-[11px] text-ink2 focus:border-optic focus:outline-none"
              />
              <div className="flex items-center gap-1 text-[10px] text-ink2">
                权重
                <input
                  type="number"
                  min={5}
                  max={60}
                  value={part.cost_share_pct}
                  onChange={(e) =>
                    updatePart(idx, { cost_share_pct: Number(e.target.value) || 20 })
                  }
                  className="font-mono-num w-12 rounded-subtle border border-hairline bg-panel px-1.5 py-0.5 text-center text-[11px] font-bold text-ink1"
                />
                %
              </div>
              {draft.parts.length > 1 && (
                <button
                  type="button"
                  title="删除此分支"
                  onClick={() =>
                    setDraft((prev) =>
                      prev
                        ? { ...prev, parts: prev.parts.filter((_, i) => i !== idx) }
                        : prev
                    )
                  }
                  className="rounded-subtle p-1 text-ink2 hover:bg-down/15 hover:text-down"
                >
                  <Trash2 className="h-3.5 w-3.5" />
                </button>
              )}
            </div>

            {/* Stock Chips + Inline Verified Stock Adder */}
            <div className="flex flex-wrap items-center gap-1.5">
              {part.stocks.map((st) => (
                <span
                  key={st.symbol}
                  className="inline-flex items-center gap-1 rounded-subtle border border-hairline bg-panel px-2 py-0.5 text-[11px] text-ink1"
                >
                  <span className="font-bold">{st.name}</span>
                  <span className="font-mono-num text-[11px] text-ink2">
                    {st.symbol.split(".")[0]}
                  </span>
                  <button
                    type="button"
                    onClick={() => removeStockFromPart(idx, st.symbol)}
                    className="ml-0.5 text-ink2 hover:text-down"
                  >
                    <X className="h-3 w-3" />
                  </button>
                </span>
              ))}

              {searchingPartIdx === idx ? (
                <div className="relative">
                  <div className="flex items-center rounded-subtle border border-optic bg-panel px-1.5 transition-[border-color,box-shadow] focus-within:ring-2 focus-within:ring-optic/15">
                    <Search className="h-3 w-3 text-optic" />
                    <input
                      type="text"
                      autoFocus
                      value={stockQuery}
                      onChange={(e) => setStockQuery(e.target.value)}
                      placeholder="代码/简称秒搜…"
                      className="w-28 bg-transparent px-1.5 py-0.5 text-[11px] text-ink1 focus:outline-none"
                    />
                    <button
                      type="button"
                      onClick={() => {
                        setSearchingPartIdx(null);
                        setStockQuery("");
                      }}
                      className="text-ink2 hover:text-ink1"
                    >
                      <X className="h-3 w-3" />
                    </button>
                  </div>
                  {stockHits.length > 0 && (
                    <div className="absolute left-0 top-full z-50 mt-1 w-56 rounded-subtle border border-hairline bg-panel p-1 shadow-2xl">
                      {stockHits.map((h) => (
                        <button
                          key={h.symbol}
                          type="button"
                          onClick={() => addStockToPart(idx, h)}
                          className="flex w-full items-center justify-between rounded-subtle px-2 py-1 text-left text-[11px] hover:bg-subtle"
                        >
                          <span className="font-bold text-ink1">{h.name}</span>
                          <span className="font-mono-num text-[11px] text-ink2">
                            {h.symbol}
                          </span>
                        </button>
                      ))}
                    </div>
                  )}
                </div>
              ) : (
                <button
                  type="button"
                  onClick={() => {
                    setSearchingPartIdx(idx);
                    setStockQuery("");
                  }}
                  className="inline-flex items-center gap-0.5 rounded-subtle border border-dashed border-optic/55 px-2 py-0.5 text-[10px] font-semibold text-optic hover:bg-optic/10"
                >
                  <Plus className="h-3 w-3" />
                  加标的
                </button>
              )}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
