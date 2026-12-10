"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import {
  Bell,
  Bot,
  Check,
  Copy,
  FileText,
  Flame,
  Plus,
  Radio,
  RotateCcw,
  Send,
  Sparkles,
  Trash2,
} from "lucide-react";
import { API_BASE, api } from "@/lib/api";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { useTerminalStore, useAuthStore, useRealtimeTickStore } from "@/stores/useTerminalStore";
import type { FlashFilter, MonitorRule } from "@/types/terminal";
import { StockIntelTab } from "./StockIntelTab";

const RADAR_FILTERS: Array<{ id: FlashFilter; label: string }> = [
  { id: "ALL", label: "全部" },
  { id: "IGNITE", label: "早盘点火" },
  { id: "BLEED", label: "资金抽血" },
  { id: "LAGGARD", label: "午后跟风" },
];

const KIND_LABELS: Record<string, { text: string; cls: string }> = {
  IGNITE: { text: "早盘点火", cls: "bg-up/15 text-up" },
  BLEED: { text: "资金抽血", cls: "bg-purpleWarn/15 text-purpleWarn" },
  LAGGARD: { text: "午后跟风", cls: "bg-down/15 text-down" },
  ROTATION: { text: "板块轮动", cls: "bg-subtle text-ink2" },
};

/** Clean renderer for Agent replies — turns ### headings & **bold** into crisp UI elements (zero raw Markdown markers). */
function copilotSourceLabel(engine?: string): { text: string; isLlm: boolean } {
  const clean = (engine || "").trim();
  if (!clean) return { text: "量化规则视图", isLlm: false };
  if (clean.includes("大模型")) return { text: "大模型双视角", isLlm: true };
  if (clean.includes("提示") || clean.includes("中断") || clean.includes("限流")) {
    return { text: clean, isLlm: false };
  }
  return { text: "量化规则视图", isLlm: false };
}

function FormattedAgentText({ text }: { text: string }) {
  const lines = text.split("\n");
  const renderInline = (line: string) => {
    const parts = line.split(/(\*\*[^*]+\*\*)/g);
    return parts.map((p, idx) =>
      p.startsWith("**") && p.endsWith("**") ? (
        <strong key={idx} className="font-semibold text-ink1">
          {p.slice(2, -2)}
        </strong>
      ) : (
        <span key={idx}>{p}</span>
      )
    );
  };

  return (
    <div className="space-y-1 text-[11.5px] leading-relaxed text-ink2">
      {lines.map((raw, i) => {
        const line = raw.trim();
        if (!line) return <div key={i} className="h-0.5" />;
        if (line.startsWith("### ")) {
          return (
            <div key={i} className="pt-0.5 text-xs font-bold text-ink1">
              {renderInline(line.slice(4))}
            </div>
          );
        }
        if (line.startsWith("- ")) {
          return (
            <div key={i} className="flex items-start gap-1.5 pl-0.5">
              <span className="mt-1.5 h-1 w-1 shrink-0 rounded-full bg-optic" />
              <span>{renderInline(line.slice(2))}</span>
            </div>
          );
        }
        return <div key={i}>{renderInline(line)}</div>;
      })}
    </div>
  );
}

export function RightCopilotPane({ externalQuestion, onConsumedQuestion }: { externalQuestion: string | null; onConsumedQuestion: () => void }) {
  const rightTab = useTerminalStore((s) => s.rightTab);
  const setRightTab = useTerminalStore((s) => s.setRightTab);
  const activeSymbol = useTerminalStore((s) => s.activeSymbol);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const rollingDays = useTerminalStore((s) => s.rollingDays);
  const dayIdx = useTerminalStore((s) => s.dayIdx);
  const liveFlashes = useRealtimeTickStore((s) => s.liveFlashes);
  const sentinelPushes = useRealtimeTickStore((s) => s.sentinelPushes);
  const pushSentinel = useRealtimeTickStore((s) => s.pushSentinel);
  const ruleAlerts = useRealtimeTickStore((s) => s.ruleAlerts);
  const monitorRules = useTerminalStore((s) => s.monitorRules);
  const setMonitorRules = useTerminalStore((s) => s.setMonitorRules);
  const agentMessages = useTerminalStore((s) => s.agentMessages);
  const appendAgentMessage = useTerminalStore((s) => s.appendAgentMessage);
  const updateAgentMessage = useTerminalStore((s) => s.updateAgentMessage);
  const clearAgentMessages = useTerminalStore((s) => s.clearAgentMessages);
  const openStockContextMenu = useTerminalStore((s) => s.openStockContextMenu);
  const accessToken = useAuthStore((s) => s.accessToken);
  const customTrigPrice = useTerminalStore((s) => s.customTrigPrice);
  const watchlistItems = useTerminalStore((s) => s.watchlistItems);
  const researchPool = useTerminalStore((s) => s.researchPool);
  const recentSymbols = useTerminalStore((s) => s.recentSymbols);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const openGuestAuthGate = useGuestAuthGate();

  const [radarFilter, setRadarFilter] = useState<FlashFilter>("ALL");
  const [staticFlashes, setStaticFlashes] = useState<typeof liveFlashes>([]);
  const [inputQ, setInputQ] = useState("");
  const [streaming, setStreaming] = useState(false);
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const handleCopyMessage = async (id: string, text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopiedId(id);
      pushToast({ title: "已复制诊股结论到剪贴板", tone: "success" });
      window.setTimeout(() => setCopiedId((cur) => (cur === id ? null : cur)), 1800);
    } catch {
      pushToast({ title: "复制失败，请手动选中文本", tone: "warn" });
    }
  };

  // Quick rule form state
  const [ruleType, setRuleType] = useState<MonitorRule["rule_type"]>("PRICE_BELOW");
  const [threshold, setThreshold] = useState("");
  const [ruleNote, setRuleNote] = useState("");

  const chatEndRef = useRef<HTMLDivElement | null>(null);
  const streamAbortRef = useRef<AbortController | null>(null);
  const tradeDate = rollingDays[dayIdx]?.iso || "2026-11-27";

  useEffect(() => {
    return () => {
      streamAbortRef.current?.abort();
    };
  }, []);
  const activeSymUpper = activeSymbol.toUpperCase();
  const activeStockName =
    watchlistItems.find((w) => w.symbol.toUpperCase() === activeSymUpper)?.name ||
    researchPool.find((p) => p.symbol.toUpperCase() === activeSymUpper)?.name ||
    recentSymbols.find((r) => r.symbol.toUpperCase() === activeSymUpper)?.name ||
    activeSymbol.split(".")[0];

  useEffect(() => {
    setThreshold(customTrigPrice > 0 ? String(customTrigPrice) : "");
  }, [activeSymbol, customTrigPrice]);

  useEffect(() => {
    api
      .themeAnomalies(tradeDate, "ALL")
      .then((res) => setStaticFlashes(res.flash_events))
      .catch(() => {});
  }, [tradeDate]);

  useEffect(() => {
    api
      .getMonitorRules(accessToken)
      .then(setMonitorRules)
      .catch(() => {});
  }, [accessToken, setMonitorRules]);

  useEffect(() => {
    chatEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [agentMessages.length]);

  const askStockAnalyst = async (question: string) => {
    const q = question.trim();
    if (!q || streaming) return;
    if (!accessToken) {
      openGuestAuthGate("登录后即可使用专属 AI 副驾驶实时诊股");
      return;
    }
    setInputQ("");
    setStreaming(true);

    const nowTs = new Date().toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" });
    appendAgentMessage({
      id: `u-${Date.now()}`,
      agent: "我",
      role: "user",
      symbol: activeSymbol,
      content: q,
      ts: nowTs,
    });

    const replyId = `a-${Date.now() + 1}`;
    appendAgentMessage({
      id: replyId,
      agent: "个股诊股助手",
      role: "assistant",
      symbol: activeSymbol,
      content: "正在结合实时 K 线、均线、MACD 与筹码分布研判...",
      ts: nowTs,
    });

    try {
      streamAbortRef.current?.abort();
      const ctrl = new AbortController();
      streamAbortRef.current = ctrl;
      const headers: Record<string, string> = { "Content-Type": "application/json" };
      if (accessToken) headers["Authorization"] = `Bearer ${accessToken}`;
      const resp = await fetch(`${API_BASE}/agents/diagnose/stream`, {
        method: "POST",
        headers,
        credentials: "include",
        signal: ctrl.signal,
        body: JSON.stringify({ symbol: activeSymbol, question: q }),
      });

      if (resp.status === 429) {
        let detail = "当前时段诊股次数已达上限，请稍后再试";
        try {
          const errBody = await resp.json();
          if (errBody?.detail) detail = String(errBody.detail);
        } catch {
          // ignore
        }
        updateAgentMessage(replyId, detail, "额度限流提示");
        return;
      }

      if (!resp.ok || !resp.body) {
        const res = await api.diagnoseStock(accessToken, activeSymbol, q);
        updateAgentMessage(replyId, res.content, res.engine);
        return;
      }

      const reader = resp.body.getReader();
      const decoder = new TextDecoder("utf-8");
      let acc = "";
      let buf = "";
      let streamEngine = "";

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;
        buf += decoder.decode(value, { stream: true });
        const lines = buf.split("\n");
        buf = lines.pop() || "";
        for (const line of lines) {
          if (!line.startsWith("data:")) continue;
          const payload = line.slice(5).trim();
          if (payload === "[DONE]") break;
          try {
            const parsed = JSON.parse(payload);
            if (parsed.meta?.engine_mode) {
              streamEngine = String(parsed.meta.engine_mode);
              updateAgentMessage(replyId, acc || "...", streamEngine);
            }
            if (parsed.delta) {
              acc += String(parsed.delta);
              updateAgentMessage(replyId, acc, streamEngine || undefined);
            }
          } catch {
            // ignore
          }
        }
      }
    } catch (err) {
      if ((err as Error)?.name !== "AbortError") {
        updateAgentMessage(replyId, "诊股请求暂时中断，请稍后重试。", "连接中断提示");
      }
    } finally {
      streamAbortRef.current = null;
      setStreaming(false);
    }
  };

  // Triggered when user clicks "AI 诊股" from center K-line header
  useEffect(() => {
    if (externalQuestion) {
      void askStockAnalyst(externalQuestion);
      onConsumedQuestion();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [externalQuestion]);

  const handleGenerateDailyReview = async () => {
    if (streaming) return;
    if (!accessToken) {
      openGuestAuthGate("登录后即可使用 AI 副驾驶生成专属盘后复盘");
      return;
    }
    setStreaming(true);
    const ts = new Date().toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" });
    try {
      const res = await api.dailyReview(accessToken);
      appendAgentMessage({
        id: `rev-${Date.now()}`,
        agent: res.agent,
        role: "assistant",
        content: res.content,
        engineMode: res.engine,
        ts,
      });
    } catch {
      pushToast({ title: "生成盘后复盘失败", tone: "danger" });
    } finally {
      setStreaming(false);
    }
  };

  const handleSentinelAnalyze = async (symbol: string | null | undefined, headline: string) => {
    if (!accessToken) {
      openGuestAuthGate("登录后即可调用盯盘哨兵 AI 异动快评");
      return;
    }
    setRightTab("copilot");
    try {
      const res = await api.sentinelBrief(accessToken, symbol || null, headline);
      pushSentinel({
        id: `sent-manual-${Date.now()}`,
        symbol: res.symbol,
        title: `${res.agent} · 异动快评`,
        content: res.content,
        engineMode: res.engine,
        ts: new Date().toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" }),
      });
    } catch {
      pushToast({ title: "哨兵解读失败", tone: "danger" });
    }
  };

  const handleAddRule = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!accessToken) {
      openGuestAuthGate("登录后可保存个人盘中价格与止损监控规则");
      return;
    }
    const val = Number(threshold);
    if (!Number.isFinite(val) || val <= 0) {
      pushToast({ title: "请输入有效监控阈值", tone: "warn" });
      return;
    }
    try {
      await api.createMonitorRule(accessToken, {
        symbol: activeSymbol,
        name: activeStockName,
        rule_type: ruleType,
        threshold: val,
        note: ruleNote.trim() || "盘中盯盘提醒",
      });
      const latest = await api.getMonitorRules(accessToken);
      setMonitorRules(latest);
      setRuleNote("");
      pushToast({ title: `已添加盯盘规则：${activeStockName}`, tone: "success" });
    } catch (err) {
      pushToast({ title: "添加规则失败", description: String(err), tone: "danger" });
    }
  };

  const allRadar = [...liveFlashes.slice(0, 6), ...staticFlashes].filter(
    (ev) => radarFilter === "ALL" || ev.anomaly_kind === radarFilter
  );

  return (
    <aside className="flex h-full w-full shrink-0 flex-col border-t border-hairline bg-rail lg:border-l lg:border-t-0">
      {/* 4-Tab Header */}
      <div className="grid grid-cols-4 border-b border-hairline text-[11px]">
        <button
          type="button"
          onClick={() => setRightTab("copilot")}
          className={`flex items-center justify-center gap-0.5 whitespace-nowrap py-2 font-medium transition-colors ${
            rightTab === "copilot"
              ? "border-b-2 border-optic text-ink1"
              : "text-ink2 hover:text-ink1"
          }`}
        >
          <Bot className="h-3 w-3 text-optic" />
          AI 副驾驶
        </button>
        <button
          type="button"
          onClick={() => setRightTab("intel")}
          className={`flex items-center justify-center gap-0.5 whitespace-nowrap py-2 font-medium transition-colors ${
            rightTab === "intel"
              ? "border-b-2 border-purpleWarn text-ink1"
              : "text-ink2 hover:text-ink1"
          }`}
        >
          <Flame className="h-3 w-3 text-purpleWarn" />
          龙虎舆情
        </button>
        <button
          type="button"
          onClick={() => setRightTab("radar")}
          className={`flex items-center justify-center gap-0.5 whitespace-nowrap py-2 font-medium transition-colors ${
            rightTab === "radar"
              ? "border-b-2 border-up text-ink1"
              : "text-ink2 hover:text-ink1"
          }`}
        >
          <Radio className="h-3 w-3 text-up" />
          异动雷达
        </button>
        <button
          type="button"
          onClick={() => setRightTab("rules")}
          className={`relative flex items-center justify-center gap-0.5 whitespace-nowrap py-2 font-medium transition-colors ${
            rightTab === "rules"
              ? "border-b-2 border-gold text-ink1"
              : "text-ink2 hover:text-ink1"
          }`}
        >
          <Bell className="h-3 w-3 text-gold" />
          盯盘规则
          {ruleAlerts.length > 0 && (
            <span className="font-mono-num rounded-full bg-up px-1 text-[9px] font-bold text-white">
              {ruleAlerts.length}
            </span>
          )}
        </button>
      </div>

      {/* TAB 2: 龙虎舆情 (人气拥挤度 / 异动红线 / 游资席位 / 催化快讯 / 关联复盘) */}
      {rightTab === "intel" && (
        <StockIntelTab
          onAskIntelDiagnose={(q) => {
            setRightTab("copilot");
            void askStockAnalyst(q);
          }}
        />
      )}

      {/* TAB 1: AI 副驾驶 (盯盘哨兵 + 个股诊股助手 + 盘后复盘助理) */}
      {rightTab === "copilot" && (
        <div className="flex min-h-0 flex-1 flex-col">
          {/* Lightweight War Room Deep-Link Strip */}
          <div className="flex items-center justify-between gap-2 border-b border-hairline bg-subtle/60 px-2.5 py-1.5 text-[10.5px]">
            <span className="truncate text-ink2">双视角研判 / 情报选股 / 待审批提案</span>
            <Link
              href={`/agent?mode=advisor${activeSymbol ? `&symbol=${encodeURIComponent(activeSymbol)}` : ""}`}
              className="shrink-0 rounded border border-optic/40 bg-optic/10 px-2 py-0.5 font-semibold text-optic hover:bg-optic hover:text-slate-950"
            >
              打开情报作战室 ➔
            </Link>
          </div>

          {/* Pinned Live Sentinel Card */}
          {sentinelPushes.length > 0 && (
            <div className="border-b border-hairline bg-gold/8 p-2.5 text-[11px]">
              <div className="flex items-center justify-between gap-1.5">
                <span className="flex items-center gap-1 font-semibold text-gold">
                  <Sparkles className="h-3 w-3" />
                  {sentinelPushes[0].title}
                </span>
                <div className="flex items-center gap-1.5">
                  <span
                    className={`rounded px-1.5 py-0.5 text-[9.5px] font-medium ${
                      copilotSourceLabel(sentinelPushes[0].engineMode).isLlm
                        ? "bg-optic/15 text-optic"
                        : "bg-panel text-ink2"
                    }`}
                  >
                    {copilotSourceLabel(sentinelPushes[0].engineMode).text}
                  </span>
                  <span className="font-mono-num text-[10px] text-ink2">{sentinelPushes[0].ts}</span>
                </div>
              </div>
              <p className="mt-1 whitespace-pre-line leading-relaxed text-ink1">
                {sentinelPushes[0].content}
              </p>
              {sentinelPushes[0].symbol && (
                <button
                  type="button"
                  onClick={() => selectStock(sentinelPushes[0].symbol, false)}
                  className="mt-1 text-[10px] font-medium text-optic hover:underline"
                >
                  切主图看 {sentinelPushes[0].symbol} ➔
                </button>
              )}
            </div>
          )}

          {/* Scrollable Agent Conversation */}
          <div className="min-h-0 flex-1 space-y-2.5 overflow-y-auto p-3 text-xs">
            {agentMessages.map((msg) => {
              const isUser = msg.role === "user";
              const copied = copiedId === msg.id;
              return (
                <div
                  key={msg.id}
                  className={`group/msg rounded-lg p-2.5 transition-colors ${
                    isUser
                      ? "ml-6 border border-optic/35 bg-optic/10 text-ink1"
                      : "panel-card text-ink1"
                  }`}
                >
                  <div className="mb-1.5 flex items-center justify-between gap-2 text-[10px] text-ink2">
                    <div className="flex items-center gap-1.5">
                      <span className="inline-flex items-center gap-1.5 font-semibold text-optic">
                        {!isUser && <span className="h-1.5 w-1.5 rounded-full bg-optic" />}
                        {msg.agent}
                      </span>
                      {!isUser && msg.id !== "welcome-agent" && !msg.id.startsWith("welcome-agent-") && (
                        <span
                          className={`rounded px-1 py-0.5 text-[9px] font-medium ${
                            copilotSourceLabel(msg.engineMode).isLlm
                              ? "bg-optic/15 text-optic"
                              : "bg-subtle text-ink2"
                          }`}
                        >
                          {copilotSourceLabel(msg.engineMode).text}
                        </span>
                      )}
                    </div>
                    <div className="flex items-center gap-1.5">
                      {!isUser && msg.content.trim().length > 0 && (
                        <button
                          type="button"
                          onClick={() => void handleCopyMessage(msg.id, msg.content)}
                          aria-label="复制回答"
                          title="一键复制"
                          className={`inline-flex items-center gap-0.5 rounded px-1 py-0.5 text-[9.5px] transition-opacity ${
                            copied
                              ? "text-down opacity-100"
                              : "text-ink2 opacity-0 hover:bg-subtle hover:text-ink1 group-hover/msg:opacity-100"
                          }`}
                        >
                          {copied ? <Check className="h-2.5 w-2.5" /> : <Copy className="h-2.5 w-2.5" />}
                          <span>{copied ? "已复制" : "复制"}</span>
                        </button>
                      )}
                      <span className="font-mono-num">{msg.ts}</span>
                    </div>
                  </div>
                  <FormattedAgentText text={msg.content} />
                </div>
              );
            })}
            <div ref={chatEndRef} />
          </div>

          {/* Quick Prompt Chips & Input */}
          <div className="border-t border-hairline bg-panel p-2.5">
            <div className="mb-2 flex items-center justify-between gap-1">
              <div className="flex flex-wrap gap-1">
                <button
                  type="button"
                  disabled={streaming}
                  onClick={() => void askStockAnalyst(`${activeStockName} 现在能低吸吗？`)}
                  className="rounded border border-hairline bg-subtle/80 px-2 py-0.5 text-[10px] text-ink1 transition-colors hover:border-optic/60 hover:bg-subtle"
                >
                  能低吸吗？
                </button>
                <button
                  type="button"
                  disabled={streaming}
                  onClick={() => void askStockAnalyst(`帮我看看 ${activeStockName} 筹码和量价健康吗？`)}
                  className="rounded border border-hairline bg-subtle/80 px-2 py-0.5 text-[10px] text-ink1 transition-colors hover:border-optic/60 hover:bg-subtle"
                >
                  筹码与量价
                </button>
                <button
                  type="button"
                  disabled={streaming}
                  onClick={() => void askStockAnalyst(`${activeStockName} 止损位设在哪合适？`)}
                  className="rounded border border-hairline bg-subtle/80 px-2 py-0.5 text-[10px] text-ink1 transition-colors hover:border-optic/60 hover:bg-subtle"
                >
                  止损位参考
                </button>
                <button
                  type="button"
                  disabled={streaming}
                  onClick={handleGenerateDailyReview}
                  className="flex items-center gap-0.5 rounded border border-gold/40 bg-gold/10 px-2 py-0.5 text-[10px] font-medium text-gold transition-colors hover:bg-gold/20"
                >
                  <FileText className="h-2.5 w-2.5" />
                  一键盘后复盘
                </button>
              </div>
              {agentMessages.length > 1 && (
                <button
                  type="button"
                  disabled={streaming}
                  onClick={() => {
                    clearAgentMessages();
                    pushToast({ title: "已清空当前诊股对话", tone: "info" });
                  }}
                  title="清空对话重新开始"
                  className="shrink-0 rounded p-1 text-ink2 transition-colors hover:bg-subtle hover:text-ink1"
                >
                  <RotateCcw className="h-3 w-3" />
                </button>
              )}
            </div>

            <form
              onSubmit={(e) => {
                e.preventDefault();
                void askStockAnalyst(inputQ);
              }}
              className="flex items-center gap-1.5"
            >
              <input
                value={inputQ}
                onChange={(e) => setInputQ(e.target.value)}
                placeholder={`针对 ${activeStockName} 提问，如“明天高开能不能追？”`}
                className="h-8 min-w-0 flex-1 rounded-md border border-hairline bg-subtle px-2.5 text-xs text-ink1 outline-none focus:border-optic"
              />
              <button
                type="submit"
                disabled={streaming || !inputQ.trim()}
                className="flex h-8 w-8 shrink-0 items-center justify-center rounded-md bg-optic text-slate-950 hover:opacity-90 disabled:opacity-40"
              >
                <Send className="h-3.5 w-3.5" />
              </button>
            </form>
          </div>
        </div>
      )}

      {/* TAB 2: 实时异动雷达 */}
      {rightTab === "radar" && (
        <div className="flex min-h-0 flex-1 flex-col">
          <div className="flex items-center gap-1 border-b border-hairline px-2.5 py-1.5">
            {RADAR_FILTERS.map((f) => (
              <button
                key={f.id}
                type="button"
                onClick={() => setRadarFilter(f.id)}
                className={`rounded px-2 py-0.5 text-[11px] font-medium transition-colors ${
                  radarFilter === f.id
                    ? "bg-optic text-slate-950"
                    : "bg-subtle text-ink2 hover:text-ink1"
                }`}
              >
                {f.label}
              </button>
            ))}
          </div>

          <div className="min-h-0 flex-1 divide-y divide-hairline overflow-y-auto">
            {allRadar.length === 0 ? (
              <div className="m-3 rounded-xl border border-dashed border-hairline bg-subtle/35 p-5 text-center text-xs text-ink2">
                <div className="font-semibold text-ink1">当前筛选下暂无盘面异动信号</div>
                <p className="mt-1 text-[11px]">开盘后将自动推送早盘点火、资金抽血与午后跟风异动。</p>
              </div>
            ) : (
              allRadar.map((ev) => {
              const badge = KIND_LABELS[ev.anomaly_kind] || KIND_LABELS.ROTATION;
              return (
                <div
                  key={ev.event_id}
                  onClick={() => ev.igniter_symbol && selectStock(ev.igniter_symbol, false)}
                  onContextMenu={(e) => {
                    if (!ev.igniter_symbol) return;
                    e.preventDefault();
                    openStockContextMenu({
                      x: e.clientX,
                      y: e.clientY,
                      symbol: ev.igniter_symbol,
                      name: ev.sector_name,
                    });
                  }}
                  className="cursor-pointer px-3 py-2.5 transition-colors hover:bg-subtle/75"
                >
                  <div className="flex items-center justify-between gap-2 text-[11px]">
                    <div className="flex items-center gap-1.5">
                      <span className="font-mono-num text-ink2">{ev.event_time}</span>
                      <span className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${badge.cls}`}>
                        {badge.text}
                      </span>
                      <span className="font-semibold text-ink1">{ev.sector_name}</span>
                    </div>
                    <span
                      className={`font-mono-num font-bold ${
                        ev.sector_gain_pct >= 0 ? "text-up" : "text-down"
                      }`}
                    >
                      {fmtPct(ev.sector_gain_pct)}
                    </span>
                  </div>
                  <p className="mt-1 text-xs leading-snug text-ink1">{ev.headline}</p>
                  <div className="mt-1.5 flex items-center justify-between text-[10px]">
                    <span className="text-ink2">
                      {ev.igniter_symbol ? `核心：${ev.igniter_symbol}` : "板块异动"}
                    </span>
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        void handleSentinelAnalyze(ev.igniter_symbol, ev.headline);
                      }}
                      className="text-optic hover:underline"
                    >
                      哨兵解读 ➔
                    </button>
                  </div>
                </div>
              );
            })
            )}
          </div>
        </div>
      )}

      {/* TAB 3: 自选股盯盘监控规则 & 触发记录 */}
      {rightTab === "rules" && (
        <div className="flex min-h-0 flex-1 flex-col">
          {/* Quick Add Rule Form */}
          <form onSubmit={handleAddRule} className="space-y-2 border-b border-hairline bg-panel p-3 text-xs">
            <div className="flex items-center justify-between">
              <span className="font-semibold text-ink1">
                添加盯盘提醒 · <b className="text-optic">{activeStockName}</b>
              </span>
              <span className="font-mono-num text-[10px] text-ink2">{activeSymbol.split(".")[0]}</span>
            </div>

            <div className="grid grid-cols-2 gap-1.5">
              <select
                value={ruleType}
                onChange={(e) => setRuleType(e.target.value as MonitorRule["rule_type"])}
                className="rounded border border-hairline bg-subtle px-2 py-1 text-[11px] text-ink1 outline-none"
              >
                <option value="PRICE_BELOW">到价低吸 (≤ 元)</option>
                <option value="STOP_LOSS">破位止损 (≤ 元)</option>
                <option value="PRICE_ABOVE">突破追击 (≥ 元)</option>
                <option value="PCT_SURGE">盘中急拉 (≥ %)</option>
                <option value="VOL_SPIKE">放量异动 (≥ 倍)</option>
              </select>
              <input
                type="number"
                step="0.01"
                value={threshold}
                onChange={(e) => setThreshold(e.target.value)}
                placeholder="目标价 / 数值"
                className="font-mono-num rounded border border-hairline bg-subtle px-2 py-1 text-xs text-ink1 outline-none focus:border-optic"
              />
            </div>

            <div className="flex gap-1.5">
              <input
                value={ruleNote}
                onChange={(e) => setRuleNote(e.target.value)}
                placeholder="备注（如 回踩5日线低吸）"
                className="min-w-0 flex-1 rounded border border-hairline bg-subtle px-2 py-1 text-[11px] text-ink1 outline-none"
              />
              <button
                type="submit"
                className="flex shrink-0 items-center gap-1 rounded bg-gold px-2.5 py-1 text-[11px] font-semibold text-slate-950 hover:opacity-90"
              >
                <Plus className="h-3 w-3" />
                盯盘
              </button>
            </div>
          </form>

          {/* Active Rules + Triggered Alerts */}
          <div className="min-h-0 flex-1 divide-y divide-hairline overflow-y-auto">
            {ruleAlerts.length > 0 && (
              <div className="bg-up/8 p-2.5">
                <div className="mb-1 text-[10px] font-bold text-up">实时触发警报</div>
                <div className="space-y-1">
                  {ruleAlerts.slice(0, 4).map((al) => (
                    <div
                      key={al.id}
                      onClick={() => selectStock(al.symbol, false)}
                      onContextMenu={(e) => {
                        e.preventDefault();
                        openStockContextMenu({
                          x: e.clientX,
                          y: e.clientY,
                          symbol: al.symbol,
                          name: al.symbol,
                        });
                      }}
                      className="cursor-pointer rounded border border-gold/30 bg-panel px-2 py-1.5 text-[11px] transition-colors hover:border-optic/60"
                    >
                      <div className="text-ink1">{al.message}</div>
                      <div className="font-mono-num mt-0.5 text-[10px] text-ink2">{al.ts}</div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {monitorRules.length === 0 ? (
              <div className="m-3 space-y-2 rounded-xl border border-dashed border-hairline bg-subtle/35 p-5 text-center text-xs text-ink2">
                <div className="font-semibold text-ink1">
                  {accessToken ? "暂未配置盘中盯盘规则" : "登录后开启专属到价与放量盯盘"}
                </div>
                <p className="text-[11px] leading-relaxed">
                  {accessToken
                    ? "在上方输入目标价或量比倍数即可创建提醒，也可在 K 线上点击低吸线/止损线一键挂载。"
                    : "支持到价低吸、纪律止损与 240 分钟归一量比突增提醒，触发时顶栏消息中心即时弹窗。"}
                </p>
                {!accessToken && (
                  <button
                    type="button"
                    onClick={() => openGuestAuthGate("登录后可配置并同步个人盘中到价、止损与放量盯盘规则")}
                    className="mt-1 inline-flex rounded-md bg-optic px-3 py-1 text-[11px] font-bold text-slate-950"
                  >
                    立即登录
                  </button>
                )}
              </div>
            ) : (
              monitorRules.map((rule) => (
              <div
                key={rule.rule_id}
                onClick={() => selectStock(rule.symbol, false)}
                onContextMenu={(e) => {
                  e.preventDefault();
                  openStockContextMenu({
                    x: e.clientX,
                    y: e.clientY,
                    symbol: rule.symbol,
                    name: rule.name,
                  });
                }}
                className="flex cursor-pointer items-center justify-between gap-2 px-3 py-2.5 text-xs transition-colors hover:bg-subtle/75"
              >
                <div className="min-w-0">
                  <div className="flex items-center gap-1.5">
                    <span className="font-semibold text-ink1">{rule.name}</span>
                    <span
                      className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${
                        rule.rule_type === "STOP_LOSS"
                          ? "bg-down/15 text-down"
                          : "bg-gold/15 text-gold"
                      }`}
                    >
                      {rule.rule_label}
                    </span>
                  </div>
                  <div className="font-mono-num mt-0.5 text-[11px] text-ink2">
                    条件{" "}
                    <b className="text-ink1">
                      {rule.threshold}
                      {rule.rule_type === "PCT_SURGE" ? "%" : rule.rule_type === "VOL_SPIKE" ? "倍" : "元"}
                    </b>
                    {rule.rule_type === "VOL_SPIKE" && rule.live_vol != null ? (
                      <span className="ml-2">现量比 {rule.live_vol.toFixed(2)}倍</span>
                    ) : (
                      rule.live_price !== null && (
                        <span className="ml-2">现价 {fmtPrice(rule.live_price)}</span>
                      )
                    )}
                    {rule.dist_pct !== null && (
                      <span className="ml-1.5 text-gold">距 {fmtPct(rule.dist_pct)}</span>
                    )}
                  </div>
                  {rule.note && <div className="mt-0.5 truncate text-[10px] text-ink2">{rule.note}</div>}
                </div>

                <div className="flex shrink-0 items-center gap-1">
                  {rule.over_limit_paused ? (
                    <Link
                      href="/account?tab=quota"
                      onClick={(e) => e.stopPropagation()}
                      title="当前已超出套餐盯盘规则上限，升级或精简规则后自动恢复"
                      className="rounded bg-gold/15 px-1.5 py-0.5 text-[10px] font-medium text-gold hover:bg-gold/25"
                    >
                      超额暂停
                    </Link>
                  ) : (
                    <button
                      type="button"
                      onClick={async (e) => {
                        e.stopPropagation();
                        if (!accessToken) {
                          openGuestAuthGate("登录后可启停或管理个人盯盘提醒规则");
                          return;
                        }
                        try {
                          const updated = await api.toggleMonitorRule(accessToken, rule.rule_id, !rule.enabled);
                          setMonitorRules(updated);
                        } catch (err) {
                          pushToast({ title: "更新规则状态失败", description: String(err), tone: "danger" });
                        }
                      }}
                      className={`rounded px-1.5 py-0.5 text-[10px] ${
                        rule.enabled ? "bg-optic/15 text-optic" : "bg-subtle text-ink2"
                      }`}
                    >
                      {rule.enabled ? "监控中" : "已停"}
                    </button>
                  )}
                  <button
                    type="button"
                    onClick={async (e) => {
                      e.stopPropagation();
                      if (!accessToken) {
                        openGuestAuthGate("登录后可删除或管理个人盯盘提醒规则");
                        return;
                      }
                      try {
                        const updated = await api.deleteMonitorRule(accessToken, rule.rule_id);
                        setMonitorRules(updated);
                        pushToast({ title: `已删除盯盘规则：${rule.name}`, tone: "info" });
                      } catch (err) {
                        pushToast({ title: "删除规则失败", description: String(err), tone: "danger" });
                      }
                    }}
                    className="rounded p-1 text-ink2 hover:text-statusDanger"
                  >
                    <Trash2 className="h-3 w-3" />
                  </button>
                </div>
              </div>
            ))
            )}
          </div>
        </div>
      )}
    </aside>
  );
}
