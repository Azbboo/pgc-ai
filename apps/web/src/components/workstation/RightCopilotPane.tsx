"use client";

import { copilotSourceLabel } from "@/lib/researchSource";

import { useChanOverlayStore } from "@/stores/chanOverlayStore";
import { useCallback, useEffect, useId, useRef, useState } from "react";
import { ApiError, requestOwner, requireRequestOwner, request as rest } from "@/lib/httpClient";
import { useChatModels } from "@/components/advisor/useChatModels";
import { AdvisorControlStrip } from "@/components/advisor/AdvisorControlStrip";
import {
  readable,
  advisorPatch,
  type AdvisorLens,
  type AdvisorThoughtState,
} from "@/components/advisor/advisorTypes";
import { isReadOnlySession } from "@/lib/authSession";
import { api } from "@/lib/api";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { useTerminalStore, useAuthStore, useRealtimeTickStore } from "@/stores/useTerminalStore";
import {
  composeQuestionWithPins,
  normalizePinContextDay,
  useCopilotPinStore,
} from "@/stores/copilotPinStore";
import type { FlashEvent, RightPaneTab } from "@/types/terminal";
import { CopilotConversation } from "./CopilotConversation";
import { CopilotPinTray } from "./CopilotPinTray";
import { CopilotRadar } from "./CopilotRadar";
import { CopilotRules } from "./CopilotRules";
import { CopilotSpark } from "./CopilotStart";
import { QuickStockNotes } from "@/components/shared/QuickStockNotes";
import { StockIntelTab } from "./StockIntelTab";
import { MainlineAssistant } from "./MainlineDetail";
import { streamDiagnosis } from "./copilotStream";

const TABS = [
  { id: "copilot", label: "AI 副驾驶", title: "个股解读与问答" },
  { id: "intel", label: "情报", title: "龙虎舆情" },
  { id: "radar", label: "雷达", title: "异动雷达" },
  { id: "rules", label: "盯盘", title: "盯盘规则" },
] as const;

function nowTime() {
  return new Date().toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" });
}

function CopilotTabs({ active, id }: { active: RightPaneTab; id: string }) {
  const setRightTab = useTerminalStore((s) => s.setRightTab);
  const count = useRealtimeTickStore((s) => s.ruleAlerts.length);

  return (
    <div
      role="tablist"
      aria-label="个股工具"
      className="grid h-9 shrink-0 grid-cols-[1.65fr_1fr_1fr_1fr] gap-0.5 border-b border-hairline px-1 text-[13px]"
    >
      {TABS.map((tab, index) => (
        <button
          key={tab.id}
          type="button"
          role="tab"
          title={tab.title}
          id={id + tab.id}
          aria-controls={id + "-panel"}
          tabIndex={active === tab.id ? 0 : -1}
          aria-selected={active === tab.id}
          onClick={() => setRightTab(tab.id)}
          onKeyDown={(event) => {
            const next = {
              ArrowLeft: (index + TABS.length - 1) % TABS.length,
              ArrowRight: (index + 1) % TABS.length,
              Home: 0,
              End: TABS.length - 1,
            }[event.key];
            if (next == null) return;
            event.preventDefault();
            setRightTab(TABS[next].id);
            document.getElementById(id + TABS[next].id)?.focus();
          }}
          className={`relative flex items-center justify-center gap-1 whitespace-nowrap transition-colors ${
            active === tab.id ? "font-semibold text-optic" : "font-medium text-ink2 hover:text-ink1"
          }`}
        >
          {tab.id === "copilot" && <CopilotSpark size={14} />}
          {tab.label}
          {tab.id === "rules" && count > 0 && (
            <span
              aria-label={`${count}条提醒`}
              className="font-mono-num absolute -right-0.5 top-0.5 rounded-subtle bg-statusDanger/15 px-1 text-[11px] leading-4 text-ink1"
            >
              {count}
            </span>
          )}
        </button>
      ))}
    </div>
  );
}

interface Props {
  externalQuestion: string | null;
  target: string | null;
  externalQuestionDay?: string | null;
  onConsumedQuestion: () => void;
  asOfDay?: string | null;
}

export function RightCopilotPane({
  externalQuestion,
  target,
  externalQuestionDay,
  onConsumedQuestion,
  asOfDay,
}: Props) {
  const id = useId();
  const tab = useTerminalStore((s) => s.rightTab);
  const setTab = useTerminalStore((s) => s.setRightTab);
  const activeSymbol = useTerminalStore((s) => s.activeSymbol);
  const hidden = useTerminalStore(s => s.privacyMode || s.hideSymbols || s.hideResearch);
  const locked = useTerminalStore((s) => s.lockedCopilotSymbol);
  const symbol = tab === "copilot" && locked ? locked : activeSymbol;
  const name = useTerminalStore(
    (s) =>
      s.recentSymbols.find((x) => x.symbol === symbol)?.name ||
      s.watchlistItems.find((x) => x.symbol === symbol)?.name ||
      s.researchPool.find((x) => x.symbol === symbol)?.name ||
      symbol.split(".")[0]
  );
  const tradeDate = useTerminalStore((s) => s.rollingDays.at(-1)?.iso);
  const append = useTerminalStore((s) => s.appendAgentMessage);
  const update = useTerminalStore((s) => s.updateAgentMessage);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const authUser = useAuthStore((s) => s.authUser);
  const owner = authUser?.user_id;
  const generation = useAuthStore((s) => s.generation);
  const [lens, setLens] = useState<AdvisorLens>("balanced");
  const syncChan = useCallback((context?: AdvisorThoughtState["chanMeta"]) => {
    const desk = useTerminalStore.getState();
    if (desk.privacyMode || desk.hideSymbols || desk.hideResearch || (context && context.symbol !== symbol)) return;
    const store = useChanOverlayStore.getState();
    store.enableChanAuto();
    store.setAiChanContext(context ?? { symbol, period: "day", adjustMode: "qfq" });
  }, [symbol]);
  useEffect(() => {
    if (lens === "trend_chan") syncChan();
  }, [lens, syncChan]);
  const models = useChatModels();
  const { modelId } = models;
  const [deepConsult, setDeep] = useState(false);
  const previous = useTerminalStore((s) =>
    s.agentMessages.findLast((m) => m.symbol === symbol && m.role === "assistant" && m.sessionId)
  );
  const token = useAuthStore((s) => s.accessToken);
  const bulletin = useRealtimeTickStore((s) =>
    s.sentinelPushes.find((item) => !item.symbol || item.symbol === symbol)
  );
  const pushSentinel = useRealtimeTickStore((s) => s.pushSentinel);
  const openGate = useGuestAuthGate();
  const [pending, setPending] = useState<"diagnose" | "review" | "sentinel" | null>(null);
  const request = useRef<AbortController | null>(null);

  useEffect(() => {
    setPending(null);
    return () => {
      request.current?.abort();
      request.current = null;
    };
  }, [generation, symbol]);

  const ask = useCallback(
    (question: string, retry?: AdvisorThoughtState, targetSymbol?: string, askAsOfDay?: string | null) => {
      const q = question.trim();
      if (!q) return false;
      if (q.length > 400) {
        pushToast({ title: "问题请控制在 400 字以内", tone: "warn" });
        return false;
      }
      if (request.current) {
        pushToast({ title: "正在分析，请稍后再提问", tone: "info" });
        return false;
      }
      if (isReadOnlySession(authUser, token)) {
        openGate("登录个人账户后即可使用 AI 副驾驶诊股");
        return false;
      }
      const effectiveSymbol = (targetSymbol ?? symbol).trim().toUpperCase() || symbol;
      if (locked && locked !== effectiveSymbol) {
        useTerminalStore.setState({
          lockedCopilotSymbol: effectiveSymbol === activeSymbol ? null : effectiveSymbol,
        });
      }
      const contextDay =
        askAsOfDay !== undefined
          ? normalizePinContextDay(askAsOfDay)
          : normalizePinContextDay(asOfDay);
      const activePins =
        !hidden && !retry ? useCopilotPinStore.getState().getPins(effectiveSymbol, contextDay) : [];
      const finalQuestion = composeQuestionWithPins(q, activePins, 400);
      const ts = nowTime();
      const replyId = `a-${Date.now()}`;
      const controller = new AbortController();
      const { signal } = controller;
      request.current = controller;
      setPending("diagnose");
      setTab("copilot");
      append({ id: `u-${Date.now()}`, agent: "我", role: "user", symbol: effectiveSymbol, content: finalQuestion, ts });
      const options = { lens: retry?.lens ?? lens, deepConsult: retry?.deepConsult ?? deepConsult, question: finalQuestion };
      if (options.lens === "trend_chan") syncChan();
      const prevForTarget =
        effectiveSymbol === symbol
          ? previous
          : useTerminalStore
              .getState()
              .agentMessages.findLast((m) => m.symbol === effectiveSymbol && m.role === "assistant" && m.sessionId);
      const sessionId = retry?.sessionId ?? prevForTarget?.sessionId;
      append({
        ...options,
        sessionId,
        id: replyId,
        agent: "个股诊股助手",
        role: "assistant",
        symbol: effectiveSymbol,
        content: "",
        streamStatus: "streaming",
        ts,
      });

      async function diagnose() {
        const account = requestOwner();
        const body = {
          symbol: effectiveSymbol,
          question: finalQuestion,
          session_id: sessionId,
          lens: options.lens,
          deep_consult: options.deepConsult,
          ...(modelId !== "auto" && { model_profile_id: modelId }),
        };
        let latestText = "";
        let latestEngine: string | undefined;
        let latestState: AdvisorThoughtState | undefined;
        try {
          await streamDiagnosis(body, token!, signal, (text, engine, state) => {
            if (state?.chanMeta) syncChan(state.chanMeta);
            latestText = text;
            if (engine !== undefined) latestEngine = engine;
            if (state) latestState = state;
            update(replyId, text, engine, { ...state, streamStatus: "streaming" });
          });
          if (!signal.aborted && generation === useAuthStore.getState().generation) {
            update(replyId, latestText, latestEngine, {
              ...latestState,
              statusLabel: undefined,
              streamStatus: latestState?.degraded ? "error" : "completed",
            });
          }
        } catch (error) {
          if (!(error instanceof ApiError)) throw error;
          requireRequestOwner(account);
          if (signal.aborted) return;
          if (error.status === 429) {
            update(replyId, "当前时段诊股次数已达上限，请稍后再试。", "额度提示", {
              streamStatus: "error",
            });
            return;
          }
          if (error.status !== 404 && error.status !== 405) throw error;
          const result = await rest<Record<string, unknown>>("/agents/diagnose", {
            method: "POST",
            body: JSON.stringify(body),
            signal,
            token,
          });
          requireRequestOwner(account);
          if (!signal.aborted) {
            const patch = advisorPatch({}, "done", result);
            update(
              replyId,
              readable(result.content),
              String(result.engine_mode ?? result.engine ?? ""),
              { ...patch, streamStatus: patch.degraded ? "error" : "completed" }
            );
          }
        }
      }

      function stop() {
        if (generation !== useAuthStore.getState().generation) return;
        update(replyId, "已停止本次诊股。", "诊股提示", { streamStatus: "aborted" });
      }
      signal.addEventListener("abort", stop, { once: true });
      void diagnose()
        .catch(() => {
          if (!signal.aborted && generation === useAuthStore.getState().generation)
            update(replyId, "", "连接中断提示", {
              streamStatus: "error",
              degraded: {
                reason_code: "network",
                reason_cn: "诊股回答未收完整，请重试。",
                retryable: true,
                facts_snapshot: {},
              },
            });
        })
        .finally(() => {
          signal.removeEventListener("abort", stop);
          if (controller === request.current) {
            request.current = null;
            setPending(null);
          }
        });
      return true;
    },
    [
      activeSymbol, append, asOfDay, authUser, hidden, locked, openGate, pushToast,
      setTab, symbol, token, update, generation, lens, syncChan, deepConsult, modelId, previous,
    ]
  );

  const conflict = !!target && target !== symbol;
  const lookedUpPendingDay = useCopilotPinStore((s) =>
    externalQuestion && target
      ? s.questionContextDays[`${target.trim().toUpperCase()}@@${externalQuestion.trim()}`] ?? null
      : null
  );
  const pendingContextDay =
    externalQuestion && target
      ? externalQuestionDay?.trim()
        ? normalizePinContextDay(externalQuestionDay)
        : (lookedUpPendingDay ?? normalizePinContextDay(asOfDay))
      : null;
  const effectiveContextDay =
    pendingContextDay && !conflict ? pendingContextDay : normalizePinContextDay(asOfDay);

  function switchTarget() {
    if (!target || request.current) return;
    useTerminalStore.setState({ lockedCopilotSymbol: target === activeSymbol ? null : target });
  }

  async function review(event?: FlashEvent) {
    if (request.current) return;
    if (isReadOnlySession(authUser, token)) {
      openGate(event ? "登录个人账户后即可查看异动快评" : "登录个人账户后即可生成专属盘后复盘");
      return;
    }
    const controller = new AbortController();
    request.current = controller;
    setPending(event ? "sentinel" : "review");
    setTab("copilot");
    try {
      if (event) {
        const result = await api.sentinelBrief(token, event.igniter_symbol ?? null, event.headline);
        if (controller.signal.aborted || useAuthStore.getState().generation !== generation) return;
        pushSentinel({
          id: `sent-manual-${Date.now()}`,
          symbol: result.symbol,
          title: readable(result.agent),
          content: readable(result.content),
          engineMode: result.engine_mode ?? result.engine,
          ts: nowTime(),
        });
      } else {
        const result = await api.dailyReview(token, tradeDate);
        if (controller.signal.aborted || useAuthStore.getState().generation !== generation) return;
        append({
          ...advisorPatch({}, "done", result),
          id: `rev-${Date.now()}`,
          agent: readable(result.agent),
          degraded: result.degraded
            ? {
                reason_code: result.reason_code ?? "provider_error",
                reason_cn: result.reason_cn ?? result.content,
                retryable: result.retryable ?? true,
                facts_snapshot: result.facts_snapshot ?? {},
              }
            : undefined,
          role: "assistant",
          content: readable(result.content),
          engineMode: result.engine_mode ?? result.engine,
          ts: nowTime(),
        });
      }
    } catch {
      if (!controller.signal.aborted) {
        pushToast({ title: event ? "异动解读暂不可用" : "暂时无法生成盘后复盘", tone: "danger" });
      }
    } finally {
      if (controller === request.current) {
        request.current = null;
        setPending(null);
      }
    }
  }

  return (
    <aside
      data-tour="copilot-pane"
      aria-label="副驾驶与盯盘"
      className="flex h-full min-h-0 w-full flex-col bg-panel"
    >
      <CopilotTabs active={tab} id={id} />
      <div role="tabpanel" id={id + "-panel"} aria-labelledby={id + tab} className="flex min-h-0 flex-1 flex-col">
        {!hidden && (tab === "copilot" || tab === "intel") && (
          <QuickStockNotes key={"notes/" + symbol} symbol={symbol} name={name} collapsible />
        )}
        {!hidden && tab === "copilot" && <MainlineAssistant symbol={symbol} busy={!!pending} />}
        {!hidden && tab === "copilot" && externalQuestion && target && (
          <div className="mx-2 mb-1 grid shrink-0 gap-2 rounded-card bg-subtle p-3 text-xs leading-5">
            <b>
              {conflict
                ? "当前对象 " + symbol.slice(0, 6) + " 与提问对象不同"
                : "核对后提问 · " + target.slice(0, 6)}
            </b>
            <p className="max-h-24 overflow-auto whitespace-pre-wrap break-words">{externalQuestion}</p>
            <div className="flex flex-wrap gap-1">
              {conflict ? (
                <button className="desk-button !text-optic" disabled={!!pending} onClick={switchTarget}>
                  切换至 {target.slice(0, 6)}
                </button>
              ) : (
                <button
                  className="desk-button !text-optic"
                  disabled={!!pending}
                  onClick={() => {
                    if (ask(externalQuestion, undefined, target, pendingContextDay)) {
                      useCopilotPinStore.getState().clearQuestionContextDay(target, externalQuestion);
                      onConsumedQuestion();
                    }
                  }}
                >
                  确认提问
                </button>
              )}
              <button
                className="desk-button"
                onClick={() => {
                  useCopilotPinStore.getState().clearQuestionContextDay(target, externalQuestion);
                  onConsumedQuestion();
                }}
              >
                {conflict ? "保留原对象" : "放弃提问"}
              </button>
            </div>
          </div>
        )}
        {!hidden && tab === "copilot" && (
          <AdvisorControlStrip
            {...models}
            authenticated={!isReadOnlySession(owner)}
            lens={lens}
            onLens={setLens}
            deepConsult={deepConsult}
            onDeep={setDeep}
            badges={previous?.privateBadges}
            disabled={!!pending}
          />
        )}
        <CopilotConversation
          key={owner ?? "guest"}
          active={tab === "copilot"}
          locked={Boolean(locked)}
          onToggleLock={() => useTerminalStore.setState({ lockedCopilotSymbol: locked ? null : activeSymbol })}
          name={name}
          symbol={symbol}
          onAsk={ask}
          onRetry={(msg) => (msg.question ? ask(msg.question, msg) : void review())}
          onReview={() => void review()}
          onStop={() => request.current?.abort()}
          pending={pending}
          sourceLabel={copilotSourceLabel}
          bulletin={bulletin}
          pinTray={!hidden ? <CopilotPinTray symbol={symbol} asOfDay={effectiveContextDay} /> : null}
        />
        {tab === "intel" && (
          <StockIntelTab
            key={symbol}
            onAskIntelDiagnose={(q) => ask(q, undefined, activeSymbol, normalizePinContextDay(asOfDay))}
          />
        )}
        {tab === "radar" && <CopilotRadar busy={Boolean(pending)} onAnalyze={(event) => void review(event)} />}
        {tab === "rules" && <CopilotRules name={name} symbol={symbol} />}
      </div>
    </aside>
  );
}
