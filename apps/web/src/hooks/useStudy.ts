"use client";

import type { QueryClient } from "@tanstack/react-query";
import { chartQuoteKey } from "@/lib/klineHelpers";
import type { UniversalKlineResponse } from "@/types/terminal";
import { useRouter } from "next/navigation";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { studyWatch } from "@/stores/studyViewport";
import { useResearchBridge, type Scope } from "@/stores/researchBridge";
import { useGuestAuthGate } from "./useAuthRedirect";

const frames = { day: "日线", week: "周线", month: "月线", intraday: "分时" };
export function onChart(code: string, client: QueryClient) {
  const state = useTerminalStore.getState();
  if (code !== state.activeSymbol || state.chartLayoutMode !== "single") return {};
  const owner = useAuthStore.getState().authUser?.user_id ?? null;
  const quote = client.getQueryData<UniversalKlineResponse>(
    chartQuoteKey(owner, code, state.klinePeriod, state.klineRange, state.klineAdjustMode)
  );
  if (!quote || !quote.bars.length || quote.symbol !== code || quote.period !== state.klinePeriod) return {};
  return {
    period: frames[quote.period],
    adjustment: quote.period === "intraday" ? "" : quote.adj_applied ? "前复权" : "未复权",
  };
}

export function useStudy() {
  const router = useRouter();
  const gate = useGuestAuthGate();
  return (scope: Scope) => {
    const state = useTerminalStore.getState();
    if (state.marketMode !== "CN_A" || state.hideSymbols || state.hideResearch || state.privacyMode) return;
    if (!useAuthStore.getState().authUser?.user_id) return gate("登录后可核对研究范围并创建任务");
    if (
      !scope.symbols.length ||
      scope.symbols.length > 12 ||
      !scope.symbols.every((x) => /^\d{6}\.(SH|SZ|BJ)$/.test(x))
    ) {
      return state.pushToast({ tone: "warn", title: "每次请选择 1 到 12 只沪深京股票" });
    }
    const here = window.location.pathname;
    const back = here === "/" ? "/" : here + window.location.search;
    const excerpt = scope.excerpt?.trim() ?? "";
    const question = scope.question.trim().slice(0, 2000);
    const source = scope.source?.slice(0, 80);
    const bridge = useResearchBridge.getState();
    bridge.clear();
    bridge.prepare({
      ...scope,
      source,
      question,
      returnTo: scope.returnTo ?? back,
      watch: here === "/" ? studyWatch() : undefined,
      excerpt: excerpt.slice(0, 2000),
      clipped: scope.clipped || excerpt.length > 2000 || scope.question.length > 2000,
      locked: scope.locked ?? true,
    });
    router.push("/agent?mode=study");
  };
}
