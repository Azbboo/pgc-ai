"use client";

import { useMemo, useState } from "react";
import {
  AlertTriangle,
  Building2,
  ChevronDown,
  ChevronUp,
  Flame,
  Plus,
  ShieldAlert,
  ShieldCheck,
  Users,
} from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import { useTerminalStore } from "@/stores/useTerminalStore";
import type { DragonTigerSeatRow, DragonTigerSection, SeatAuthGrade } from "@/types/terminal";

type LhbFilter = "all" | "hotmoney" | "inst" | "suspect" | "lasa";

function fmtWan(wan: number): string {
  const abs = Math.abs(wan);
  const sign = wan >= 0 ? "+" : "-";
  if (abs >= 10000) return `${sign}${(abs / 10000).toFixed(2)}亿`;
  return `${sign}${abs.toFixed(0)}万`;
}

function structureToneClass(tone: string): string {
  if (tone === "up") return "border-up/50 bg-up/15 text-up";
  if (tone === "gold") return "border-gold/50 bg-gold/15 text-gold";
  if (tone === "optic") return "border-optic/50 bg-optic/15 text-optic";
  if (tone === "purple") return "border-purpleWarn/50 bg-purpleWarn/15 text-purpleWarn";
  return "border-down/50 bg-down/15 text-down";
}

function authBadgeClass(grade: SeatAuthGrade): string {
  if (grade === "HIGH") return "border-up/50 bg-up/15 text-up";
  if (grade === "SPOOF_RISK") return "border-down/60 bg-down/20 text-down";
  if (grade === "SUSPECT") return "border-gold/55 bg-gold/15 text-gold";
  if (grade === "MIXED_QUANT") return "border-purpleWarn/55 bg-purpleWarn/15 text-purpleWarn";
  if (grade === "LASA") return "border-down/50 bg-down/15 text-down";
  return "border-hairline bg-subtle text-ink2";
}

function seatRolePill(role: DragonTigerSeatRow["role_type"], traderName: string) {
  if (role === "HOT") {
    return (
      <span className="shrink-0 rounded bg-up/20 px-1 py-0.5 text-[9.5px] font-bold text-up">
        {traderName || "游资"}
      </span>
    );
  }
  if (role === "INST") {
    return (
      <span className="shrink-0 rounded bg-optic/20 px-1 py-0.5 text-[9.5px] font-bold text-optic">
        机构
      </span>
    );
  }
  if (role === "QUANT") {
    return (
      <span className="shrink-0 rounded bg-purpleWarn/20 px-1 py-0.5 text-[9.5px] font-bold text-purpleWarn">
        {traderName || "量化"}
      </span>
    );
  }
  if (role === "LASA") {
    return (
      <span className="shrink-0 rounded bg-down/20 px-1 py-0.5 text-[9.5px] font-bold text-down">
        拉萨天团
      </span>
    );
  }
  if (role === "NORTH") {
    return (
      <span className="shrink-0 rounded bg-optic/15 px-1 py-0.5 text-[9.5px] font-bold text-optic">
        北向
      </span>
    );
  }
  return (
    <span className="shrink-0 rounded bg-subtle px-1 py-0.5 text-[9.5px] text-ink2">席位</span>
  );
}

interface DragonTigerPanelProps {
  data: DragonTigerSection;
  sopPicks: string[];
  onSelectStock: (symbol: string) => void;
  onAddToPlan: (symbol: string, name: string) => void;
}

/**
 * Left Sub-Tab: Dragon-Tiger List with 4-Dimension Seat Authenticity Verification.
 * Explicitly separates 高可信真席 vs 疑似蹭席 vs 混居量化 vs 警惕套壳 vs 拉萨天团.
 */
export function DragonTigerPanel({
  data,
  sopPicks,
  onSelectStock,
  onAddToPlan,
}: DragonTigerPanelProps) {
  const openStockContextMenu = useTerminalStore((s) => s.openStockContextMenu);
  const openSeatDossier = useTerminalStore((s) => s.openSeatDossier);
  const [filter, setFilter] = useState<LhbFilter>("all");
  const [expanded, setExpanded] = useState<Record<string, boolean>>({});

  const filteredStocks = useMemo(() => {
    if (filter === "all") return data.listed_stocks;
    return data.listed_stocks.filter((s) => s.category === filter);
  }, [data.listed_stocks, filter]);

  const toggleExpand = (sym: string) => {
    setExpanded((prev) => ({ ...prev, [sym]: !prev[sym] }));
  };

  const stats = data.summary_stats;

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-app text-xs">
      {/* Filter Bar + Authenticity Stats */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline bg-rail px-3.5 py-2">
        <div className="flex flex-wrap items-center gap-1">
          {[
            { id: "all" as const, label: `全部 (${data.listed_stocks.length})`, icon: Flame },
            { id: "hotmoney" as const, label: `高可信游资 (${stats.hotmoney_buy_stocks})`, icon: ShieldCheck },
            { id: "inst" as const, label: `机构合力 (${stats.inst_buy_stocks})`, icon: Building2 },
            { id: "suspect" as const, label: `疑似假席位预警 (${stats.suspect_warn_stocks})`, icon: AlertTriangle },
            { id: "lasa" as const, label: `散户扎堆席位 (${stats.lasa_warn_stocks})`, icon: ShieldAlert },
          ].map((item) => {
            const Icon = item.icon;
            const active = filter === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setFilter(item.id)}
                className={`flex items-center gap-1 rounded-[5px] border px-2 py-1 text-[10.5px] font-semibold transition-colors ${
                  active
                    ? item.id === "lasa"
                      ? "border-down/60 bg-down/15 text-down"
                      : item.id === "suspect"
                      ? "border-gold/60 bg-gold/15 text-gold"
                      : "border-optic/60 bg-optic/15 text-optic"
                    : "border-hairline bg-panel text-ink2 hover:text-ink1"
                }`}
              >
                <Icon className="h-3 w-3" />
                {item.label}
              </button>
            );
          })}
        </div>
        <span className="font-mono-num text-[10px] text-ink2">
          高可信席位 {stats.high_conf_traders_count}/{stats.active_traders_count} 路 · 已自动排查疑似假席与对倒
        </span>
      </div>

      {/* Main Scrollable Content */}
      <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-3.5">
        {/* Upper Strip: Active Named Hot-Money Traders with Authenticity Labels */}
        {data.active_traders.length > 0 && (
          <div>
            <div className="mb-1.5 flex items-center justify-between text-[11px]">
              <span className="flex items-center gap-1.5 font-bold text-ink1">
                <Users className="h-3.5 w-3.5 text-optic" />
                今日活跃知名席位动向（已做真实性核验）
              </span>
              <span className="text-[10px] text-ink2">标「疑似假席/量化混用」需谨慎参考</span>
            </div>
            <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 xl:grid-cols-4">
              {data.active_traders.slice(0, 8).map((tr) => (
                <div
                  key={tr.name}
                  className={`rounded-[var(--desk-round)] border bg-panel p-2.5 transition-colors hover:border-optic/40 ${
                    tr.auth_grade === "SPOOF_RISK"
                      ? "border-down/45"
                      : tr.auth_grade === "SUSPECT" || tr.auth_grade === "MIXED_QUANT"
                      ? "border-gold/40 border-dashed"
                      : "border-hairline"
                  }`}
                >
                  <div className="flex items-center justify-between gap-1">
                    <button
                      type="button"
                      onClick={() => openSeatDossier(tr.name)}
                      title={`点击查看「${tr.name}」近12日真席命中率与次日溢价战绩档案`}
                      className="truncate text-left font-bold text-ink1 transition-colors hover:text-optic hover:underline"
                    >
                      {tr.name}
                    </button>
                    <span
                      className={`shrink-0 rounded border px-1 py-0.5 text-[9px] font-bold ${authBadgeClass(
                        tr.auth_grade
                      )}`}
                    >
                      {tr.auth_label}
                    </span>
                  </div>
                  <div className="font-mono-num mt-1 flex items-center justify-between text-[10.5px]">
                    <span
                      className={`rounded px-1 py-0.5 font-sans text-[9.5px] font-semibold ${
                        tr.action_tag === "主买进攻"
                          ? "bg-up/15 text-up"
                          : tr.action_tag === "兑现砸盘"
                          ? "bg-down/15 text-down"
                          : "bg-gold/15 text-gold"
                      }`}
                    >
                      {tr.action_tag}
                    </span>
                    <span className={`font-bold ${tr.net_buy_wan >= 0 ? "text-up" : "text-down"}`}>
                      {fmtWan(tr.net_buy_wan)}
                    </span>
                  </div>
                  <div className="mt-1.5 flex flex-wrap gap-1">
                    {tr.stocks.slice(0, 3).map((st) => (
                      <button
                        key={`${tr.name}-${st.symbol}`}
                        type="button"
                        title={st.auth_reason}
                        data-preview-symbol={st.symbol} data-stock-name={st.name}
                        onClick={() => onSelectStock(st.symbol)}
                        onContextMenu={(e) => {
                          e.preventDefault();
                          openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: st.symbol, name: st.name });
                        }}
                        className="inline-flex items-center gap-1 rounded border border-hairline bg-subtle px-1.5 py-0.5 text-[10px] hover:border-optic/60"
                      >
                        <span className="font-medium text-ink1">{st.name}</span>
                        <span className={`font-mono-num font-semibold ${st.net_wan >= 0 ? "text-up" : "text-down"}`}>
                          {fmtWan(st.net_wan)}
                        </span>
                        {st.auth_grade !== "HIGH" && (
                          <span className="text-[9px] text-gold">
                            {st.auth_grade === "SPOOF_RISK" ? "套" : st.auth_grade === "MIXED_QUANT" ? "T" : "疑"}
                          </span>
                        )}
                      </button>
                    ))}
                  </div>
                </div>
              ))}
            </div>
          </div>
        )}

        {/* Lower List: Individual Stock Seat-Structure Verdicts */}
        <div className="space-y-2">
          <div className="flex items-center justify-between text-[11px]">
            <span className="font-bold text-ink1">个股榜面结构定性与席位真伪明细</span>
            <span className="text-[10px] text-ink2">共展示 {filteredStocks.length} 只上榜标的</span>
          </div>

          {filteredStocks.length === 0 ? (
            <div className="rounded-[var(--desk-round)] border border-dashed border-hairline py-10 text-center text-xs text-ink2">
              当前筛选条件下暂无上榜标的（可切换「全部」或换一个历史交易日查看）
            </div>
          ) : (
            filteredStocks.map((st) => {
              const isOpen = Boolean(expanded[st.symbol]);
              const inPlan = sopPicks.includes(st.symbol);
              return (
                <div
                  key={st.symbol}
                  onContextMenu={(e) => {
                    e.preventDefault();
                    openStockContextMenu({ x: e.clientX, y: e.clientY, symbol: st.symbol, name: st.name });
                  }}
                  className="panel-card rounded-[var(--desk-round)]"
                >
                  <div className="p-2.5">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex min-w-0 flex-wrap items-center gap-1.5">
                        <button
                          type="button"
                          data-preview-symbol={st.symbol} data-stock-name={st.name}
                          onClick={() => onSelectStock(st.symbol)}
                          className="text-xs font-bold text-ink1 hover:text-optic"
                        >
                          {st.name}
                        </button>
                        <span className="font-mono-num text-[10px] text-ink2">{st.code}</span>
                        <span
                          className={`rounded border px-1.5 py-0.5 text-[10px] font-bold ${structureToneClass(
                            st.structure_tone
                          )}`}
                        >
                          {st.structure_tag}
                        </span>
                        <span className="rounded bg-subtle px-1.5 py-0.5 text-[9.5px] text-ink2">
                          {st.industry}
                        </span>
                      </div>

                      <div className="flex shrink-0 items-center gap-2">
                        <span
                          className={`font-mono-num text-xs font-bold ${
                            st.pct_chg >= 0 ? "text-up" : "text-down"
                          }`}
                        >
                          {fmtPct(st.pct_chg)}
                        </span>
                        <span className="font-mono-num text-[10.5px] text-ink2">
                          榜净{" "}
                          <b className={st.lhb_net_yi >= 0 ? "text-up" : "text-down"}>
                            {st.lhb_net_yi >= 0 ? "+" : ""}
                            {st.lhb_net_yi.toFixed(2)}亿
                          </b>
                        </span>
                        <span className="font-mono-num hidden text-[10px] text-ink2 sm:inline">
                          换手 {st.turnover_rate.toFixed(1)}%
                        </span>
                        <button
                          type="button"
                          onClick={() => onAddToPlan(st.symbol, st.name)}
                          className={`flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                            inPlan
                              ? "bg-gold/15 text-gold"
                              : "bg-optic/15 text-optic hover:bg-optic hover:text-[var(--control-ink)]"
                          }`}
                        >
                          <Plus className="h-2.5 w-2.5" />
                          {inPlan ? "已加" : "计划"}
                        </button>
                        {st.has_seats && (
                          <button
                            type="button"
                            onClick={() => toggleExpand(st.symbol)}
                            className="flex items-center gap-0.5 rounded border border-hairline bg-subtle px-1.5 py-0.5 text-[10px] text-ink1 hover:border-optic/60"
                          >
                            席位验真
                            {isOpen ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
                          </button>
                        )}
                      </div>
                    </div>

                    {/* Verified Hot-Money / Suspect / Quant / Inst / Lasa Tags */}
                    {(st.hot_money_tags.length > 0 || Math.abs(st.inst_net_wan) >= 1500 || st.lasa_seat_count > 0) && (
                      <div className="mt-1.5 flex flex-wrap items-center gap-1">
                        {st.hot_money_tags.map((tag, i) => (
                          <span
                            key={i}
                            className={`font-mono-num rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                              tag.startsWith("套壳")
                                ? "bg-down/20 text-down"
                                : tag.startsWith("蹭席") || tag.startsWith("混居")
                                ? "bg-gold/15 text-gold"
                                : tag.includes("-")
                                ? "bg-down/15 text-down"
                                : "bg-up/15 text-up"
                            }`}
                          >
                            {tag}
                          </span>
                        ))}
                        {Math.abs(st.inst_net_wan) >= 1500 && (
                          <span className="font-mono-num rounded bg-optic/15 px-1.5 py-0.5 text-[10px] font-semibold text-optic">
                            机构净额 {fmtWan(st.inst_net_wan)}
                          </span>
                        )}
                        {st.lasa_seat_count > 0 && (
                          <span className="font-mono-num rounded bg-down/15 px-1.5 py-0.5 text-[10px] font-semibold text-down">
                            拉萨席位 ×{st.lasa_seat_count}（买 {st.lasa_buy_wan.toFixed(0)}万）
                          </span>
                        )}
                      </div>
                    )}

                    {/* Spoof / Copycat Seat Explicit Alert */}
                    {st.spoof_warning && (
                      <div className="mt-1.5 flex items-start gap-1.5 rounded border border-gold/45 bg-gold/10 px-2 py-1 text-[10.5px] text-gold">
                        <AlertTriangle className="mt-0.5 h-3 w-3 shrink-0" />
                        <span>{st.spoof_warning}</span>
                      </div>
                    )}

                    {/* Veteran Seat-Reading Verdict */}
                    <p className="mt-1.5 text-[11px] leading-snug text-ink2">{st.verdict}</p>
                  </div>

                  {/* Expandable Top-5 Buy & Sell Seats with 4-Dimension Authenticity Audit */}
                  {isOpen && st.has_seats && (
                    <div className="grid grid-cols-1 gap-2 border-t border-hairline bg-subtle/40 p-2.5 md:grid-cols-2">
                      <div>
                        <div className="mb-1 text-[10.5px] font-bold text-up">买入前五席位（含真伪验真）</div>
                        <div className="space-y-1.5">
                          {st.buy_seats.map((s, idx) => (
                            <div key={idx} className="rounded bg-panel px-2 py-1.5 text-[10.5px]">
                              <div className="flex items-center justify-between gap-1.5">
                                <div className="flex min-w-0 items-center gap-1">
                                  <button
                                    type="button"
                                    onClick={() => openSeatDossier(s.trader_name || s.seat_name)}
                                    title="查看该席位历史战绩与次日溢价档案"
                                    className="shrink-0 hover:opacity-85"
                                  >
                                    {seatRolePill(s.role_type, s.trader_name)}
                                  </button>
                                  <span
                                    className={`shrink-0 rounded border px-1 py-0.5 text-[9px] font-bold ${authBadgeClass(
                                      s.auth_grade
                                    )}`}
                                  >
                                    {s.auth_label}
                                  </span>
                                  <span className="truncate text-ink1" title={s.seat_name}>
                                    {s.seat_name}
                                  </span>
                                </div>
                                <span className="font-mono-num shrink-0 font-semibold text-up">
                                  +{s.buy_wan.toFixed(0)}万
                                </span>
                              </div>
                              {s.auth_grade !== "NORMAL" && (
                                <div className="mt-0.5 text-[9.5px] leading-snug text-ink2">{s.auth_reason}</div>
                              )}
                            </div>
                          ))}
                        </div>
                      </div>

                      <div>
                        <div className="mb-1 text-[10.5px] font-bold text-down">卖出前五席位（含真伪验真）</div>
                        <div className="space-y-1.5">
                          {st.sell_seats.map((s, idx) => (
                            <div key={idx} className="rounded bg-panel px-2 py-1.5 text-[10.5px]">
                              <div className="flex items-center justify-between gap-1.5">
                                <div className="flex min-w-0 items-center gap-1">
                                  <button
                                    type="button"
                                    onClick={() => openSeatDossier(s.trader_name || s.seat_name)}
                                    title="查看该席位历史战绩与次日溢价档案"
                                    className="shrink-0 hover:opacity-85"
                                  >
                                    {seatRolePill(s.role_type, s.trader_name)}
                                  </button>
                                  <span
                                    className={`shrink-0 rounded border px-1 py-0.5 text-[9px] font-bold ${authBadgeClass(
                                      s.auth_grade
                                    )}`}
                                  >
                                    {s.auth_label}
                                  </span>
                                  <span className="truncate text-ink1" title={s.seat_name}>
                                    {s.seat_name}
                                  </span>
                                </div>
                                <span className="font-mono-num shrink-0 font-semibold text-down">
                                  -{s.sell_wan.toFixed(0)}万
                                </span>
                              </div>
                              {s.auth_grade !== "NORMAL" && (
                                <div className="mt-0.5 text-[9.5px] leading-snug text-ink2">{s.auth_reason}</div>
                              )}
                            </div>
                          ))}
                        </div>
                      </div>
                    </div>
                  )}
                </div>
              );
            })
          )}
        </div>
      </div>
    </div>
  );
}
