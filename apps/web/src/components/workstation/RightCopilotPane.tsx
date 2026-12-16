"use client";

import { copilotSourceLabel } from "@/lib/researchSource";

import { useCallback, useEffect, useId, useRef, useState } from "react";
import { parseErrorResponse, requestOwner } from "@/lib/httpClient";
import { resolveStreamBase, api } from "@/lib/api";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { useTerminalStore, useAuthStore, useRealtimeTickStore } from "@/stores/useTerminalStore";
import type { FlashEvent, RightPaneTab } from "@/types/terminal";
import { CopilotConversation } from "./CopilotConversation";
import { CopilotRadar } from "./CopilotRadar";
import { CopilotRules } from "./CopilotRules";
import { CopilotSpark } from "./CopilotStart";
import { StockIntelTab } from "./StockIntelTab";
import { MainlineAssistant } from "./MainlineDetail";
import { readDiagnosis } from "./copilotStream";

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
              className="font-mono-num absolute -right-0.5 top-0.5 rounded-full bg-statusDanger px-1 text-[9px] leading-[13px] text-white"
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
  onConsumedQuestion: () => void;
}

export function RightCopilotPane({ externalQuestion, target, onConsumedQuestion }: Props) {
  const id = useId();
  const tab = useTerminalStore((s) => s.rightTab);
  const setTab = useTerminalStore((s) => s.setRightTab);
  const activeSymbol = useTerminalStore((s) => s.activeSymbol);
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
  const owner = useAuthStore((s) => s.authUser?.user_id);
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
  }, [token, symbol]);

  const ask = useCallback(
    (question: string) => {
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
      if (!token) {
        openGate("登录后即可使用 AI 副驾驶诊股");
        return false;
      }
      const ts = nowTime();
      const replyId = `a-${Date.now()}`;
      const controller = new AbortController();
      const { signal } = controller;
      request.current = controller;
      setPending("diagnose");
      setTab("copilot");
      append({ id: `u-${Date.now()}`, agent: "我", role: "user", symbol, content: q, ts });
      append({ id: replyId, agent: "个股诊股助手", role: "assistant", symbol, content: "", ts });

      async function diagnose() {
        const owner = requestOwner();
        const response = await fetch(`${resolveStreamBase()}/agents/diagnose/stream`, {
          method: "POST",
          headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
          credentials: "include",
          signal,
          body: JSON.stringify({ symbol, question: q }),
        });
        if (response.status === 403) throw await parseErrorResponse(response, owner, token);
        if (response.status === 429) {
          update(replyId, "当前时段诊股次数已达上限，请稍后再试。", "额度提示");
          return;
        }
        if (response.status === 404 || response.status === 405 || (response.ok && !response.body)) {
          const result = await api.diagnoseStock(token, symbol, q);
          if (!signal.aborted) update(replyId, result.content, result.engine);
          return;
        }
        if (!response.ok || !response.body) throw new Error("Diagnosis unavailable");
        await readDiagnosis(response.body, (content, engine) => {
          if (!signal.aborted) update(replyId, content, engine);
        });
      }

      function stop() {
        update(replyId, "已停止本次诊股。", "诊股提示");
      }
      signal.addEventListener("abort", stop, { once: true });
      void diagnose()
        .catch(() => {
          if (!signal.aborted) update(replyId, "诊股暂时中断，请稍后重试。", "连接中断提示");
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
    [append, openGate, pushToast, setTab, symbol, token, update]
  );

  const conflict = !!target && target !== symbol;
  function switchTarget() {
    if (!target || request.current) return;
    useTerminalStore.setState({ lockedCopilotSymbol: target === activeSymbol ? null : target });
  }

  async function review(event?: FlashEvent) {
    if (request.current) return;
    if (!token) {
      openGate(event ? "登录后即可查看异动快评" : "登录后即可生成专属盘后复盘");
      return;
    }
    const controller = new AbortController();
    request.current = controller;
    setPending(event ? "sentinel" : "review");
    setTab("copilot");
    try {
      if (event) {
        const result = await api.sentinelBrief(token, event.igniter_symbol ?? null, event.headline);
        if (controller.signal.aborted || useAuthStore.getState().accessToken !== token) return;
        pushSentinel({
          id: `sent-manual-${Date.now()}`,
          symbol: result.symbol,
          title: result.agent,
          content: result.content,
          engineMode: result.engine,
          ts: nowTime(),
        });
      } else {
        const result = await api.dailyReview(token, tradeDate);
        if (controller.signal.aborted || useAuthStore.getState().accessToken !== token) return;
        append({
          id: `rev-${Date.now()}`,
          agent: result.agent,
          role: "assistant",
          content: result.content,
          engineMode: result.engine,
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
    <aside data-tour="copilot-pane" aria-label="副驾驶与盯盘" className="flex h-full min-h-0 w-full flex-col bg-panel">
      <CopilotTabs active={tab} id={id} />
      <div
        role="tabpanel"
        id={id + "-panel"}
        aria-labelledby={id + tab}
        className="flex min-h-0 flex-1 flex-col"
      >
        {tab === "copilot" && <MainlineAssistant symbol={symbol} busy={!!pending} />}
        {tab === "copilot" && externalQuestion && target && (
          <div className="mx-2 mb-1 grid shrink-0 gap-1 rounded-xl bg-subtle p-2.5 text-xs leading-5">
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
                    if (ask(externalQuestion)) onConsumedQuestion();
                  }}
                >
                  确认提问
                </button>
              )}
              <button className="desk-button" onClick={onConsumedQuestion}>
                {conflict ? "保留原对象" : "放弃提问"}
              </button>
            </div>
          </div>
        )}
        <CopilotConversation
          key={owner ?? "guest"}
          active={tab === "copilot"}
          locked={Boolean(locked)}
          onToggleLock={() =>
            useTerminalStore.setState({ lockedCopilotSymbol: locked ? null : activeSymbol })
          }
          name={name}
          symbol={symbol}
          onAsk={ask}
          onReview={() => void review()}
          onStop={() => request.current?.abort()}
          pending={pending}
          sourceLabel={copilotSourceLabel}
          bulletin={bulletin}
        />
        {tab === "intel" && <StockIntelTab key={symbol} onAskIntelDiagnose={ask} />}
        {tab === "radar" && (
          <CopilotRadar busy={Boolean(pending)} onAnalyze={(event) => void review(event)} />
        )}
        {tab === "rules" && <CopilotRules name={name} symbol={symbol} />}
      </div>
    </aside>
  );
}
