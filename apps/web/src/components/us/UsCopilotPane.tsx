"use client";

import { useEffect, useState } from "react";
import { Bot, Play, Send, Sparkles, TriangleAlert } from "lucide-react";
import type { ApiOptionStrategyDraft } from "@pgc-ai/api-contract";
import { fmtPrice } from "@/lib/formatters";
import { usApi } from "@/lib/usApi";
import { fmtIvPct, fmtUsd } from "@/lib/usOptionsHelpers";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { OptionTermTooltip } from "./OptionTermTooltip";

interface UsCopilotPaneProps {
  underlying: string;
}

const QUICK_PROMPTS = [
  "分析当前 GEX 墙位与多空支撑压力",
  "生成控制最大亏损的看涨期权策略草案",
  "生成温和波动区间震荡策略草案",
];

export function UsCopilotPane({ underlying }: UsCopilotPaneProps) {
  const accessToken = useAuthStore((s) => s.accessToken);
  const loadUsLabDraft = useTerminalStore((s) => s.loadUsLabDraft);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [prompt, setPrompt] = useState("");
  const [maxLossUsd, setMaxLossUsd] = useState("1000");
  const [busyMode, setBusyMode] = useState<"analyze" | "draft" | null>(null);
  const [analysisText, setAnalysisText] = useState<string | null>(null);
  const [analysisMeta, setAnalysisMeta] = useState<{ engine: string; isDelayed: boolean } | null>(null);
  const [draft, setDraft] = useState<ApiOptionStrategyDraft | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  // Reset stale AI analysis & strategy draft immediately when switching underlying symbol
  useEffect(() => {
    setAnalysisText(null);
    setAnalysisMeta(null);
    setDraft(null);
    setErrorMsg(null);
  }, [underlying]);

  const handleAnalyze = async (customPrompt?: string) => {
    const q = (customPrompt ?? prompt).trim() || `请分析 ${underlying} 当前期权结构与 GEX 关键位`;
    setBusyMode("analyze");
    setErrorMsg(null);
    try {
      const res = await usApi.copilotAnalyze(accessToken, underlying, q);
      setAnalysisText(res.analysis || res.summary);
      setAnalysisMeta({
        engine:
          res.engine_mode && res.engine_mode.includes("大模型")
            ? res.engine_mode
            : "量化规则视图",
        isDelayed: Boolean(res.is_delayed),
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : "智能分析请求暂不可用";
      setErrorMsg(msg);
      pushToast({ title: "副驾驶分析受限", description: msg, tone: "warn" });
    } finally {
      setBusyMode(null);
    }
  };

  const handleGenerateDraft = async (customPrompt?: string) => {
    const p = (customPrompt ?? prompt).trim() || `为 ${underlying} 构建一套风险可控的期权策略`;
    const budget = Number(maxLossUsd);
    const validBudget = Number.isFinite(budget) && budget > 0 ? budget : null;
    setBusyMode("draft");
    setErrorMsg(null);
    try {
      const res = await usApi.copilotStrategyDraft(accessToken, underlying, p, validBudget);
      setDraft(res);
      pushToast({
        title: `已生成策略草案：${res.strategy_name}`,
        description: "可点击「载入盈亏沙盘」进行多维度曲线推演",
        tone: "success",
      });
    } catch (err) {
      const msg = err instanceof Error ? err.message : "策略草案生成失败";
      setErrorMsg(msg);
      pushToast({ title: "草案生成提示", description: msg, tone: "warn" });
    } finally {
      setBusyMode(null);
    }
  };

  const handleLoadIntoLab = () => {
    if (!draft || !draft.legs.length) return;
    loadUsLabDraft({
      draftId: draft.draft_id,
      underlying: draft.underlying || underlying,
      strategyName: draft.strategy_name,
      strategyType: draft.strategy_type,
      legs: draft.legs.map((leg) => ({
        underlying: leg.underlying || underlying,
        occ_symbol: leg.occ_symbol,
        option_symbol: leg.option_symbol,
        option_type: leg.option_type,
        contract_type: leg.option_type,
        side: leg.side,
        strike: leg.strike,
        expiration: leg.expiration,
        dte: leg.dte,
        contracts: leg.contracts,
        quantity: leg.quantity,
        entry_price: leg.entry_price,
        iv: leg.iv,
      })),
    });
  };

  return (
    <div className="flex h-full min-h-0 flex-col gap-2.5 overflow-y-auto p-3 text-xs">
      <div className="rounded-lg border border-hairline bg-panel p-2.5">
        <div className="flex items-center justify-between gap-2">
          <span className="flex items-center gap-1.5 font-bold text-ink1">
            <Bot className="h-3.5 w-3.5 text-optic" />
            期权 AI 副驾驶 · {underlying}
          </span>
          <span className="text-[10px] text-ink2">
            融合 <OptionTermTooltip term="GEX" /> / <OptionTermTooltip term="IVR" /> / 异动流
          </span>
        </div>

        <div className="mt-2 flex flex-wrap gap-1">
          {QUICK_PROMPTS.map((qp) => (
            <button
              key={qp}
              type="button"
              disabled={busyMode !== null}
              onClick={() => {
                setPrompt(qp);
                if (qp.includes("策略")) void handleGenerateDraft(qp);
                else void handleAnalyze(qp);
              }}
              className="rounded border border-hairline bg-subtle px-2 py-0.5 text-[10px] text-ink2 hover:border-optic/60 hover:text-ink1"
            >
              {qp}
            </button>
          ))}
        </div>

        <textarea
          value={prompt}
          onChange={(e) => setPrompt(e.target.value)}
          rows={2}
          placeholder="输入期权策略诉求或提问，如：看多且控制最大亏损的策略草案..."
          className="mt-2 w-full resize-none rounded-md border border-hairline bg-subtle px-2.5 py-1.5 text-xs text-ink1 outline-none focus:border-optic"
        />

        <div className="mt-2 flex items-center justify-between gap-2">
          <label className="flex items-center gap-1.5 text-[10.5px] text-ink2">
            <span>预算上限($)</span>
            <input
              type="number"
              min="50"
              step="100"
              value={maxLossUsd}
              onChange={(e) => setMaxLossUsd(e.target.value)}
              className="font-mono-num w-20 rounded border border-hairline bg-subtle px-1.5 py-0.5 text-xs text-ink1 outline-none focus:border-optic"
            />
          </label>

          <div className="flex items-center gap-1.5">
            <button
              type="button"
              disabled={busyMode !== null}
              onClick={() => void handleAnalyze()}
              className="inline-flex items-center gap-1 rounded-md border border-hairline bg-subtle px-2.5 py-1 font-semibold text-ink1 hover:border-optic disabled:opacity-50"
            >
              <Send className="h-3 w-3 text-optic" />
              {busyMode === "analyze" ? "分析中..." : "深度分析"}
            </button>
            <button
              type="button"
              disabled={busyMode !== null}
              onClick={() => void handleGenerateDraft()}
              className="inline-flex items-center gap-1 rounded-md bg-optic px-2.5 py-1 font-bold text-slate-950 hover:opacity-90 disabled:opacity-50"
            >
              <Sparkles className="h-3 w-3" />
              {busyMode === "draft" ? "生成中..." : "生成策略草案"}
            </button>
          </div>
        </div>
      </div>

      {errorMsg && (
        <div className="rounded-lg border border-up/40 bg-up/10 px-3 py-2 text-[11px] text-up">
          {errorMsg}
        </div>
      )}

      {/* Structured OptionStrategyDraft Card */}
      {draft && (
        <div className="panel-card space-y-2.5 border-optic/40 p-3">
          <div className="flex items-start justify-between gap-2">
            <div>
              <div className="flex items-center gap-1.5 font-bold text-ink1">
                <span className="rounded bg-optic/15 px-1.5 py-0.5 text-[10px] text-optic">
                  {draft.market_view}
                </span>
                <span>{draft.strategy_name}</span>
              </div>
              <div className="font-mono-num mt-0.5 text-[10.5px] text-ink2">
                现价 {fmtUsd(draft.spot_price)} · 最大亏损{" "}
                <b className="text-down">
                  {draft.max_loss_usd != null ? fmtUsd(draft.max_loss_usd) : "--"}
                </b>
                {draft.breakevens && draft.breakevens.length > 0 && (
                  <>
                    {" "}
                    · 盈亏平衡{" "}
                    <b className="text-gold">{draft.breakevens.map((b) => fmtUsd(b)).join(" / ")}</b>
                  </>
                )}
              </div>
            </div>

            <button
              type="button"
              onClick={handleLoadIntoLab}
              className="inline-flex shrink-0 items-center gap-1 rounded-md bg-gold px-2.5 py-1 text-[11px] font-bold text-slate-950 hover:opacity-90"
            >
              <Play className="h-3 w-3" />
              载入盈亏沙盘
            </button>
          </div>

          <p className="text-[11px] leading-relaxed text-ink2">{draft.rationale}</p>

          <div className="overflow-x-auto rounded border border-hairline bg-subtle/50">
            <table className="w-full text-[10.5px]">
              <thead className="border-b border-hairline text-ink2">
                <tr>
                  <th className="px-2 py-1 text-left">方向</th>
                  <th className="px-2 py-1 text-left">类型</th>
                  <th className="px-2 py-1 text-right">行权价</th>
                  <th className="px-2 py-1 text-right">到期日</th>
                  <th className="px-2 py-1 text-right">张数</th>
                  <th className="px-2 py-1 text-right">参考价</th>
                  <th className="px-2 py-1 text-right"><OptionTermTooltip term="IV" /></th>
                </tr>
              </thead>
              <tbody className="divide-y divide-hairline/50">
                {draft.legs.map((leg, i) => (
                  <tr key={`${leg.occ_symbol}-${i}`}>
                    <td className={`px-2 py-1 font-bold ${leg.side === "BUY" ? "text-up" : "text-down"}`}>
                      {leg.side === "BUY" ? "买入" : "卖出"}
                    </td>
                    <td className="px-2 py-1 font-mono-num uppercase text-ink1">
                      {leg.option_type === "call" ? "Call" : "Put"}
                    </td>
                    <td className="font-mono-num px-2 py-1 text-right text-ink1">
                      {fmtPrice(leg.strike, 1)}
                    </td>
                    <td className="font-mono-num px-2 py-1 text-right text-ink2">{leg.expiration}</td>
                    <td className="font-mono-num px-2 py-1 text-right text-ink1">{leg.contracts}</td>
                    <td className="font-mono-num px-2 py-1 text-right text-ink1">
                      {fmtUsd(leg.entry_price)}
                    </td>
                    <td className="font-mono-num px-2 py-1 text-right text-gold">
                      {fmtIvPct(leg.iv)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {draft.risk_warnings && draft.risk_warnings.length > 0 && (
            <div className="space-y-0.5 rounded bg-gold/10 px-2.5 py-1.5 text-[10.5px] text-gold">
              {draft.risk_warnings.map((w, idx) => (
                <div key={idx} className="flex items-start gap-1">
                  <TriangleAlert className="mt-0.5 h-3 w-3 shrink-0" />
                  <span>{w}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Analysis Text Output */}
      {analysisText && (
        <div className="panel-card space-y-1.5 p-3">
          <div className="flex items-center justify-between text-[10.5px] text-ink2">
            <span className="font-semibold text-ink1">结构诊断结论</span>
            <span>
              {analysisMeta?.engine || "量化规则视图"}
              {analysisMeta?.isDelayed ? " · 15分钟延迟" : ""}
            </span>
          </div>
          <div className="whitespace-pre-wrap text-[11.5px] leading-relaxed text-ink1">
            {analysisText}
          </div>
        </div>
      )}

      {!draft && !analysisText && !errorMsg && (
        <div className="rounded-lg border border-dashed border-hairline px-3 py-6 text-center text-[11px] text-ink2">
          选择上方快捷指令或输入诉求，立即获取 {underlying} 的期权结构诊断与可推演多腿草案。
        </div>
      )}
    </div>
  );
}
