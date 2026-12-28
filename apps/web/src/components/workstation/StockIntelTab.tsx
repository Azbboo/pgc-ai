"use client";

import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Flame, Newspaper, RefreshCw, ShieldAlert, Sparkles, Users } from "lucide-react";
import Link from "next/link";
import { api } from "@/lib/api";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { reviewApi } from "@/lib/reviewApi";
import { tradingAgentApi } from "@/lib/tradingAgentApi";
import { StockIntelSeats } from "./StockIntelSeats";
import { StockRiskChecklistCard } from "./StockRiskChecklistCard";
import { StockExRightsStrip } from "./StockExRightsStrip";
import { StockHoldersQaCard } from "./StockHoldersQaCard";
import { StockKolReviewsCard } from "@/components/workstation/StockKolReviewsCard";
import { useTerminalStore, useAuthStore } from "@/stores/useTerminalStore";
function crowdingBadgeCls(tone: string) {
  if (tone === "up") return "border-up/50 bg-up/15 text-up";
  if (tone === "warn") return "border-purpleWarn/60 bg-purpleWarn/15 text-purpleWarn";
  if (tone === "gold") return "border-gold/50 bg-gold/15 text-gold";
  return "border-hairline bg-subtle text-ink2";
}

function anomalyRiskStyle(level: string) {
  if (level === "DANGER")
    return {
      label: "红线预警",
      cls: "bg-purpleWarn/15 text-purpleWarn border-purpleWarn/50",
      bar: "bg-purpleWarn",
    };
  if (level === "WATCH")
    return { label: "重点观察", cls: "bg-gold/15 text-gold border-gold/50", bar: "bg-gold" };
  return { label: "空间充裕", cls: "bg-down/15 text-down border-down/40", bar: "bg-down" };
}

function crossGradeCls(grade: string) {
  if (grade === "共振关注") return "bg-up/15 text-up border-up/40";
  if (grade === "一致防坑" || grade === "高位回避")
    return "bg-purpleWarn/15 text-purpleWarn border-purpleWarn/50";
  if (grade === "谨慎回避") return "bg-down/15 text-down border-down/40";
  return "bg-gold/15 text-gold border-gold/40";
}

export function StockIntelTab({
  onAskIntelDiagnose,
  symbol,
  asOfDay,
}: {
  onAskIntelDiagnose: (question: string) => void;
  symbol?: string;
  asOfDay?: string;
}) {
  const activeSymbol = useTerminalStore((s) => symbol ?? s.activeSymbol);
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideResearch);
  const accessToken = useAuthStore((s) => (hidden ? null : s.accessToken));
  const owner = useAuthStore((s) => (hidden ? null : (s.authUser?.user_id ?? null)));
  const setEchelonMode = useTerminalStore((s) => s.setEchelonMode);
  const setSafetySpaceFocusSymbol = useTerminalStore((s) => s.setSafetySpaceFocusSymbol);
  const closeQuickView = useTerminalStore((s) => s.closeQuickView);
  const openSeatDossier = useTerminalStore((s) => s.openSeatDossier);

  const options = {
    staleTime: 15_000,
    retry: false,
    refetchOnWindowFocus: false,
    enabled: !!activeSymbol,
  };
  const intel = useQuery({
    ...options,
    queryKey: ["stock-dossier", activeSymbol, owner, hidden],
    queryFn: () => api.intelStockDossier(activeSymbol, accessToken),
  });
  const verdict = useQuery({
    ...options,
    queryKey: ["stock-verdict", activeSymbol, owner],
    enabled: !hidden && !!activeSymbol,
    queryFn: () => tradingAgentApi.getStockVerdict(activeSymbol, accessToken),
  });
  const seats = useQuery({
    ...options,
    queryKey: ["stock-seats", activeSymbol],
    queryFn: () => reviewApi.singleStockHoldings(activeSymbol, 20, "all_active", "calibrated"),
  });
  const dossier = intel.data?.symbol.toUpperCase() === activeSymbol ? intel.data : null;
  const agentVerdict = !hidden && verdict.data?.symbol.toUpperCase() === activeSymbol ? verdict.data : null;
  const stockHoldings = seats.data?.symbol.toUpperCase() === activeSymbol ? seats.data : null;
  const loading = intel.isFetching;
  const refreshing = loading || seats.isFetching || verdict.isFetching;
  const handleRefresh = () => {
    void intel.refetch();
    void seats.refetch();
    if (!hidden) void verdict.refetch();
  };

  if (loading && !dossier) {
    return (
      <div className="flex flex-1 items-center justify-center p-6 text-xs text-ink2">
        正在查询 {activeSymbol.split(".")[0]} 的龙虎榜与人气排名…
      </div>
    );
  }

  if (!dossier) {
    return (
      <div className="flex flex-1 flex-col items-center justify-center gap-3 p-6 text-xs text-ink2">
        暂无该股情报记录，可切换股票或重新加载
        <button
          type="button"
          onClick={handleRefresh}
          className="rounded-md bg-optic/10 px-3 py-2 text-optic hover:bg-optic/20"
        >
          重新加载
        </button>
      </div>
    );
  }

  const crowd = dossier.crowding;
  const anom = dossier.anomaly;
  const anomMeta = anomalyRiskStyle(anom?.risk_level || "SAFE");

  return (
    <div className="min-h-0 flex-1 space-y-1 overflow-y-auto overscroll-contain text-xs">
      {/* Header Bar */}
      <div className="flex items-center justify-between gap-2 px-4 py-3">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5">
            <span className="truncate text-sm font-semibold text-ink1">
              {symbol ? "人气与席位" : dossier.name}
            </span>
            <span className="font-mono-num text-xs text-ink2">
              {symbol ? dossier.popularity.trade_date : dossier.code}
            </span>
            {dossier.boards > 0 && (
              <span className="font-mono-num rounded bg-up/15 px-1 text-[11px] font-bold text-up">
                {dossier.boards}板
              </span>
            )}
          </div>
          {dossier.popularity.entries.length > 0 ? (
            <div className="mt-1 flex flex-wrap gap-1">
              {dossier.popularity.entries.slice(0, 3).map((e) => (
                <span
                  key={`${e.source}-${e.rank_num}`}
                  className="font-mono-num rounded bg-subtle px-1.5 py-0.5 text-[11px] text-ink1"
                >
                  {e.source_label} #{e.rank_num}
                  {(e.rank_change ?? 0) > 0 && <b className="ml-0.5 text-up">↑{e.rank_change}</b>}
                  {(e.rank_change ?? 0) < 0 && (
                    <b className="ml-0.5 text-down">↓{Math.abs(e.rank_change ?? 0)}</b>
                  )}
                </span>
              ))}
            </div>
          ) : (
            <div className="mt-0.5 text-[11px] text-ink2">暂无人气榜记录</div>
          )}
        </div>

        <div className="flex shrink-0 items-center gap-1">
          <button
            type="button"
            onClick={handleRefresh}
            disabled={refreshing}
            title="刷新情报"
            className="rounded border border-hairline bg-subtle p-1.5 text-ink2 hover:border-optic hover:text-ink1"
          >
            <RefreshCw className={`h-3 w-3 ${refreshing ? "animate-spin text-optic" : ""}`} />
          </button>
          <button
            type="button"
            onClick={() =>
              onAskIntelDiagnose(
                `请结合${dossier.name}当前的人气拥挤度、游资龙虎榜席位与监管异动红线，研判明日是低吸机会还是一致兑现风险？`
              )
            }
            className="flex items-center gap-1 rounded bg-optic/15 px-2 py-1 text-xs font-semibold text-optic hover:bg-optic hover:text-[var(--control-ink)]"
          >
            <Sparkles className="h-3 w-3" />
            AI解读
          </button>
        </div>
      </div>

      {intel.isError && (
        <p role="status" className="px-4 text-gold">
          刷新未完成，暂时保留上一次的结果
        </p>
      )}
      <StockRiskChecklistCard
        key={`risk-${activeSymbol}-${asOfDay ?? "live"}`}
        symbol={activeSymbol}
        stockName={dossier.name}
        anomaly={dossier.anomaly}
        asOfDay={asOfDay}
        onAskDeepCheck={onAskIntelDiagnose}
      />
      <StockExRightsStrip symbol={activeSymbol} asOfDay={asOfDay} />
      <StockHoldersQaCard symbol={activeSymbol} stockName={dossier.name} asOfDay={asOfDay} />
      {/* Latest Intelligence Agent Verdict & Evidence Card */}
      {agentVerdict?.has_verdict && agentVerdict.pick && (
        <div className="space-y-2 bg-optic/5 px-4 py-3">
          <div className="flex items-center justify-between gap-2">
            <strong className="text-[13px] text-ink1">
              情报研判 · {agentVerdict.pick.grade === "AVOID" ? "回避" : `${agentVerdict.pick.grade}级`}
            </strong>
            <span className="font-mono-num mr-auto text-[11px] text-ink2">
              {agentVerdict.pick.trade_date?.slice(5)}
            </span>
            <Link
              href={`/agent?mode=advisor&symbol=${encodeURIComponent(activeSymbol)}`}
              className="whitespace-nowrap text-optic hover:underline"
            >
              问参谋 ↗
            </Link>
          </div>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-ink2">
            <span>
              低吸{" "}
              <b className="font-mono-num text-gold">
                {fmtPrice(agentVerdict.pick.strike_low)}–{fmtPrice(agentVerdict.pick.strike_high)}
              </b>
            </span>
            <span>
              止损 <b className="font-mono-num text-purpleWarn">{fmtPrice(agentVerdict.pick.stop_price)}</b>
            </span>
          </div>
          <p className="text-xs leading-relaxed text-ink1">{agentVerdict.pick.conviction_summary}</p>
          {agentVerdict.evidence_items.length > 0 && (
            <div className="space-y-0.5 border-t border-hairline/70 pt-1 text-[11px] text-ink2">
              {agentVerdict.evidence_items.slice(0, 2).map((ev) => (
                <div key={ev.item_id} className="truncate">
                  [{ev.source_name}] {ev.title}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Notable Trader / KOL Stock Reviews Main Card */}
      {!hidden && (
        <StockKolReviewsCard key={activeSymbol + owner} symbol={activeSymbol} stockName={dossier.name} />
      )}

      {/* Card 1: Popularity Crowding & Cross-Check Verdict */}
      <div className="px-4 py-3">
        <div className="flex items-center justify-between gap-2">
          <span className="flex items-center gap-1 font-semibold text-ink1">
            <Flame className="h-3.5 w-3.5 text-up" />
            盘面 × 舆情交叉定性
          </span>
          <span
            className={`rounded border px-1.5 py-0.5 text-[11px] font-bold ${crowdingBadgeCls(crowd.tone)}`}
          >
            {crowd.signal_label}
          </span>
        </div>
        {crowd.crowd_score != null && (
          <div className="mt-2 flex items-center gap-2">
            <span className="text-[11px] text-ink2">拥挤度</span>
            <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-subtle">
              <div
                className={`h-full rounded-full ${
                  crowd.crowd_score >= 75 ? "bg-purpleWarn" : crowd.crowd_score >= 50 ? "bg-gold" : "bg-optic"
                }`}
                style={{ width: `${Math.min(100, Math.max(0, crowd.crowd_score))}%` }}
              />
            </div>
            <span className="font-mono-num text-xs font-bold text-ink1">{crowd.crowd_score}分</span>
          </div>
        )}
        <p className="mt-1.5 text-xs leading-relaxed text-ink2">{crowd.verdict_text}</p>
      </div>

      {/* Card 2: Regulatory Anomaly Redline Gauge */}
      {anom && (
        <div className="px-4 py-3">
          <div className="flex items-center justify-between gap-2">
            <span className="flex items-center gap-1 font-semibold text-ink1">
              <ShieldAlert className="h-3.5 w-3.5 text-purpleWarn" />
              异动参考{" "}
              <time className="font-mono-num text-[11px] font-normal text-ink2">
                {anom.trade_date?.slice(5)}
              </time>
            </span>
            <span className={`rounded border px-1.5 py-0.5 text-[11px] font-semibold ${anomMeta.cls}`}>
              {anomMeta.label} · 余{" "}
              {anom.room_to_trigger_pct != null ? anom.room_to_trigger_pct.toFixed(1) + "%" : "—"}
            </span>
          </div>
          <div className="font-mono-num mt-1.5 grid grid-cols-2 gap-1.5 text-xs">
            <div className="rounded bg-subtle px-2 py-1 text-ink2">
              10日偏离{" "}
              <b className="text-ink1">
                {anom.dev_10d_pct != null ? anom.dev_10d_pct.toFixed(1) + "%" : "—"}
              </b>{" "}
              / 100%
            </div>
            <div className="rounded bg-subtle px-2 py-1 text-ink2">
              30日偏离{" "}
              <b className="text-ink1">
                {anom.dev_30d_pct != null ? anom.dev_30d_pct.toFixed(1) + "%" : "—"}
              </b>{" "}
              / 200%
            </div>
          </div>
          {(anom.t1_safe_cap_price || 0) > 0 && (
            <div className="font-mono-num mt-1.5 flex flex-wrap items-center justify-between gap-1 rounded bg-subtle/80 px-2 py-1 text-[11px] text-ink2">
              <span>
                次日模拟上限 <b className="text-gold">¥{anom.t1_safe_cap_price!.toFixed(2)}</b>
              </span>
              {(anom.t1_trigger_price || 0) > 0 && (
                <span>
                  触线 <b className="text-purpleWarn">¥{anom.t1_trigger_price!.toFixed(2)}</b>
                </span>
              )}
              {(anom.ord_anomaly_count_10d || 0) > 0 && (
                <span className="text-gold">
                  普通异动 {anom.ord_anomaly_count_10d}/{anom.ord_anomaly_limit ?? 4}次
                </span>
              )}
            </div>
          )}
          {anom.mini_days && anom.mini_days.length > 0 && (
            <div className="mt-1.5 grid grid-cols-5 gap-1">
              {anom.mini_days.map((md) => (
                <div
                  key={md.day_idx}
                  className={`font-mono-num rounded border px-1 py-1 text-center text-[11px] ${
                    md.status === "LIMIT_UP"
                      ? "border-amber-500/80 bg-amber-400/85 font-bold text-amber-950"
                      : md.status === "PARTIAL"
                        ? "border-gold/35 bg-gold/15 text-ink1"
                        : "border-optic/20 bg-optic/10 text-ink2"
                  }`}
                >
                  <div className="text-[11px] opacity-80">{md.label}</div>
                  <div>
                    {md.pct_chg >= 0 ? "+" : ""}
                    {md.pct_chg.toFixed(1)}%
                  </div>
                </div>
              ))}
            </div>
          )}
          <div className="mt-1.5 flex items-center justify-between gap-2">
            <p className="text-xs leading-relaxed text-ink2">{anom.forecast_note}</p>
            <Link
              href="/theme?panel=echelon&tab=safety"
              onClick={() => {
                setEchelonMode("SAFETY");
                setSafetySpaceFocusSymbol(dossier.symbol);
                closeQuickView();
              }}
              className="shrink-0 rounded border border-gold/40 bg-gold/10 px-2 py-0.5 text-[11px] font-semibold text-gold hover:bg-gold/20"
            >
              十日推演 →
            </Link>
          </div>
        </div>
      )}

      {/* Card 2.5: Estimated Active Hot-Money Holdings */}
      {stockHoldings && stockHoldings.positions.length > 0 && (
        <div className="space-y-2 px-4 py-3">
          <div className="flex items-center justify-between gap-2">
            <span className="flex items-center gap-1 font-semibold text-ink1">
              <Users className="h-3.5 w-3.5 text-up" />
              近20日在场席位推算持仓
            </span>
            <span className="font-mono-num text-xs font-bold text-up">
              合计{" "}
              {stockHoldings.est_holding_yi >= 1
                ? `${stockHoldings.est_holding_yi.toFixed(2)}亿`
                : `${Math.round(stockHoldings.est_holding_yi * 10000)}万`}
              {" · "}
              {stockHoldings.holder_count} 路
            </span>
          </div>
          <div className="space-y-1">
            {stockHoldings.positions.slice(0, 5).map((h) => (
              <div
                key={h.holder_key}
                className="flex items-center justify-between gap-2 rounded bg-subtle/75 px-2 py-1 text-xs"
              >
                <div className="flex min-w-0 items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => openSeatDossier(h.holder_name)}
                    className="truncate font-bold text-optic hover:underline"
                  >
                    {h.holder_name}
                  </button>
                  <span
                    className={`shrink-0 rounded px-1 py-0.5 text-[11px] font-semibold ${
                      h.status === "ACTIVE"
                        ? "bg-up/15 text-up"
                        : h.status === "WATCH"
                          ? "bg-gold/15 text-gold"
                          : "bg-panel text-ink2"
                    }`}
                  >
                    {h.status_label}
                  </span>
                </div>
                <div className="font-mono-num flex shrink-0 items-center gap-2">
                  <span className="font-semibold text-ink1">
                    {h.est_holding_yi >= 1
                      ? `${h.est_holding_yi.toFixed(2)}亿`
                      : `${Math.round(h.est_holding_yi * 10000)}万`}
                  </span>
                  <span className={h.unrealized_pct >= 0 ? "text-up" : "text-down"}>
                    {fmtPct(h.unrealized_pct)}
                  </span>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      <StockIntelSeats lhb={dossier.lhb} />

      {/* Card 4: Catalysts & Limit-Up Reasons */}
      <div className="px-4 py-3">
        <div className="flex items-center justify-between">
          <span className="flex items-center gap-1 font-semibold text-ink1">
            <Newspaper className="h-3.5 w-3.5 text-optic" />
            涨停逻辑与催化快讯
          </span>
          <span className="font-mono-num text-[11px] text-ink2">{dossier.catalysts.length}条</span>
        </div>
        {dossier.catalysts.length === 0 ? (
          <div className="py-2.5 text-center text-xs text-ink2">暂无直接关联催化快讯</div>
        ) : (
          <div className="mt-1.5 space-y-1.5">
            {dossier.catalysts.slice(0, 4).map((c) => (
              <div key={c.news_id} className="rounded border border-hairline/70 bg-subtle/50 p-2">
                <div className="flex items-center justify-between gap-1 text-[11px]">
                  <span className="rounded bg-optic/15 px-1 text-optic">{c.source}</span>
                  <span className="font-mono-num text-ink2">{c.pub_time}</span>
                </div>
                <div className="mt-1 font-semibold leading-snug text-ink1">{c.title}</div>
                {c.summary && c.summary !== c.title && (
                  <p className="mt-0.5 line-clamp-2 text-xs text-ink2">{c.summary}</p>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Card 5: Clipped Forum / Blogger Mentions */}
      {!hidden && dossier.related_clips.length > 0 && (
        <div className="px-4 py-3">
          <div className="flex items-center gap-1 font-semibold text-ink1">
            <AlertTriangle className="h-3.5 w-3.5 text-gold" />
            关联社区/大V 复盘观点
          </div>
          <div className="mt-1.5 space-y-1.5">
            {dossier.related_clips.map((rc) => (
              <div key={`${rc.clip_id}-${rc.trade_date}`} className="rounded bg-subtle/60 p-2 text-xs">
                <div className="flex items-center justify-between gap-1">
                  <span className="font-semibold text-ink1">
                    {rc.source_platform} · {rc.author_name}
                  </span>
                  <span
                    className={`rounded border px-1 py-0.5 text-[11px] font-bold ${crossGradeCls(rc.cross_grade)}`}
                  >
                    {rc.cross_grade}
                  </span>
                </div>
                <p className="mt-1 text-ink2">{rc.logic_note}</p>
                <p className="mt-0.5 text-[11px] text-gold">{rc.cross_reason}</p>
              </div>
            ))}
          </div>
        </div>
      )}

      {dossier.price !== null && dossier.pct_chg !== null && (
        <div className="font-mono-num px-4 py-3 text-center text-[11px] text-ink2">
          {dossier.quote_day ?? ""} 收盘 {dossier.price.toFixed(2)}（{fmtPct(dossier.pct_chg)}）
          {dossier.popularity.trade_date && " · 人气榜 " + dossier.popularity.trade_date}
        </div>
      )}
    </div>
  );
}
