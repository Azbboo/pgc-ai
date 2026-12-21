"use client";

import { PhasePulse, PulseOrb, useComposerInput } from "@/components/shared/CopilotPulse";
import styles from "@/components/workstation/CopilotConversation.module.css";
import { labReference } from "./labReference";
import { useEffect, useRef, useState } from "react";
import { ArrowUpRight, ChartNoAxesCombined, ScanLine, Send, ShieldCheck, Sparkles } from "lucide-react";
import type { ApiOptionStrategyDraft } from "@pgc-ai/api-contract";
import { ApiError } from "@/lib/httpClient";
import { UsCopilotDraft } from "./UsCopilotDraft";
import { usApi } from "@/lib/usApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { OptionTermTooltip } from "./OptionTermTooltip";

interface UsCopilotPaneProps {
  underlying: string;
  status?: string;
}

const QUICK_PROMPTS = [
  { text: "分析多空支撑和压力位", Icon: ScanLine, query: "分析当前 GEX 墙位与多空支撑压力", draft: false },
  {
    text: "构建限定亏损的看涨策略",
    Icon: ShieldCheck,
    query: "生成控制最大亏损的看涨期权策略草案",
    draft: true,
  },
  { text: "推演区间震荡策略", Icon: ChartNoAxesCombined, query: "生成温和波动区间震荡策略草案", draft: true },
];

export function UsCopilotPane({ underlying, status }: UsCopilotPaneProps) {
  const generation = useAuthStore((s) => s.generation);
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideResearch || s.hideSymbols);
  return hidden ? (
    <p className="p-4 text-xs leading-5 text-ink2">隐私模式已隐藏期权问题与草案。</p>
  ) : (
    <Assistant key={generation + ":" + underlying} underlying={underlying} status={status} />
  );
}

function problem(error: unknown) {
  if (error instanceof ApiError) {
    if (error.status === 401) return "登录后可继续使用期权副驾驶。";
    if (error.status === 429)
      return error.retryAfter
        ? `请求较多，请在 ${error.retryAfter} 秒后重试。`
        : "本次可用次数不足，请稍后再试。";
    if ([403, 422, 503].includes(error.status) && /^[\u4e00-\u9fff，。；、0-9 ]{5,130}$/.test(error.message))
      return error.message;
  }
  return "暂时无法完成分析，已保留问题，请稍后重试。";
}

function Assistant({ underlying, status }: UsCopilotPaneProps) {
  const accessToken = useAuthStore((s) => s.accessToken);
  const loadUsLabDraft = useTerminalStore((s) => s.loadUsLabDraft);
  const [prompt, setPrompt] = useState("");
  const [maxLossUsd, setMaxLossUsd] = useState("");
  const [busyMode, setBusyMode] = useState<"analyze" | "draft" | null>(null);
  const [analysis, setAnalysis] = useState<{ text: string; engine: string; status: string }>();
  const [draft, setDraft] = useState<ApiOptionStrategyDraft>();
  const [expanded, setExpanded] = useState(false);
  const input = useComposerInput(prompt, !(analysis || draft) || expanded);
  useEffect(() => { if (expanded) input.current?.focus(); }, [expanded, input]);
  const [errorMsg, setErrorMsg] = useState("");
  const request = useRef<AbortController | null>(null);
  const scroll = useRef<HTMLDivElement>(null);
  useEffect(() => () => request.current?.abort(), []);

  async function run(isDraft: boolean, question = prompt) {
    if (request.current) return;
    setAnalysis(undefined);
    setDraft(undefined);
    setErrorMsg("");
    scroll.current?.scrollTo({ top: 0 });
    const budget = maxLossUsd.trim() ? Number(maxLossUsd) : null;
    if (isDraft && budget != null && (!Number.isFinite(budget) || budget < 0.01)) {
      setErrorMsg("请填写至少 0.01 美元的预算，或留空。");
      return;
    }
    setExpanded(false);
    setBusyMode(isDraft ? "draft" : "analyze");
    const controller = new AbortController();
    request.current = controller;
    const { signal } = controller;
    try {
      if (isDraft) {
        const q = question.trim() || `为 ${underlying} 构建一套风险可控的期权策略`;
        const res = await usApi.copilotStrategyDraft(accessToken, underlying, q, budget, signal);
        if (signal.aborted) return;
        if (
          res.underlying !== underlying ||
          !res.legs.length ||
          res.legs.some((l) => l.underlying !== underlying)
        ) {
          setErrorMsg("草案与当前标的不一致，请重新生成。");
        } else setDraft(res);
      } else {
        const q = question.trim() || `请分析 ${underlying} 当前期权结构与 GEX 关键位`;
        const res = await usApi.copilotAnalyze(accessToken, underlying, q, signal);
        if (signal.aborted) return;
        if (res.underlying !== underlying) {
          setErrorMsg("分析标的已变化，请重新提问。");
          return;
        }
        setAnalysis({
          text: res.analysis || res.summary,
          engine: res.engine_mode?.includes("大模型") ? "智能分析" : "规则推演",
          status:
            res.context?.source_mode === "historical"
              ? "历史快照"
              : res.context?.source_mode === "unavailable"
                ? "缺少行情"
                : res.is_delayed
                  ? "延迟行情"
                  : "",
        });
      }
    } catch (err) {
      if (!signal.aborted) setErrorMsg(problem(err));
    } finally {
      request.current = null;
      if (!signal.aborted) setBusyMode(null);
    }
  }

  const handleLoadIntoLab = () => {
    if (!draft || !draft.legs.length) return;
    loadUsLabDraft({
      draftId: draft.draft_id,
      reference: labReference(draft),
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
    <div data-us-copilot="" className="flex h-full min-h-0 flex-col text-xs">
      <div ref={scroll} className="min-h-0 flex-1 space-y-4 overflow-y-auto p-3.5 [overflow-wrap:anywhere]">
        <header className={styles.reading}>
          <div className="flex items-center gap-2">
            <PulseOrb busy={!!busyMode} extreme={!!errorMsg} />
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-2">
                <strong className="font-mono-num text-sm">{underlying}</strong>
                <span className="rounded-subtle bg-subtle px-1.5 py-0.5 text-[11px] text-ink2">{status || "行情待核"}</span>
              </div>
              <div className="mt-1 text-ink2">
                期权结构 · <OptionTermTooltip term="GEX" /> · <OptionTermTooltip term="IVR" />
              </div>
            </div>
          </div>
          {busyMode && (
            <PhasePulse>{busyMode === "draft" ? "正在构建多腿策略草案…" : "正在计算 GEX 墙位与期权结构…"}</PhasePulse>
          )}
        </header>
        <div aria-live="polite" className="empty:hidden">
          {errorMsg && (
            <p role="alert" className="rounded-subtle border border-gold/30 bg-gold/10 p-2.5 text-gold">
              {errorMsg}
            </p>
          )}
          {draft && <UsCopilotDraft draft={draft} load={handleLoadIntoLab} />}
          {analysis && (
            <section aria-label="结构诊断结论" className="space-y-2">
              <div className="text-ink2">
                {analysis.engine}
                {analysis.status && " · " + analysis.status}
              </div>
              <p className="whitespace-pre-wrap text-[13px] leading-[1.8]">{analysis.text}</p>
            </section>
          )}
        </div>
        <div className={styles.prompts}>
          {QUICK_PROMPTS.map(({ text, query, Icon, draft: isDraft }) => (
            <button
              key={query}
              type="button"
              disabled={busyMode !== null}
              onClick={() => {
                setPrompt(query);
                void run(isDraft, query);
              }}
              className={styles.capsule + " group text-left"}
            >
              <Icon size={16} className="shrink-0 text-ink2 group-hover:text-optic" />
              {text}
              <ArrowUpRight size={14} className="ml-auto shrink-0 text-ink2 group-hover:text-optic" />
            </button>
          ))}
        </div>
      </div>
      {(analysis || draft) && !expanded && (
        <button
          type="button"
          className="m-2 flex min-h-10 shrink-0 items-center gap-2 rounded-subtle bg-optic/10 px-3 text-left text-optic lg:hidden"
          onClick={() => {
            setExpanded(true);
          }}
        >
          <Send size={15} />
          继续提问或修改预算
        </button>
      )}
      <div
        className={((analysis || draft) && !expanded ? "max-lg:hidden " : "") + "shrink-0 space-y-2 p-3 pt-2"}
      >
        <label className="flex items-center justify-between gap-2 text-ink2">
          最大亏损预算（美元）
          <input
            type="number"
            min="0.01"
            step="any"
            placeholder="选填"
            disabled={!!busyMode}
            value={maxLossUsd}
            onChange={(e) => {
              setDraft(undefined);
              setMaxLossUsd(e.target.value);
            }}
            className="font-mono-num h-8 w-24 rounded-subtle border border-hairline bg-subtle px-2 text-right text-xs text-ink1 outline-none focus:border-optic"
          />
        </label>
        <div className={styles.question}>
          <textarea
            ref={input}
            value={prompt}
            onChange={(e) => setPrompt(e.target.value)}
            disabled={!!busyMode}
            maxLength={400}
            rows={2}
            aria-label="期权分析问题"
            placeholder={`想了解 ${underlying} 的哪些期权机会？`}
            className="w-full resize-none bg-transparent p-1 text-[13px] leading-relaxed text-ink1 outline-none placeholder:text-ink2"
          />
          <div className="flex flex-wrap justify-end gap-2">
            <button
              type="button"
              disabled={busyMode !== null}
              onClick={() => void run(false)}
              className="inline-flex h-8 items-center gap-1.5 rounded-subtle border border-line-strong px-2.5 font-medium hover:border-optic disabled:opacity-50"
            >
              <Send size={13} />
              {busyMode === "analyze" ? "分析中…" : "深度分析"}
            </button>
            <button
              type="button"
              disabled={busyMode !== null}
              onClick={() => void run(true)}
              className="inline-flex h-8 items-center gap-1.5 rounded-subtle bg-optic px-2.5 font-semibold text-[var(--control-ink)] hover:opacity-90 disabled:opacity-50"
            >
              <Sparkles size={13} />
              {busyMode === "draft" ? "生成中…" : "生成策略草案"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
