"use client";

import { useMemo, useState } from "react";
import { skipToken, useQuery } from "@tanstack/react-query";
import { ChevronDown, ChevronUp, Lock, Pin, ShieldCheck, Sparkles } from "lucide-react";
import { isReadOnlySession, memberUserId } from "@/lib/authSession";
import { useCopilotPinStore } from "@/stores/copilotPinStore";
import {
  fetchStockFundamentals,
  fundamentalsQueryKey,
  type StockFundamentalsResponse,
} from "@/lib/fundamentalsApi";
import { ApiError } from "@/lib/httpClient";
import { chartQuoteKey, observedAmount } from "@/lib/klineHelpers";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { IntelStockDossier, UniversalKlineResponse } from "@/types/terminal";
import { buildDeepRiskPrompt, buildPreTradeRiskChecklist } from "./riskChecklistModel";
import styles from "./StockRiskChecklistCard.module.css";

interface Props {
  symbol: string;
  stockName: string;
  anomaly?: IntelStockDossier["anomaly"] | null;
  asOfDay?: string | null;
  onAskDeepCheck: (question: string) => void;
}

interface TurnoverCand {
  source: "intraday" | "day" | "backend";
  date: string;
  observedAtMs: number | null;
  updatedAt: number;
  amount: number;
}

function observationTime(raw: string | null | undefined, tradeDate: string): number | null {
  const parts = raw?.trim().match(
    /^(?:(\d{4}-\d{2}-\d{2})[T ])?(\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?)(Z|[+-]\d{2}:?\d{2})?$/i
  );
  if (!parts) return null;
  // The feed's unzoned timestamps are Shanghai time. Only a bare clock inherits the trade date.
  const [, date, time, offset] = parts;
  const ms = Date.parse(`${date || tradeDate}T${time}${offset || "+08:00"}`);
  return Number.isFinite(ms) ? ms : null;
}

function extractChartTurnover(
  data: UniversalKlineResponse | undefined,
  expectedPeriod: "day" | "intraday",
  symbol: string,
  updatedAt: number
): TurnoverCand | null {
  if (!data || data.period !== expectedPeriod) return null;
  if (data.symbol.toUpperCase() !== symbol.toUpperCase()) return null;
  const amount = observedAmount(data.quote);
  if (amount === undefined) return null;
  const lastBar = data.bars?.length ? data.bars[data.bars.length - 1] : undefined;
  const date = (data.latest_trade_date || lastBar?.iso || "").slice(0, 10);
  const observedAtMs = observationTime(data.fetched_at, date) ?? observationTime(lastBar?.iso, date);
  return { source: expectedPeriod, date, observedAtMs, updatedAt, amount };
}

function pickFreshestTurnover(cands: TurnoverCand[]): TurnoverCand | null {
  if (cands.length === 0) return null;
  const dated = cands.filter((c) => c.date.length === 10);
  const pool =
    dated.length > 0
      ? (() => {
          const maxDate = dated.reduce((m, c) => (c.date > m ? c.date : m), "");
          return dated.filter((c) => c.date === maxDate);
        })()
      : cands;
  if (pool.length === 1) return pool[0];
  // A quote may be refreshed after midnight for the same trading day.
  // Without comparable timestamps, use cumulative daily turnover, then cache recency.
  return pool.reduce((best, cur) => {
    if (best.observedAtMs !== null && cur.observedAtMs !== null && best.observedAtMs !== cur.observedAtMs) {
      return cur.observedAtMs > best.observedAtMs ? cur : best;
    }
    if (cur.amount !== best.amount) {
      return cur.amount > best.amount ? cur : best;
    }
    return cur.updatedAt > best.updatedAt ? cur : best;
  });
}

export function StockRiskChecklistCard({
  symbol,
  stockName,
  anomaly,
  asOfDay,
  onAskDeepCheck,
}: Props) {
  const privacyBlocked = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const range = useTerminalStore((s) => s.klineRange);
  const adjust = useTerminalStore((s) => s.klineAdjustMode);
  const accessToken = useAuthStore((s) => (privacyBlocked ? null : s.accessToken));
  const authUser = useAuthStore((s) => (privacyBlocked ? null : s.authUser));
  const owner = authUser?.user_id ?? null;
  const isHistorical = Boolean(asOfDay?.trim());

  const [collapsed, setCollapsed] = useState(false);
  const [annExpanded, setAnnExpanded] = useState(false);

  const dayChartCache = useQuery<UniversalKlineResponse>({
    queryKey: chartQuoteKey(owner, symbol, "day", range, adjust),
    queryFn: skipToken,
  });
  const intradayChartCache = useQuery<UniversalKlineResponse>({
    queryKey: chartQuoteKey(owner, symbol, "intraday", range, adjust),
    queryFn: skipToken,
  });

  const fundamentalsQuery = useQuery<StockFundamentalsResponse, Error>({
    queryKey: fundamentalsQueryKey(symbol, asOfDay, owner),
    queryFn: ({ signal }) =>
      fetchStockFundamentals(symbol, {
        token: accessToken,
        asOf: asOfDay,
        signal,
      }),
    enabled: Boolean(symbol),
    staleTime: 60_000,
    retry: false,
    retryOnMount: false,
    refetchOnWindowFocus: false,
  });

  const matchedFundamentals =
    fundamentalsQuery.data?.symbol.toUpperCase() === symbol.toUpperCase()
      ? fundamentalsQuery.data
      : null;

  const isAuthLocked =
    fundamentalsQuery.isError &&
    fundamentalsQuery.error instanceof ApiError &&
    fundamentalsQuery.error.status === 401;

  const dailyChartTurnoverYi = useMemo(() => {
    if (isHistorical) return undefined;
    const cands: TurnoverCand[] = [];
    const intradayCand = extractChartTurnover(
      intradayChartCache.data,
      "intraday",
      symbol,
      intradayChartCache.dataUpdatedAt
    );
    const dayCand = extractChartTurnover(
      dayChartCache.data,
      "day",
      symbol,
      dayChartCache.dataUpdatedAt
    );
    if (intradayCand) cands.push(intradayCand);
    if (dayCand) cands.push(dayCand);
    const backendAmt = matchedFundamentals?.latest_turnover_yi;
    if (typeof backendAmt === "number" && Number.isFinite(backendAmt) && backendAmt >= 0) {
      cands.push({
        source: "backend",
        date: (matchedFundamentals?.latest_turnover_date || "").slice(0, 10),
        observedAtMs: null,
        updatedAt: fundamentalsQuery.dataUpdatedAt,
        amount: backendAmt,
      });
    }
    const winner = pickFreshestTurnover(cands);
    return winner && winner.source !== "backend" ? winner.amount : undefined;
  }, [
    isHistorical,
    matchedFundamentals,
    fundamentalsQuery.dataUpdatedAt,
    intradayChartCache.data,
    intradayChartCache.dataUpdatedAt,
    dayChartCache.data,
    dayChartCache.dataUpdatedAt,
    symbol,
  ]);

  const effectiveAnomaly = useMemo(() => {
    if (!anomaly) return null;
    if (!isHistorical) return anomaly;
    const anomDay = anomaly.trade_date?.slice(0, 10) ?? "";
    return anomDay && anomDay === asOfDay?.trim() ? anomaly : null;
  }, [anomaly, isHistorical, asOfDay]);

  const checklist = useMemo(
    () =>
      buildPreTradeRiskChecklist(
        matchedFundamentals,
        { turnoverYi: dailyChartTurnoverYi },
        effectiveAnomaly
      ),
    [matchedFundamentals, dailyChartTurnoverYi, effectiveAnomaly]
  );

  const maxFlowAbs = useMemo(() => {
    const vals = checklist.flowDays
      .map((d) => (typeof d.main_net_yi === "number" ? Math.abs(d.main_net_yi) : 0))
      .filter((v) => Number.isFinite(v) && v > 0);
    return vals.length > 0 ? Math.max(...vals) : 1;
  }, [checklist.flowDays]);

  const readOnly = isReadOnlySession(authUser, accessToken);
  const symKey = (symbol || "").trim().toUpperCase();
  const pushToast = useTerminalStore((s) => s.pushToast);
  const riskPinned = useCopilotPinStore((s) =>
    Boolean(s.bySymbol[symKey]?.some((p) => p.kind === "risk" && p.id === "pretrade-8"))
  );
  const askDisabled = privacyBlocked || readOnly || isAuthLocked;
  const pinDisabled = privacyBlocked || readOnly || isAuthLocked || checklist.overallLevel === "unknown";
  const askTitle = privacyBlocked
    ? "隐私模式下已禁用发送，避免泄露标的信息"
    : readOnly || isAuthLocked
      ? "登录个人账户后可带入副驾驶深度排雷"
      : "将本次体检红/黄灯摘要带入右侧副驾驶深度排雷";
  const pinTitle = privacyBlocked
    ? "隐私遮挡模式下已禁用钉选"
    : readOnly || isAuthLocked
      ? "登录个人账户后可钉选风控事实至参谋"
      : checklist.overallLevel === "unknown"
        ? "等待风控数据就绪后可钉选"
        : riskPinned
          ? "点击取消钉选风控摘要"
          : "将当前 8 项风控体检事实钉选至 AI 参谋托盘";

  const handleTogglePinRisk = () => {
    if (pinDisabled) return;
    const store = useCopilotPinStore.getState();
    if (riskPinned) {
      store.unpinItem(symKey, "risk", "pretrade-8");
      return;
    }
    const flagged = checklist.items
      .filter((i) => i.status === "danger" || i.status === "warn")
      .slice(0, 2)
      .map((i) => `${i.label}:${i.value_text}`)
      .join("；");
    const factText = flagged
      ? `8项风控(${checklist.counts.danger}高危/${checklist.counts.warn}留意/${checklist.counts.pass}通过)，重点:${flagged}`
      : `8项风控(${checklist.counts.danger}高危/${checklist.counts.warn}留意/${checklist.counts.pass}通过)，未见显著雷点`;
    const res = store.pinItem(
      {
        id: "pretrade-8",
        symbol: symKey,
        kind: "risk",
        label:
          checklist.counts.danger > 0
            ? `风控 · ${checklist.counts.danger}高危${checklist.counts.warn > 0 ? `${checklist.counts.warn}留意` : ""}`
            : checklist.counts.warn > 0
              ? `风控 · ${checklist.counts.warn}留意`
              : `风控 · ${checklist.counts.pass}通过`,
        factText,
      },
      { ownerKey: memberUserId(authUser, accessToken) || null }
    );
    if (!res.ok && res.reason === "limit") {
      pushToast({ title: "单个标的最多钉选 4 项事实，请先移除旧项", tone: "warn" });
    } else if (res.ok) {
      pushToast({ title: "已将风控体检钉选至 AI 参谋", tone: "success" });
    }
  };

  const handleAskDeepCheck = () => {
    if (askDisabled) return;
    onAskDeepCheck(buildDeepRiskPrompt(stockName || symbol.split(".")[0], symbol, checklist));
  };

  return (
    <section
      aria-label="交易前 8 项风控体检"
      data-testid="stock-risk-checklist-card"
      className={styles.card}
    >
      <div className={styles.header} aria-expanded={!collapsed}>
        <button
          type="button"
          aria-expanded={!collapsed}
          onClick={() => setCollapsed((v) => !v)}
          className="flex min-w-0 flex-1 items-center justify-between gap-2 text-left"
        >
          <span className={styles.titleRow}>
            <ShieldCheck className="h-3.5 w-3.5 shrink-0 text-optic" />
            <span className={styles.titleText}>交易前 8 项风控体检</span>
          </span>
          <span className={styles.pills}>
            {checklist.overallLevel === "unknown" ? (
              <span className={styles.pill} data-tone="unknown">
                {fundamentalsQuery.isFetching ? "核验中…" : "待补充数据"}
              </span>
            ) : (
              <>
                {checklist.counts.danger > 0 && (
                  <span className={`font-mono-num ${styles.pill}`} data-tone="danger">
                    {checklist.counts.danger}高危
                  </span>
                )}
                {checklist.counts.warn > 0 && (
                  <span className={`font-mono-num ${styles.pill}`} data-tone="warn">
                    {checklist.counts.warn}留意
                  </span>
                )}
                {checklist.counts.pass > 0 && (
                  <span className={`font-mono-num ${styles.pill}`} data-tone="pass">
                    {checklist.counts.pass}通过
                  </span>
                )}
              </>
            )}
            {collapsed ? (
              <ChevronDown className="h-3.5 w-3.5 text-ink2" />
            ) : (
              <ChevronUp className="h-3.5 w-3.5 text-ink2" />
            )}
          </span>
        </button>
        {!privacyBlocked && (
          <button
            type="button"
            data-testid="risk-checklist-pin-btn"
            aria-pressed={riskPinned}
            disabled={pinDisabled}
            title={pinTitle}
            onClick={handleTogglePinRisk}
            className={`inline-flex shrink-0 items-center gap-1 rounded-subtle border px-1.5 py-0.5 text-[11px] font-semibold transition-colors disabled:opacity-45 ${
              riskPinned
                ? "border-optic/55 bg-optic/15 text-optic"
                : "border-hairline bg-panel text-ink2 hover:border-optic hover:text-optic"
            }`}
          >
            <Pin className="h-3 w-3" />
            {riskPinned ? "已钉选" : "钉选至参谋"}
          </button>
        )}
      </div>

      {!collapsed && (
        <>
          {isAuthLocked && (
            <div role="status" className={styles.notice}>
              <Lock className="h-3 w-3 shrink-0 text-gold" />
              <span>登录解锁完整排雷与筹码/资金体检</span>
            </div>
          )}

          <div className={styles.grid}>
            {checklist.items.map((item) => (
              <div
                key={item.key}
                data-risk-key={item.key}
                data-risk-status={item.status}
                title={item.detail_text}
                className={styles.cell}
              >
                <div className={styles.cellTop}>
                  <span className={styles.dot} data-status={item.status} aria-hidden="true" />
                  <span className={styles.cellLabel}>{item.label}</span>
                </div>
                <div className={`font-mono-num ${styles.cellVal}`} data-status={item.status}>
                  {item.value_text}
                </div>
              </div>
            ))}
          </div>

          {checklist.flowDays.length > 0 && (
            <div className={styles.flowStrip}>
              <div className="min-w-0">
                <span className="font-medium text-ink1">近 5 日主力柱</span>
                {checklist.sanitizedFlowDays > 0 && (
                  <span className="ml-1.5 rounded bg-subtle px-1 py-0.5 text-[10px] text-gold">
                    已净化 {checklist.sanitizedFlowDays} 日异常
                  </span>
                )}
              </div>
              <div className={styles.bars} aria-label="近 5 日主力净流微图">
                {checklist.flowDays.map((day) => {
                  const val = day.main_net_yi;
                  const hasMain = typeof val === "number" && Number.isFinite(val);
                  const muted = !hasMain;
                  const pct = muted ? 35 : Math.max(18, Math.round((Math.abs(val) / maxFlowAbs) * 100));
                  const dir = muted ? "muted" : val >= 0 ? "pos" : "neg";
                  const tip = muted
                    ? `${day.trade_date} ${day.sanitized ? "异常流已净化置空" : "暂无主力数据"}`
                    : `${day.trade_date} 主力 ${val >= 0 ? "+" : ""}${val.toFixed(2)}亿${day.sanitized ? "（同日部分资金分项异常已净化）" : ""}`;
                  return (
                    <span key={day.trade_date} title={tip} className={styles.barCol}>
                      <span
                        className={styles.bar}
                        data-dir={dir}
                        style={{ height: `${pct}%` }}
                      />
                    </span>
                  );
                })}
              </div>
            </div>
          )}

          {checklist.announcements.length > 0 && (
            <div>
              <button
                type="button"
                aria-expanded={annExpanded}
                data-testid="risk-announcements-toggle"
                onClick={() => setAnnExpanded((v) => !v)}
                className={styles.annToggle}
              >
                <span>近 30 日公告明细（{checklist.announcements.length} 条）</span>
                {annExpanded ? (
                  <ChevronUp className="h-3.5 w-3.5 text-ink2" />
                ) : (
                  <ChevronDown className="h-3.5 w-3.5 text-ink2" />
                )}
              </button>
              {annExpanded && (
                <div className={styles.annList} data-testid="risk-announcements-list">
                  {checklist.announcements.map((ann, idx) => (
                    <div key={`${ann.date}-${idx}`} className={styles.annRow}>
                      <span className={styles.annTag} data-sev={ann.severity}>
                        {ann.severity === "danger" ? "高危" : ann.severity === "warn" ? "留意" : "公告"}
                      </span>
                      <time className="font-mono-num shrink-0 text-[10px] text-ink2">
                        {ann.date ? ann.date.slice(5) : "—"}
                      </time>
                      <span className="min-w-0 break-words text-ink1">{ann.title}</span>
                    </div>
                  ))}
                </div>
              )}
            </div>
          )}

          <div className={styles.footer}>
            <span className={`font-mono-num ${styles.summaryLine}`}>
              {checklist.summaryText}
            </span>
            <button
              type="button"
              data-testid="risk-checklist-ask-ai"
              disabled={askDisabled}
              title={askTitle}
              onClick={handleAskDeepCheck}
              className={styles.askBtn}
            >
              <Sparkles className="h-3 w-3" />
              带入 AI 深度排雷
            </button>
          </div>
        </>
      )}
    </section>
  );
}
