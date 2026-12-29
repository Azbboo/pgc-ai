"use client";

import { useContext, useEffect, useRef, useState } from "react";
import { QueryClientContext } from "@tanstack/react-query";
import { Check, Copy, Download, EyeOff, Share2 } from "lucide-react";
import { CSS_DURATION_MS } from "@/lib/motionPresets";
import { useExitPresence, useMotionGuard } from "@/lib/useMotionGuard";
import { fundamentalsQueryKey, type StockFundamentalsResponse } from "@/lib/fundamentalsApi";
import { chartQuoteKey } from "@/lib/klineHelpers";
import {
  buildStockDiagnosisMarkdown,
  extractValidAiConclusion,
  type StockDiagnosisExportContext,
  type StockDiagnosisVpvrSummary,
} from "@/lib/stockDiagnosisMarkdown";
import { downloadStockDiagnosisPoster } from "@/lib/stockDiagnosisPoster";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { IntelStockDossier } from "@/types/intel";
import type { KlinePeriod, UniversalKlineResponse } from "@/types/terminal";
import { resolveFreshDailyTurnoverYi } from "./dailyLiquidity";
import { buildPreTradeRiskChecklist } from "./riskChecklistModel";

export interface StockShareExportPopoverProps {
  symbol: string;
  name: string;
  industry?: string | null;
  price?: number | null;
  pctChg?: number | null;
  turnoverYi?: number | null;
  tradeDate?: string | null;
  period?: KlinePeriod;
  periodLabel?: string;
  adjustLabel?: string;
  getChartCanvas?: () => HTMLCanvasElement | null;
  getVpvrSummary?: () => StockDiagnosisVpvrSummary | null;
  /** Optional override for tests that pass an already-built checklist. */
  checklistOverride?: ReturnType<typeof buildPreTradeRiskChecklist> | null;
  defaultOpen?: boolean;
}

const PRIVACY_BLOCKED_COPY = "隐私遮挡模式下已暂停导出与复制";

function isPrivacyBlockedNow(): boolean {
  const s = useTerminalStore.getState();
  return Boolean(s.privacyMode || s.hideSymbols || s.hideResearch);
}

export function StockShareExportPopover({
  symbol,
  name,
  industry,
  price,
  pctChg,
  turnoverYi,
  tradeDate,
  period,
  periodLabel,
  adjustLabel,
  getChartCanvas,
  getVpvrSummary,
  checklistOverride,
  defaultOpen = false,
}: StockShareExportPopoverProps) {
  const [open, setOpen] = useState(defaultOpen);
  const [busyPng, setBusyPng] = useState(false);
  const [copiedMd, setCopiedMd] = useState(false);
  const boxRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const mountedRef = useRef(true);
  const activeTokensRef = useRef<Set<{ aborted: boolean }>>(new Set());
  const symKey = (symbol || "").trim().toUpperCase();
  const currentSymbolRef = useRef(symKey);
  if (currentSymbolRef.current !== symKey) {
    for (const t of activeTokensRef.current) t.aborted = true;
    currentSymbolRef.current = symKey;
  }
  const queryClient = useContext(QueryClientContext);

  const privacyBlocked = useTerminalStore(
    (s) => s.privacyMode || s.hideSymbols || s.hideResearch
  );
  const authGen = useAuthStore((s) => s.generation);
  const { motionPaused } = useMotionGuard();
  const prevContextRef = useRef(`${symKey}|${authGen}`);
  const contextKey = `${symKey}|${authGen}`;
  const contextChanged = prevContextRef.current !== contextKey;
  const present = useExitPresence(
    open && !contextChanged,
    CSS_DURATION_MS.popoverOut,
    motionPaused || privacyBlocked || contextChanged
  );
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const pushToast = useTerminalStore((s) => s.pushToast);

  useEffect(() => {
    if (prevContextRef.current !== contextKey) {
      prevContextRef.current = contextKey;
      setOpen(false);
    }
  }, [contextKey]);

  useEffect(() => {
    mountedRef.current = true;
    const tokens = activeTokensRef.current;
    return () => {
      mountedRef.current = false;
      for (const t of tokens) t.aborted = true;
    };
  }, []);

  useEffect(() => {
    if (!open) return;
    const onOutside = (event: PointerEvent) => {
      if (!boxRef.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", onOutside);
    return () => document.removeEventListener("pointerdown", onOutside);
  }, [open]);

  useEffect(() => {
    if (!copiedMd) return;
    const timer = globalThis.setTimeout(() => setCopiedMd(false), 1800);
    return () => globalThis.clearTimeout(timer);
  }, [copiedMd]);

  const buildContext = (): StockDiagnosisExportContext => {
    const auth = useAuthStore.getState();
    const desk = useTerminalStore.getState();
    const owner = auth.authUser?.user_id ?? null;
    const effectivePeriod: KlinePeriod = period ?? desk.klinePeriod;
    const isDailyOrIntraday = effectivePeriod === "day" || effectivePeriod === "intraday";

    let checklist = checklistOverride ?? null;
    if (!checklist && queryClient && symKey) {
      const fundKey = fundamentalsQueryKey(symKey, null, owner);
      const fundState = queryClient.getQueryState<StockFundamentalsResponse>(fundKey);
      const fundamentals = queryClient.getQueryData<StockFundamentalsResponse>(fundKey) ?? null;

      const dayKey = chartQuoteKey(owner, symKey, "day", desk.klineRange, desk.klineAdjustMode);
      const dayState = queryClient.getQueryState<UniversalKlineResponse>(dayKey);
      const dayChart = queryClient.getQueryData<UniversalKlineResponse>(dayKey) ?? null;

      const intraKey = chartQuoteKey(owner, symKey, "intraday", desk.klineRange, desk.klineAdjustMode);
      const intraState = queryClient.getQueryState<UniversalKlineResponse>(intraKey);
      const intradayChart = queryClient.getQueryData<UniversalKlineResponse>(intraKey) ?? null;

      const dossier =
        queryClient.getQueryData<IntelStockDossier>([
          "stock-dossier",
          symKey,
          owner ?? "guest",
          false,
        ]) ?? null;

      // Always compare daily-grade sources (day cache, intraday cache, backend) across all chart periods;
      // strictly forbid week/month aggregated chart turnover from acting as a fallback.
      const freshDailyTurnoverYi =
        resolveFreshDailyTurnoverYi({
          symbol: symKey,
          fundamentals,
          fundamentalsUpdatedAt: fundState?.dataUpdatedAt ?? 0,
          dayChart,
          dayChartUpdatedAt: dayState?.dataUpdatedAt ?? 0,
          intradayChart,
          intradayChartUpdatedAt: intraState?.dataUpdatedAt ?? 0,
        }) ??
        (isDailyOrIntraday && !dayChart && !intradayChart && !fundamentals && typeof turnoverYi === "number"
          ? turnoverYi
          : undefined);

      if (fundamentals || dossier?.anomaly || typeof freshDailyTurnoverYi === "number") {
        checklist = buildPreTradeRiskChecklist(
          fundamentals,
          { turnoverYi: freshDailyTurnoverYi },
          dossier?.anomaly ?? null
        );
      }
    }

    const aiConclusion = extractValidAiConclusion(
      useTerminalStore.getState().agentMessages,
      symKey
    );

    return {
      symbol: symKey,
      name: name || symKey.split(".")[0],
      industry,
      price,
      pctChg,
      turnoverYi,
      tradeDate,
      periodLabel,
      adjustLabel,
      vpvr: getVpvrSummary?.() ?? null,
      checklist,
      aiConclusion,
    };
  };

  const createExportGuard = () => {
    const authSnap = useAuthStore.getState();
    const deskSnap = useTerminalStore.getState();
    const capturedOwner = authSnap.authUser?.user_id ?? null;
    const capturedGen = authSnap.generation;
    const capturedActiveSym = deskSnap.activeSymbol;
    const capturedPropSym = symKey;
    const token = { aborted: false };
    activeTokensRef.current.add(token);

    const tripIfInvalid = () => {
      if (token.aborted) return;
      if (!mountedRef.current || isPrivacyBlockedNow()) {
        token.aborted = true;
        return;
      }
      const curAuth = useAuthStore.getState();
      if (
        (curAuth.authUser?.user_id ?? null) !== capturedOwner ||
        curAuth.generation !== capturedGen
      ) {
        token.aborted = true;
        return;
      }
      if (
        currentSymbolRef.current !== capturedPropSym ||
        useTerminalStore.getState().activeSymbol !== capturedActiveSym
      ) {
        token.aborted = true;
      }
    };

    // Irreversibly latch cancellation on the very first privacy/auth/symbol transition (prevents ABA leaks).
    const unsubDesk = useTerminalStore.subscribe(tripIfInvalid);
    const unsubAuth = useAuthStore.subscribe(tripIfInvalid);
    tripIfInvalid();

    return {
      token,
      shouldAbort: () => {
        tripIfInvalid();
        return token.aborted;
      },
      dispose: () => {
        unsubDesk();
        unsubAuth();
        activeTokensRef.current.delete(token);
      },
    };
  };

  const handleExportPng = async () => {
    if (privacyBlocked || isPrivacyBlockedNow()) {
      pushToast({ title: PRIVACY_BLOCKED_COPY, tone: "warn" });
      return;
    }
    if (busyPng) return;
    setBusyPng(true);
    const guard = createExportGuard();
    let chartCanvas: HTMLCanvasElement | null = null;
    try {
      chartCanvas = getChartCanvas?.() ?? null;
      const ctx = buildContext();
      const { filename, aborted } = await downloadStockDiagnosisPoster(ctx, {
        opticTheme,
        colorScheme,
        chartCanvas,
        abortToken: guard.token,
        shouldAbort: guard.shouldAbort,
      });
      if (aborted || guard.shouldAbort()) return;
      pushToast({
        title: "诊断分享海报已导出",
        description: filename,
        tone: "success",
      });
      setOpen(false);
    } catch {
      if (!guard.shouldAbort()) {
        pushToast({ title: "海报导出失败，请稍后重试", tone: "danger" });
      }
    } finally {
      guard.dispose();
      if (chartCanvas && !chartCanvas.isConnected) {
        chartCanvas.width = 0;
        chartCanvas.height = 0;
      }
      if (mountedRef.current) setBusyPng(false);
    }
  };

  const handleCopyMarkdown = async () => {
    if (privacyBlocked || isPrivacyBlockedNow()) {
      pushToast({ title: PRIVACY_BLOCKED_COPY, tone: "warn" });
      return;
    }
    const guard = createExportGuard();
    try {
      const md = buildStockDiagnosisMarkdown(buildContext());
      if (guard.shouldAbort()) return;
      if (
        typeof navigator === "undefined" ||
        !navigator.clipboard ||
        typeof navigator.clipboard.writeText !== "function"
      ) {
        throw new Error("clipboard unavailable");
      }
      await navigator.clipboard.writeText(md);
      if (guard.shouldAbort()) return;
      setCopiedMd(true);
      pushToast({ title: "Markdown 诊断简报已复制到剪贴板", tone: "success" });
    } catch {
      if (!guard.shouldAbort()) {
        pushToast({ title: "复制失败，请检查浏览器剪贴板权限", tone: "danger" });
      }
    } finally {
      guard.dispose();
    }
  };

  return (
    <div
      ref={boxRef}
      className="relative"
      onKeyDown={(e) => {
        if (open && e.key === "Escape") {
          e.stopPropagation();
          setOpen(false);
          triggerRef.current?.focus();
        }
      }}
    >
      <button
        ref={triggerRef}
        type="button"
        data-testid="stock-share-export-trigger"
        aria-label="分享诊断简报"
        aria-expanded={open}
        aria-haspopup="menu"
        title={
          privacyBlocked
            ? PRIVACY_BLOCKED_COPY
            : "导出诊断分享海报或复制 Markdown 简报"
        }
        onClick={() => setOpen((v) => !v)}
        className={`desk-button ${privacyBlocked ? "opacity-70" : ""}`}
      >
        <Share2 size={15} />
        <span className="hidden xl:inline">分享</span>
      </button>

      {present && (
        <div
          role="menu"
          data-testid="stock-share-export-menu"
          data-state={open ? "open" : "closed"}
          aria-hidden={!open || undefined}
          inert={!open ? true : undefined}
          aria-label="单股诊断分享导出"
          className="glass-surface pgc-overlay-popover absolute right-0 top-full z-40 mt-1.5 w-60 rounded-xl border border-line-strong p-2 text-xs shadow-xl"
        >
          <div className="mb-1.5 flex items-center justify-between px-1.5 text-[11px] font-semibold text-ink2">
            <span>单股诊断导出</span>
            <span className="font-mono-num text-[10px]">
              {privacyBlocked ? "已隐藏" : symKey.split(".")[0]}
            </span>
          </div>

          {privacyBlocked && (
            <div
              role="status"
              data-testid="share-privacy-banner"
              className="mb-2 flex items-start gap-1.5 rounded-lg border border-gold/40 bg-gold/10 px-2 py-1.5 text-[11px] leading-snug text-ink1"
            >
              <EyeOff className="mt-0.5 h-3.5 w-3.5 shrink-0 text-gold" />
              <span>{PRIVACY_BLOCKED_COPY}</span>
            </div>
          )}

          <div className="space-y-1">
            <button
              type="button"
              role="menuitem"
              data-testid="export-diagnosis-png"
              disabled={!open || privacyBlocked || busyPng}
              onClick={() => void handleExportPng()}
              className="flex w-full items-start gap-2 rounded-lg px-2 py-2 text-left transition-colors hover:bg-subtle disabled:cursor-not-allowed disabled:opacity-45"
            >
              <Download className="mt-0.5 h-3.5 w-3.5 shrink-0 text-optic" />
              <span className="min-w-0 flex-1">
                <span className="block font-semibold text-ink1">
                  {busyPng ? "正在渲染高清海报…" : "导出分享图 PNG"}
                </span>
                <span className="block text-[11px] text-ink2">
                  2× 暗房长图含主图、筹码与 8 项风控
                </span>
              </span>
            </button>

            <button
              type="button"
              role="menuitem"
              data-testid="copy-diagnosis-markdown"
              disabled={!open || privacyBlocked}
              onClick={() => void handleCopyMarkdown()}
              className="flex w-full items-start gap-2 rounded-lg px-2 py-2 text-left transition-colors hover:bg-subtle disabled:cursor-not-allowed disabled:opacity-45"
            >
              {copiedMd ? (
                <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-up" />
              ) : (
                <Copy className="mt-0.5 h-3.5 w-3.5 shrink-0 text-gold" />
              )}
              <span className="min-w-0 flex-1">
                <span className="block font-semibold text-ink1">
                  {copiedMd ? "已复制 Markdown 简报" : "复制 Markdown 简报"}
                </span>
                <span className="block text-[11px] text-ink2">
                  结构化文本，适配笔记与社群复盘
                </span>
              </span>
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
