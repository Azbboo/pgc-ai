"use client";

import { useCallback, useEffect, useState } from "react";
import {
  AlertTriangle,
  Flame,
  Newspaper,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  Users,
} from "lucide-react";
import Link from "next/link";
import { api } from "@/lib/api";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { reviewApi } from "@/lib/reviewApi";
import { tradingAgentApi } from "@/lib/tradingAgentApi";
import { StockKolReviewsCard } from "@/components/workstation/StockKolReviewsCard";
import { useTerminalStore, useAuthStore } from "@/stores/useTerminalStore";
import type {
  IntelLhbSeat,
  IntelStockDossier,
  SingleStockHoldingsPayload,
  StockAgentVerdictPayload,
} from "@/types/terminal";

function crowdingBadgeCls(tone: string) {
  if (tone === "up") return "border-up/50 bg-up/15 text-up";
  if (tone === "warn") return "border-purpleWarn/60 bg-purpleWarn/15 text-purpleWarn";
  if (tone === "gold") return "border-gold/50 bg-gold/15 text-gold";
  return "border-hairline bg-subtle text-ink2";
}

function seatTagCls(cat: IntelLhbSeat["seat_category"]) {
  if (cat === "HOT_MONEY") return "bg-up/15 text-up border-up/40";
  if (cat === "INSTITUTION") return "bg-gold/15 text-gold border-gold/40";
  if (cat === "NORTHBOUND") return "bg-optic/15 text-optic border-optic/40";
  if (cat === "RETAIL_QUANT") return "bg-purpleWarn/15 text-purpleWarn border-purpleWarn/40";
  return "bg-subtle text-ink2 border-hairline";
}

function anomalyRiskStyle(level: string) {
  if (level === "DANGER") return { label: "红线预警", cls: "bg-purpleWarn/15 text-purpleWarn border-purpleWarn/50", bar: "bg-purpleWarn" };
  if (level === "WATCH") return { label: "重点观察", cls: "bg-gold/15 text-gold border-gold/50", bar: "bg-gold" };
  return { label: "空间充裕", cls: "bg-down/15 text-down border-down/40", bar: "bg-down" };
}

function crossGradeCls(grade: string) {
  if (grade === "共振关注") return "bg-up/15 text-up border-up/40";
  if (grade === "一致防坑" || grade === "高位回避") return "bg-purpleWarn/15 text-purpleWarn border-purpleWarn/50";
  if (grade === "谨慎回避") return "bg-down/15 text-down border-down/40";
  return "bg-gold/15 text-gold border-gold/40";
}

export function StockIntelTab({
  onAskIntelDiagnose,
}: {
  onAskIntelDiagnose: (question: string) => void;
}) {
  const activeSymbol = useTerminalStore((s) => s.activeSymbol);
  const accessToken = useAuthStore((s) => s.accessToken);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const setEchelonMode = useTerminalStore((s) => s.setEchelonMode);
  const setSafetySpaceFocusSymbol = useTerminalStore((s) => s.setSafetySpaceFocusSymbol);
  const closeQuickView = useTerminalStore((s) => s.closeQuickView);
  const openSeatDossier = useTerminalStore((s) => s.openSeatDossier);

  const [dossier, setDossier] = useState<IntelStockDossier | null>(null);
  const [agentVerdict, setAgentVerdict] = useState<StockAgentVerdictPayload | null>(null);
  const [stockHoldings, setStockHoldings] = useState<SingleStockHoldingsPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [refreshing, setRefreshing] = useState(false);

  const loadDossier = useCallback(() => {
    if (!activeSymbol) return;
    setLoading(true);
    api
      .intelStockDossier(activeSymbol, accessToken)
      .then(setDossier)
      .catch(() => {})
      .finally(() => setLoading(false));
    tradingAgentApi
      .getStockVerdict(activeSymbol, accessToken)
      .then(setAgentVerdict)
      .catch(() => setAgentVerdict(null));
    reviewApi
      .singleStockHoldings(activeSymbol, 20, "all_active", "calibrated")
      .then(setStockHoldings)
      .catch(() => setStockHoldings(null));
  }, [activeSymbol, accessToken]);

  useEffect(() => {
    loadDossier();
  }, [loadDossier]);

  const handleRefresh = async () => {
    if (refreshing) return;
    setRefreshing(true);
    try {
      await api.intelRefresh("all", accessToken);
      loadDossier();
      pushToast({ title: "龙虎榜与人气情报已刷新", tone: "success" });
    } catch {
      pushToast({ title: "刷新失败，当前展示本地缓存", tone: "warn" });
    } finally {
      setRefreshing(false);
    }
  };

  if (loading && !dossier) {
    return (
      <div className="flex flex-1 items-center justify-center p-6 text-xs text-ink2">
        正在汇总 {activeSymbol} 游资龙虎榜与舆情情报...
      </div>
    );
  }

  if (!dossier) {
    return (
      <div className="flex flex-1 items-center justify-center p-6 text-xs text-ink2">
        暂无该股情报记录，点击上方刷新或切换标的查看
      </div>
    );
  }

  const crowd = dossier.crowding;
  const anom = dossier.anomaly;
  const anomMeta = anomalyRiskStyle(anom?.risk_level || "SAFE");
  const lhbLatest = dossier.lhb.latest;

  return (
    <div className="min-h-0 flex-1 space-y-2.5 overflow-y-auto p-2.5 text-xs">
      {/* Header Bar */}
      <div className="flex items-center justify-between gap-2 panel-card px-2.5 py-2">
        <div className="min-w-0">
          <div className="flex items-center gap-1.5">
            <span className="truncate font-bold text-ink1">{dossier.name}</span>
            <span className="font-mono-num text-[10px] text-ink2">{dossier.code}</span>
            {dossier.boards > 0 && (
              <span className="font-mono-num rounded bg-up/15 px-1 text-[9.5px] font-bold text-up">
                {dossier.boards}板
              </span>
            )}
          </div>
          {dossier.popularity.entries.length > 0 ? (
            <div className="mt-1 flex flex-wrap gap-1">
              {dossier.popularity.entries.slice(0, 3).map((e) => (
                <span
                  key={`${e.source}-${e.rank_num}`}
                  className="font-mono-num rounded bg-subtle px-1.5 py-0.5 text-[9.5px] text-ink1"
                >
                  {e.source_label} #{e.rank_num}
                  {e.rank_change > 0 && <b className="ml-0.5 text-up">↑{e.rank_change}</b>}
                  {e.rank_change < 0 && <b className="ml-0.5 text-down">↓{Math.abs(e.rank_change)}</b>}
                </span>
              ))}
            </div>
          ) : (
            <div className="mt-0.5 text-[10px] text-ink2">暂未进全网人气前50</div>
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
            className="flex items-center gap-1 rounded bg-optic/15 px-2 py-1 text-[10.5px] font-semibold text-optic hover:bg-optic hover:text-slate-950"
          >
            <Sparkles className="h-3 w-3" />
            AI解读
          </button>
        </div>
      </div>

      {/* Latest Intelligence Agent Verdict & Evidence Card */}
      {agentVerdict?.has_verdict && agentVerdict.pick && (
        <div className="panel-card space-y-1.5 border border-optic/35 bg-optic/5 p-2.5">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-1.5">
              <span className="rounded bg-optic/20 px-1.5 py-0.5 text-[10px] font-bold text-optic">
                情报研判 · {agentVerdict.pick.grade}级
              </span>
              <span className="font-mono-num text-[10px] text-ink2">
                低吸 {fmtPrice(agentVerdict.pick.strike_low)}~{fmtPrice(agentVerdict.pick.strike_high)} · 止损{" "}
                {fmtPrice(agentVerdict.pick.stop_price)}
              </span>
            </div>
            <Link
              href={`/agent?mode=advisor&symbol=${encodeURIComponent(activeSymbol)}`}
              className="text-[10px] font-semibold text-optic hover:underline"
            >
              去作战室 ➔
            </Link>
          </div>
          <p className="text-[11px] leading-relaxed text-ink1">{agentVerdict.pick.conviction_summary}</p>
          {agentVerdict.evidence_items.length > 0 && (
            <div className="space-y-0.5 border-t border-hairline/70 pt-1 text-[10px] text-ink2">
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
      <StockKolReviewsCard symbol={activeSymbol} stockName={dossier.name} />

      {/* Card 1: Popularity Crowding & Cross-Check Verdict */}
      <div className="panel-card p-2.5">
        <div className="flex items-center justify-between gap-2">
          <span className="flex items-center gap-1 font-semibold text-ink1">
            <Flame className="h-3.5 w-3.5 text-up" />
            盘面 × 舆情交叉定性
          </span>
          <span className={`rounded border px-1.5 py-0.5 text-[10px] font-bold ${crowdingBadgeCls(crowd.tone)}`}>
            {crowd.signal_label}
          </span>
        </div>
        <div className="mt-2 flex items-center gap-2">
          <span className="text-[10px] text-ink2">拥挤度</span>
          <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-subtle">
            <div
              className={`h-full rounded-full ${
                crowd.crowd_score >= 75 ? "bg-purpleWarn" : crowd.crowd_score >= 50 ? "bg-gold" : "bg-optic"
              }`}
              style={{ width: `${Math.min(100, Math.max(4, crowd.crowd_score))}%` }}
            />
          </div>
          <span className="font-mono-num text-[10.5px] font-bold text-ink1">{crowd.crowd_score}分</span>
        </div>
        <p className="mt-1.5 text-[11px] leading-relaxed text-ink2">{crowd.verdict_text}</p>
      </div>

      {/* Card 2: Regulatory Anomaly Redline Gauge */}
      {anom && (
        <div className="panel-card p-2.5">
          <div className="flex items-center justify-between gap-2">
            <span className="flex items-center gap-1 font-semibold text-ink1">
              <ShieldAlert className="h-3.5 w-3.5 text-purpleWarn" />
              监管异动红线余量
            </span>
            <span className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${anomMeta.cls}`}>
              {anomMeta.label} · 余 {anom.room_to_trigger_pct.toFixed(1)}%
            </span>
          </div>
          <div className="font-mono-num mt-1.5 grid grid-cols-2 gap-1.5 text-[10.5px]">
            <div className="rounded bg-subtle px-2 py-1 text-ink2">
              10日偏离 <b className="text-ink1">{anom.dev_10d_pct.toFixed(1)}%</b> / 100%
            </div>
            <div className="rounded bg-subtle px-2 py-1 text-ink2">
              30日偏离 <b className="text-ink1">{anom.dev_30d_pct.toFixed(1)}%</b> / 200%
            </div>
          </div>
          {(anom.t1_safe_cap_price || 0) > 0 && (
            <div className="font-mono-num mt-1.5 flex flex-wrap items-center justify-between gap-1 rounded bg-subtle/80 px-2 py-1 text-[10px] text-ink2">
              <span>
                明日安全上限 <b className="text-gold">¥{anom.t1_safe_cap_price!.toFixed(2)}</b>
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
                  className={`font-mono-num rounded border px-1 py-1 text-center text-[9.5px] ${
                    md.status === "LIMIT_UP"
                      ? "border-amber-500/80 bg-amber-400/85 font-bold text-amber-950"
                      : md.status === "PARTIAL"
                      ? "border-gold/35 bg-gold/15 text-ink1"
                      : "border-optic/20 bg-optic/10 text-ink2"
                  }`}
                >
                  <div className="text-[8.5px] opacity-80">{md.label}</div>
                  <div>
                    {md.pct_chg >= 0 ? "+" : ""}
                    {md.pct_chg.toFixed(1)}%
                  </div>
                </div>
              ))}
            </div>
          )}
          <div className="mt-1.5 flex items-center justify-between gap-2">
            <p className="text-[10.5px] leading-relaxed text-ink2">{anom.forecast_note}</p>
            <Link
              href="/echelon?tab=safety"
              onClick={() => {
                setEchelonMode("SAFETY");
                setSafetySpaceFocusSymbol(dossier.symbol);
                closeQuickView();
              }}
              className="shrink-0 rounded border border-gold/40 bg-gold/10 px-2 py-0.5 text-[10px] font-semibold text-gold hover:bg-gold/20"
            >
              十日推演 →
            </Link>
          </div>
        </div>
      )}

      {/* Card 2.5: Estimated Active Hot-Money Holdings */}
      {stockHoldings && stockHoldings.positions.length > 0 && (
        <div className="panel-card space-y-1.5 p-2.5">
          <div className="flex items-center justify-between gap-2">
            <span className="flex items-center gap-1 font-semibold text-ink1">
              <Users className="h-3.5 w-3.5 text-up" />
              近20日在场席位推算持仓
            </span>
            <span className="font-mono-num text-[10.5px] font-bold text-up">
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
                className="flex items-center justify-between gap-2 rounded bg-subtle/75 px-2 py-1 text-[10.5px]"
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
                    className={`shrink-0 rounded px-1 py-0.5 text-[9px] font-semibold ${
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

      {/* Card 3: Hot-Money LHB Seats */}
      <div className="panel-card p-2.5">
        <div className="flex items-center justify-between gap-2">
          <span className="flex items-center gap-1 font-semibold text-ink1">
            <Users className="h-3.5 w-3.5 text-gold" />
            游资龙虎榜透视
          </span>
          {lhbLatest && (
            <span
              className={`rounded border px-1.5 py-0.5 text-[10px] font-bold ${
                lhbLatest.seat_profile.includes("拉萨") || lhbLatest.seat_profile.includes("兑现")
                  ? "border-purpleWarn/50 bg-purpleWarn/15 text-purpleWarn"
                  : lhbLatest.net_yi >= 0
                  ? "border-up/40 bg-up/15 text-up"
                  : "border-down/40 bg-down/15 text-down"
              }`}
            >
              {lhbLatest.seat_profile}
            </span>
          )}
        </div>

        {!lhbLatest ? (
          <div className="py-3 text-center text-[11px] text-ink2">近 5 个交易日暂无龙虎榜上榜记录</div>
        ) : (
          <div className="mt-1.5 space-y-2">
            <div className="font-mono-num flex flex-wrap items-center justify-between gap-1 rounded bg-subtle px-2 py-1 text-[10.5px]">
              <span className="text-ink2">{lhbLatest.trade_date}</span>
              <span>
                买 <b className="text-up">{lhbLatest.buy_yi.toFixed(2)}亿</b> / 卖{" "}
                <b className="text-down">{lhbLatest.sell_yi.toFixed(2)}亿</b>
              </span>
              <span className={`font-bold ${lhbLatest.net_yi >= 0 ? "text-up" : "text-down"}`}>
                净 {lhbLatest.net_yi >= 0 ? "+" : ""}
                {lhbLatest.net_yi.toFixed(2)}亿
              </span>
            </div>
            <p className="text-[10.5px] leading-relaxed text-ink2">{lhbLatest.profile_note}</p>

            {dossier.lhb.buy_seats.length > 0 && (
              <div className="space-y-1">
                <div className="text-[10px] font-semibold text-up">买入前五席位</div>
                {dossier.lhb.buy_seats.map((s) => (
                  <button
                    key={`b-${s.seat_idx}`}
                    type="button"
                    onClick={() => openSeatDossier(s.hot_money_tag || s.seat_name)}
                    title={`点击查看「${s.hot_money_tag || s.seat_name}」近60日胜率与历史交易`}
                    className="flex w-full items-center justify-between gap-1.5 rounded bg-subtle/60 px-2 py-1 text-left text-[10.5px] transition-colors hover:bg-subtle hover:ring-1 hover:ring-optic/40"
                  >
                    <div className="flex min-w-0 items-center gap-1">
                      {s.hot_money_tag && (
                        <span className={`shrink-0 rounded border px-1 text-[9.5px] font-semibold ${seatTagCls(s.seat_category)}`}>
                          {s.hot_money_tag}
                        </span>
                      )}
                      <span className="truncate text-ink1 hover:text-optic" title={s.seat_name}>
                        {s.seat_name.replace("证券股份有限公司", "").replace("有限责任公司", "")}
                      </span>
                    </div>
                    <span className="font-mono-num shrink-0 font-semibold text-up">
                      +{s.buy_yi.toFixed(2)}亿
                    </span>
                  </button>
                ))}
              </div>
            )}

            {dossier.lhb.sell_seats.length > 0 && (
              <div className="space-y-1">
                <div className="text-[10px] font-semibold text-down">卖出前五席位</div>
                {dossier.lhb.sell_seats.map((s) => (
                  <button
                    key={`s-${s.seat_idx}`}
                    type="button"
                    onClick={() => openSeatDossier(s.hot_money_tag || s.seat_name)}
                    title={`点击查看「${s.hot_money_tag || s.seat_name}」近60日胜率与历史交易`}
                    className="flex w-full items-center justify-between gap-1.5 rounded bg-subtle/60 px-2 py-1 text-left text-[10.5px] transition-colors hover:bg-subtle hover:ring-1 hover:ring-optic/40"
                  >
                    <div className="flex min-w-0 items-center gap-1">
                      {s.hot_money_tag && (
                        <span className={`shrink-0 rounded border px-1 text-[9.5px] font-semibold ${seatTagCls(s.seat_category)}`}>
                          {s.hot_money_tag}
                        </span>
                      )}
                      <span className="truncate text-ink1 hover:text-optic" title={s.seat_name}>
                        {s.seat_name.replace("证券股份有限公司", "").replace("有限责任公司", "")}
                      </span>
                    </div>
                    <span className="font-mono-num shrink-0 font-semibold text-down">
                      -{s.sell_yi.toFixed(2)}亿
                    </span>
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Card 4: Catalysts & Limit-Up Reasons */}
      <div className="panel-card p-2.5">
        <div className="flex items-center justify-between">
          <span className="flex items-center gap-1 font-semibold text-ink1">
            <Newspaper className="h-3.5 w-3.5 text-optic" />
            涨停逻辑与催化快讯
          </span>
          <span className="font-mono-num text-[10px] text-ink2">{dossier.catalysts.length}条</span>
        </div>
        {dossier.catalysts.length === 0 ? (
          <div className="py-2.5 text-center text-[11px] text-ink2">暂无直接关联催化快讯</div>
        ) : (
          <div className="mt-1.5 space-y-1.5">
            {dossier.catalysts.slice(0, 4).map((c) => (
              <div key={c.news_id} className="rounded border border-hairline/70 bg-subtle/50 p-2">
                <div className="flex items-center justify-between gap-1 text-[10px]">
                  <span className="rounded bg-optic/15 px-1 text-optic">{c.source}</span>
                  <span className="font-mono-num text-ink2">{c.pub_time}</span>
                </div>
                <div className="mt-1 font-semibold leading-snug text-ink1">{c.title}</div>
                {c.summary && c.summary !== c.title && (
                  <p className="mt-0.5 line-clamp-2 text-[10.5px] text-ink2">{c.summary}</p>
                )}
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Card 5: Clipped Forum / Blogger Mentions */}
      {dossier.related_clips.length > 0 && (
        <div className="panel-card p-2.5">
          <div className="flex items-center gap-1 font-semibold text-ink1">
            <AlertTriangle className="h-3.5 w-3.5 text-gold" />
            关联社区/大V 复盘观点
          </div>
          <div className="mt-1.5 space-y-1.5">
            {dossier.related_clips.map((rc) => (
              <div key={`${rc.clip_id}-${rc.trade_date}`} className="rounded bg-subtle/60 p-2 text-[10.5px]">
                <div className="flex items-center justify-between gap-1">
                  <span className="font-semibold text-ink1">
                    {rc.source_platform} · {rc.author_name}
                  </span>
                  <span className={`rounded border px-1 py-0.5 text-[9.5px] font-bold ${crossGradeCls(rc.cross_grade)}`}>
                    {rc.cross_grade}
                  </span>
                </div>
                <p className="mt-1 text-ink2">{rc.logic_note}</p>
                <p className="mt-0.5 text-[10px] text-gold">{rc.cross_reason}</p>
              </div>
            ))}
          </div>
        </div>
      )}

      {dossier.price !== null && dossier.pct_chg !== null && (
        <div className="font-mono-num text-center text-[10px] text-ink2">
          基准收盘 {dossier.price.toFixed(2)}（{fmtPct(dossier.pct_chg)}）· 数据融合官方结构化接口与社区公开榜
        </div>
      )}
    </div>
  );
}
