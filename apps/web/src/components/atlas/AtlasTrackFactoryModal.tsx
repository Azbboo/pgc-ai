"use client";

import { useEffect, useState } from "react";
import * as Dialog from "@/components/shared/ControlledDialog";
import {
  CheckCircle2,
  Compass,
  Globe2,
  Loader2,
  Plus,
  Search,
  ShieldCheck,
  Sparkles,
  Trash2,
  UploadCloud,
  X,
} from "lucide-react";
import { api } from "@/lib/api";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type {
  AnatomyActiveTrack,
  MarketSearchHit,
  PanoramicDraftPart,
  PanoramicTrackDraft,
} from "@/types/terminal";

interface AtlasTrackFactoryModalProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  tradeDate?: string;
  initialConcept?: string;
  initialCatalyst?: string;
  editingTrack?: AnatomyActiveTrack | null;
  onSaved: (trackKey: string) => void;
  onDeleted: () => void;
}

function activeTrackToDraft(t: AnatomyActiveTrack): PanoramicTrackDraft {
  return {
    track_key: t.track_key,
    name: t.name,
    short_name: t.short_name,
    kind: t.kind === "geo_map" ? "geo_map" : "macro_flow",
    subtitle: t.subtitle,
    unit_cost_ref: t.unit_cost_ref,
    causal_root: t.causal_root || t.name,
    causal_root_sub: t.causal_root_sub || t.subtitle,
    geo_origin: t.geo_origin ?? null,
    parts: t.parts.map((p) => ({
      part_id: p.part_id,
      code: p.code,
      name: p.name,
      tier_label: p.tier_label,
      cost_share_pct: p.cost_share_pct,
      barrier_tag: p.barrier_tag,
      description: p.description,
      causal_bridge: p.causal_bridge || "",
      causal_effect: p.causal_effect || "",
      accent: p.accent,
      geo_lon: p.geo_lon ?? null,
      geo_lat: p.geo_lat ?? null,
      geo_region: p.geo_region || "",
      stocks: p.stocks.map((s) => ({
        symbol: s.symbol,
        name: s.name,
        part_note: s.part_note || "相关核心标的",
      })),
    })),
  };
}

/**
 * Dynamic Emerging Concept Track Factory & Visual Editor (`Radix Dialog`):
 * - Mode 1: Type any brand-new A-share concept / paste catalyst news -> AI splits into 4~5 branches & strictly verifies all A-share codes
 * - Mode 2: Fine-tune branches & live-search-add verified A-share tickers -> save to Private Library or (Admin) Publish Platform-Wide
 */
export function AtlasTrackFactoryModal({
  open,
  onOpenChange,
  tradeDate,
  initialConcept = "",
  initialCatalyst = "",
  editingTrack = null,
  onSaved,
  onDeleted,
}: AtlasTrackFactoryModalProps) {
  const accessToken = useAuthStore((s) => s.accessToken);
  const authUser = useAuthStore((s) => s.authUser);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const redirectToLogin = useAuthRedirect();

  const isAdmin = authUser?.role === "admin";
  const editingSource = editingTrack?.source;

  const [conceptInput, setConceptInput] = useState("");
  const [catalystInput, setCatalystInput] = useState("");
  const [preferredKind, setPreferredKind] = useState<"auto" | "macro_flow" | "geo_map">("auto");
  const [generating, setGenerating] = useState(false);
  const [saving, setSaving] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);

  const [draft, setDraft] = useState<PanoramicTrackDraft | null>(null);
  const [verifyMeta, setVerifyMeta] = useState<{
    engine: string;
    verified: number;
    discarded: number;
    discardedNames: string[];
  } | null>(null);

  // Per-branch inline stock search state
  const [searchingPartIdx, setSearchingPartIdx] = useState<number | null>(null);
  const [stockQuery, setStockQuery] = useState("");
  const [stockHits, setStockHits] = useState<MarketSearchHit[]>([]);

  useEffect(() => {
    if (!open) return;
    setConfirmDelete(false);
    setSearchingPartIdx(null);
    setStockQuery("");
    setStockHits([]);
    if (editingTrack) {
      setDraft(activeTrackToDraft(editingTrack));
      setVerifyMeta(null);
      setConceptInput(editingTrack.name);
      setCatalystInput(editingTrack.subtitle);
    } else {
      setDraft(null);
      setVerifyMeta(null);
      setConceptInput(initialConcept);
      setCatalystInput(initialCatalyst);
      setPreferredKind("auto");
    }
  }, [open, editingTrack, initialConcept, initialCatalyst]);

  useEffect(() => {
    const q = stockQuery.trim();
    if (searchingPartIdx === null || !q) {
      setStockHits([]);
      return;
    }
    let alive = true;
    const timer = window.setTimeout(() => {
      api
        .marketSearch(q, 8)
        .then((hits) => {
          if (alive) setStockHits(hits);
        })
        .catch(() => {});
    }, 180);
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [stockQuery, searchingPartIdx]);

  const handleGenerate = async () => {
    const clean = conceptInput.trim();
    if (!clean) {
      pushToast({ title: "请输入要拆解的新概念或题材名称", tone: "warn" });
      return;
    }
    if (!accessToken) {
      redirectToLogin("登录后即可使用 AI 动态拆解新题材并保存至个人图谱库");
      return;
    }
    setGenerating(true);
    try {
      const res = await api.generatePanoramicTrack(accessToken, {
        concept_name: clean,
        catalyst_note: catalystInput.trim(),
        preferred_kind: preferredKind,
        trade_date: tradeDate,
      });
      setDraft(res.draft);
      setVerifyMeta({
        engine: res.verification.engine,
        verified: res.verification.verified_stock_count,
        discarded: res.verification.discarded_count,
        discardedNames: res.verification.discarded_names,
      });
    } catch {
      pushToast({ title: "新题材拆解失败，请检查网络或稍后重试", tone: "warn" });
    } finally {
      setGenerating(false);
    }
  };

  const handleSave = async (asPublic: boolean) => {
    if (!draft) return;
    if (!accessToken) {
      redirectToLogin("请先登录后再保存自定义题材图谱");
      return;
    }
    setSaving(true);
    try {
      const res = asPublic
        ? await api.publishPublicPanoramicTrack(accessToken, draft)
        : await api.savePrivatePanoramicTrack(accessToken, draft);
      pushToast({
        title: asPublic ? `已升格发布为全站公共图谱：${draft.short_name}` : `已保存至「我的自建题材」：${draft.short_name}`,
        description:
          res.discarded_names.length > 0
            ? `已自动剔除 ${res.discarded_names.length} 只未通过实盘核验标的`
            : "已实时接入 4 模式热力图与 5 日高低位选股抽屉",
        tone: "success",
      });
      onSaved(res.track_key);
      onOpenChange(false);
    } catch {
      pushToast({ title: "保存图谱失败，请检查各环节名称与标的", tone: "warn" });
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async () => {
    if (!accessToken || !editingTrack?.track_key) return;
    setSaving(true);
    try {
      if (editingSource === "public" && isAdmin) {
        await api.deletePublicPanoramicTrack(accessToken, editingTrack.track_key);
      } else {
        await api.deletePrivatePanoramicTrack(accessToken, editingTrack.track_key);
      }
      pushToast({ title: `已删除图谱：${editingTrack.short_name}`, tone: "info" });
      onDeleted();
      onOpenChange(false);
    } catch {
      pushToast({ title: "删除失败，请稍后重试", tone: "warn" });
    } finally {
      setSaving(false);
    }
  };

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
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/70 backdrop-blur-xs" />
        <Dialog.Content className="fixed left-1/2 top-1/2 z-50 flex max-h-[88vh] w-[720px] max-w-[94vw] -translate-x-1/2 -translate-y-1/2 flex-col overflow-hidden rounded-2xl border border-hairline bg-panel text-xs shadow-2xl outline-none">
          {/* Header */}
          <div className="flex items-center justify-between border-b border-hairline bg-rail px-4 py-3">
            <Dialog.Title className="flex items-center gap-2 text-sm font-extrabold text-ink1">
              <Sparkles className="h-4 w-4 text-gold" />
              {editingTrack ? `编辑动态图谱 · ${editingTrack.name}` : "AI 动态新题材图谱工厂"}
            </Dialog.Title>
            <Dialog.Close className="rounded p-1 text-ink2 hover:bg-subtle hover:text-ink1">
              <X className="h-4 w-4" />
            </Dialog.Close>
          </div>

          {/* Body */}
          <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-4">
            {/* Step 1: Prompt Form (hidden when editing existing saved track) */}
            {!editingTrack && (
              <div className="space-y-2.5 rounded-xl border border-hairline bg-app/60 p-3">
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-[1.2fr_1fr]">
                  <div>
                    <label className="mb-1 block text-[10.5px] font-bold text-ink2">
                      新概念 / 突发题材名称
                    </label>
                    <input
                      type="text"
                      value={conceptInput}
                      onChange={(e) => setConceptInput(e.target.value)}
                      placeholder="例如：深海科技、宠物经济、谷子经济、商业航天回收…"
                      className="w-full rounded-lg border border-hairline bg-panel px-3 py-1.5 text-xs text-ink1 placeholder:text-ink3 focus:border-optic focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-1 block text-[10.5px] font-bold text-ink2">图谱视觉引擎</label>
                    <div className="grid grid-cols-3 gap-1 rounded-lg border border-hairline bg-panel p-0.5 text-[10.5px]">
                      {(
                        [
                          { id: "auto", label: "智能匹配" },
                          { id: "macro_flow", label: "因果传导" },
                          { id: "geo_map", label: "地理地图" },
                        ] as const
                      ).map((opt) => (
                        <button
                          key={opt.id}
                          type="button"
                          onClick={() => setPreferredKind(opt.id)}
                          className={`rounded-md py-1 font-semibold transition-colors ${
                            preferredKind === opt.id
                              ? "bg-optic/15 text-optic"
                              : "text-ink2 hover:text-ink1"
                          }`}
                        >
                          {opt.label}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>

                <div>
                  <label className="mb-1 block text-[10.5px] font-bold text-ink2">
                    催化新闻或逻辑摘要（选填，粘贴消息原文拆解更精准）
                  </label>
                  <textarea
                    rows={2}
                    value={catalystInput}
                    onChange={(e) => setCatalystInput(e.target.value)}
                    placeholder="可选：粘贴最新催化快讯、会议政策要点或你关心的细分方向…"
                    className="w-full resize-none rounded-lg border border-hairline bg-panel px-3 py-1.5 text-[11px] text-ink1 placeholder:text-ink3 focus:border-optic focus:outline-none"
                  />
                </div>

                <div className="flex items-center justify-between gap-2">
                  <span className="flex items-center gap-1 text-[10.5px] text-ink3">
                    <ShieldCheck className="h-3.5 w-3.5 text-emerald-400" />
                    所有标的自动反查 A 股实盘字典，剔除幻觉代码；未配大模型自动走本地量化兜底
                  </span>
                  <button
                    type="button"
                    disabled={generating}
                    onClick={() => void handleGenerate()}
                    className="flex shrink-0 items-center gap-1.5 rounded-lg border border-gold/60 bg-gold px-3.5 py-1.5 text-[11.5px] font-extrabold text-slate-950 transition-opacity hover:opacity-90 disabled:opacity-50"
                  >
                    {generating ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <Sparkles className="h-3.5 w-3.5" />
                    )}
                    {generating ? "正在拆解并验真..." : draft ? "重新生成" : "AI 拆解并实盘验真"}
                  </button>
                </div>
              </div>
            )}

            {/* Verification Banner */}
            {verifyMeta && (
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-emerald-500/35 bg-emerald-500/10 px-3 py-2 text-[11px] text-emerald-300">
                <span className="flex items-center gap-1.5 font-semibold">
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  由「{verifyMeta.engine}」生成 · 实盘验真 {verifyMeta.verified} 只真实 A 股
                </span>
                {verifyMeta.discarded > 0 && (
                  <span className="text-[10px] text-gold">
                    已自动过滤 {verifyMeta.discarded} 只未匹配/ST标的（{verifyMeta.discardedNames.slice(0, 3).join("、")}）
                  </span>
                )}
              </div>
            )}

            {/* Step 2: Live Editable Draft Blueprint */}
            {draft && (
              <div className="space-y-3">
                <div className="grid grid-cols-1 gap-2 rounded-xl border border-hairline bg-subtle/40 p-3 sm:grid-cols-3">
                  <div>
                    <label className="mb-0.5 block text-[10px] font-semibold text-ink3">图谱全称</label>
                    <input
                      type="text"
                      value={draft.name}
                      onChange={(e) => setDraft({ ...draft, name: e.target.value })}
                      className="w-full rounded border border-hairline bg-panel px-2 py-1 text-[11px] font-bold text-ink1 focus:border-optic focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-0.5 block text-[10px] font-semibold text-ink3">菜单简称</label>
                    <input
                      type="text"
                      value={draft.short_name}
                      onChange={(e) => setDraft({ ...draft, short_name: e.target.value })}
                      className="w-full rounded border border-hairline bg-panel px-2 py-1 text-[11px] font-bold text-ink1 focus:border-optic focus:outline-none"
                    />
                  </div>
                  <div>
                    <label className="mb-0.5 block text-[10px] font-semibold text-ink3">展示引擎</label>
                    <div className="grid grid-cols-2 gap-1 rounded border border-hairline bg-panel p-0.5 text-[10.5px]">
                      <button
                        type="button"
                        onClick={() => setDraft({ ...draft, kind: "macro_flow" })}
                        className={`flex items-center justify-center gap-1 rounded py-0.5 font-semibold ${
                          draft.kind === "macro_flow" ? "bg-optic/15 text-optic" : "text-ink2"
                        }`}
                      >
                        <Compass className="h-3 w-3" />
                        因果传导
                      </button>
                      <button
                        type="button"
                        onClick={() => setDraft({ ...draft, kind: "geo_map" })}
                        className={`flex items-center justify-center gap-1 rounded py-0.5 font-semibold ${
                          draft.kind === "geo_map" ? "bg-gold/15 text-gold" : "text-ink2"
                        }`}
                      >
                        <Globe2 className="h-3 w-3" />
                        地理地图
                      </button>
                    </div>
                  </div>
                  <div className="sm:col-span-3">
                    <label className="mb-0.5 block text-[10px] font-semibold text-ink3">核心驱动源标题</label>
                    <input
                      type="text"
                      value={draft.causal_root}
                      onChange={(e) => setDraft({ ...draft, causal_root: e.target.value })}
                      className="w-full rounded border border-hairline bg-panel px-2 py-1 text-[11px] text-ink1 focus:border-optic focus:outline-none"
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
                      className="flex items-center gap-1 rounded-md border border-optic/50 bg-optic/10 px-2 py-0.5 text-[10.5px] font-semibold text-optic hover:bg-optic/20"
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
                      className="rounded-xl border border-hairline bg-app/50 p-2.5"
                    >
                      <div className="mb-2 flex flex-wrap items-center gap-2">
                        <span className="font-mono-num rounded bg-optic/15 px-1.5 py-0.5 text-[10px] font-extrabold text-optic">
                          0{idx + 1}
                        </span>
                        <input
                          type="text"
                          value={part.name}
                          onChange={(e) => updatePart(idx, { name: e.target.value })}
                          className="min-w-[140px] flex-1 rounded border border-hairline bg-panel px-2 py-0.5 text-[11.5px] font-bold text-ink1 focus:border-optic focus:outline-none"
                        />
                        <input
                          type="text"
                          value={part.barrier_tag}
                          onChange={(e) => updatePart(idx, { barrier_tag: e.target.value })}
                          placeholder="核心看点"
                          className="w-28 rounded border border-hairline bg-panel px-2 py-0.5 text-[10.5px] text-ink2 focus:border-optic focus:outline-none"
                        />
                        <div className="flex items-center gap-1 text-[10px] text-ink3">
                          权重
                          <input
                            type="number"
                            min={5}
                            max={60}
                            value={part.cost_share_pct}
                            onChange={(e) =>
                              updatePart(idx, { cost_share_pct: Number(e.target.value) || 20 })
                            }
                            className="font-mono-num w-12 rounded border border-hairline bg-panel px-1.5 py-0.5 text-center text-[10.5px] font-bold text-ink1"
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
                            className="rounded p-1 text-ink3 hover:bg-down/15 hover:text-down"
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
                            className="inline-flex items-center gap-1 rounded-md border border-hairline bg-panel px-2 py-0.5 text-[10.5px] text-ink1"
                          >
                            <span className="font-bold">{st.name}</span>
                            <span className="font-mono-num text-[9.5px] text-ink3">
                              {st.symbol.split(".")[0]}
                            </span>
                            <button
                              type="button"
                              onClick={() => removeStockFromPart(idx, st.symbol)}
                              className="ml-0.5 text-ink3 hover:text-down"
                            >
                              <X className="h-3 w-3" />
                            </button>
                          </span>
                        ))}

                        {searchingPartIdx === idx ? (
                          <div className="relative">
                            <div className="flex items-center rounded-md border border-optic bg-panel px-1.5">
                              <Search className="h-3 w-3 text-optic" />
                              <input
                                type="text"
                                autoFocus
                                value={stockQuery}
                                onChange={(e) => setStockQuery(e.target.value)}
                                placeholder="代码/简称秒搜…"
                                className="w-28 bg-transparent px-1.5 py-0.5 text-[10.5px] text-ink1 focus:outline-none"
                              />
                              <button
                                type="button"
                                onClick={() => {
                                  setSearchingPartIdx(null);
                                  setStockQuery("");
                                }}
                                className="text-ink3 hover:text-ink1"
                              >
                                <X className="h-3 w-3" />
                              </button>
                            </div>
                            {stockHits.length > 0 && (
                              <div className="absolute left-0 top-full z-50 mt-1 w-56 rounded-lg border border-hairline bg-panel p-1 shadow-2xl">
                                {stockHits.map((h) => (
                                  <button
                                    key={h.symbol}
                                    type="button"
                                    onClick={() => addStockToPart(idx, h)}
                                    className="flex w-full items-center justify-between rounded px-2 py-1 text-left text-[10.5px] hover:bg-subtle"
                                  >
                                    <span className="font-bold text-ink1">{h.name}</span>
                                    <span className="font-mono-num text-[9.5px] text-ink3">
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
                            className="inline-flex items-center gap-0.5 rounded-md border border-dashed border-optic/55 px-2 py-0.5 text-[10px] font-semibold text-optic hover:bg-optic/10"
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
            )}
          </div>

          {/* Footer Action Bar */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-t border-hairline bg-rail px-4 py-2.5">
            <div>
              {editingTrack && (editingSource === "user" || (editingSource === "public" && isAdmin)) && (
                confirmDelete ? (
                  <div className="flex items-center gap-1.5">
                    <span className="text-[11px] font-semibold text-down">确认删除此图谱？</span>
                    <button
                      type="button"
                      disabled={saving}
                      onClick={() => void handleDelete()}
                      className="rounded-md bg-down px-2.5 py-1 text-[11px] font-bold text-white"
                    >
                      确认删除
                    </button>
                    <button
                      type="button"
                      onClick={() => setConfirmDelete(false)}
                      className="rounded-md border border-hairline px-2 py-1 text-[11px] text-ink2"
                    >
                      取消
                    </button>
                  </div>
                ) : (
                  <button
                    type="button"
                    onClick={() => setConfirmDelete(true)}
                    className="flex items-center gap-1 rounded-md border border-down/40 bg-down/10 px-2.5 py-1 text-[11px] font-semibold text-down hover:bg-down/20"
                  >
                    <Trash2 className="h-3.5 w-3.5" />
                    删除图谱
                  </button>
                )
              )}
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => onOpenChange(false)}
                className="rounded-lg border border-hairline bg-panel px-3 py-1.5 text-[11px] font-semibold text-ink2 hover:text-ink1"
              >
                取消
              </button>

              {draft && (
                <>
                  <button
                    type="button"
                    disabled={saving}
                    onClick={() => void handleSave(false)}
                    className="flex items-center gap-1.5 rounded-lg border border-optic/70 bg-optic px-3.5 py-1.5 text-[11.5px] font-extrabold text-slate-950 transition-opacity hover:opacity-90 disabled:opacity-50"
                  >
                    {saving && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                    保存到「我的自建题材」
                  </button>

                  {isAdmin && (
                    <button
                      type="button"
                      disabled={saving}
                      onClick={() => void handleSave(true)}
                      className="flex items-center gap-1.5 rounded-lg border border-gold/70 bg-gold/15 px-3 py-1.5 text-[11px] font-bold text-gold transition-colors hover:bg-gold hover:text-slate-950 disabled:opacity-50"
                    >
                      <UploadCloud className="h-3.5 w-3.5" />
                      升格全站公共
                    </button>
                  )}
                </>
              )}
            </div>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
