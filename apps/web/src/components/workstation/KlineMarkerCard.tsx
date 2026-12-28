"use client";

import { useContext } from "react";
import Link from "next/link";
import { QueryClientContext } from "@tanstack/react-query";
import { Dna, ExternalLink, Pin, ShieldCheck, Users, X } from "lucide-react";
import { isReadOnlySession, memberUserId } from "@/lib/authSession";
import { isLocalDay } from "@/lib/decisionSource";
import { fmtPct } from "@/lib/formatters";
import { updateStockList } from "@/lib/stockLists";
import { normalizePinContextDay, pinBucketKey, useCopilotPinStore } from "@/stores/copilotPinStore";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { KlineMarkerItem, KlineMarkersPayload } from "@/types/terminal";

function fmtWan(wan: number): string {
  const abs = Math.abs(wan);
  const sign = wan > 0 ? "+" : wan < 0 ? "-" : "";
  if (abs >= 10000) return `${sign}${(abs / 10000).toFixed(2)}亿`;
  return `${sign}${Math.round(abs)}万`;
}

function markerChipTone(kind: KlineMarkerItem["kind"]): string {
  if (kind === "lhb_buy") return "border-gold/55 bg-gold/15 text-gold";
  if (kind === "lhb_sell") return "border-purpleWarn/55 bg-purpleWarn/15 text-purpleWarn";
  if (kind === "zb") return "border-down/50 bg-down/15 text-down";
  return "border-up/50 bg-up/15 text-up";
}

/**
 * Compact DNA Marker Strip + Clickable Dragon-Tiger Postcard on top of the K-Line chart:
 * - Zero visual clutter when idle: shows 1-line summary + recent DNA date pills
 * - Clicking any pill (or clicking a marked candle) pops the exact day's LHB seat breakdown
 * - Clicking any famous trader name inside the postcard opens their full Seat Dossier Drawer!
 */
export function KlineMarkerCard({
  inline = false,
  asOfDay,
  payload,
  selectedMarker,
  onSelectMarker,
}: {
  inline?: boolean;
  asOfDay?: string | null;
  payload: KlineMarkersPayload | null;
  selectedMarker: KlineMarkerItem | null;
  onSelectMarker: (m: KlineMarkerItem | null) => void;
}) {
  const queryClient = useContext(QueryClientContext);
  const openSeatDossier = useTerminalStore((s) => s.openSeatDossier);
  const sopPicks = useTerminalStore((s) => s.sopPicks);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const hiddenPlan = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const authUser = useAuthStore((s) => s.authUser);
  const accessToken = useAuthStore((s) => s.accessToken);
  const readOnly = isReadOnlySession(authUser, accessToken);
  const symKey = (payload?.symbol || "").trim().toUpperCase();
  const contextDay = normalizePinContextDay(asOfDay);
  const scopedDay = asOfDay?.trim() ? contextDay : null;
  const pinBucket = pinBucketKey(symKey, contextDay);
  const markerPinId = selectedMarker ? `lhb-${selectedMarker.date}-${selectedMarker.kind}` : "";
  const markerPinned = useCopilotPinStore((s) =>
    Boolean(pinBucket && markerPinId && s.byBucket[pinBucket]?.some((p) => p.kind === "lhb" && p.id === markerPinId))
  );

  if (!payload || payload.markers.length === 0) return null;

  const recent = payload.markers.slice(-6).reverse();
  const inPlan = sopPicks.includes(payload.symbol.toUpperCase());

  const handleAddPlan = () => {
    void updateStockList("plan", payload.symbol, payload.name, queryClient ?? undefined, false, "K线足迹");
  };

  const handleTogglePinMarker = () => {
    if (!selectedMarker || hiddenPlan) return;
    if (readOnly) {
      pushToast({ title: "登录个人账户后可钉选龙虎异动事实至参谋", tone: "info" });
      return;
    }
    const store = useCopilotPinStore.getState();
    if (markerPinned) {
      store.unpinItem(symKey, "lhb", markerPinId, scopedDay);
      return;
    }
    const pctText =
      selectedMarker.pct_chg != null && Number.isFinite(selectedMarker.pct_chg)
        ? fmtPct(selectedMarker.pct_chg)
        : "";
    const topSeats = selectedMarker.seats
      .slice(0, 2)
      .map((s) => `${s.trader_name}(${s.side === "BUY" ? "买" : "卖"}${fmtWan(s.net_wan)})`)
      .join("、");
    const factText = `${selectedMarker.date} ${selectedMarker.short_label}${pctText ? `(${pctText})` : ""} ${selectedMarker.title}${topSeats ? `；席位:${topSeats}` : ""}`;
    const res = store.pinItem(
      {
        id: markerPinId,
        symbol: symKey,
        kind: "lhb",
        asOfDay: scopedDay,
        label: `${selectedMarker.date.slice(5)} ${selectedMarker.short_label}`,
        factText,
      },
      { ownerKey: memberUserId(authUser, accessToken) || null }
    );
    if (!res.ok && res.reason === "limit") {
      pushToast({ title: "单个标的最多钉选 4 项事实，请先移除旧项", tone: "warn" });
    } else if (res.ok) {
      pushToast({ title: "已将该日龙虎异动钉选至 AI 参谋", tone: "success" });
    }
  };

  return (
    <>
      {/* Slim DNA Ribbon anchored cleanly at top-left of chart */}
      <div
        className={
          inline
            ? "flex h-9 shrink-0 items-center gap-2 overflow-x-auto whitespace-nowrap border-t border-hairline bg-panel px-3 text-[11px] [scrollbar-width:thin]"
            : "pointer-events-auto absolute left-2.5 top-2 z-20 flex max-w-[calc(100%-86px)] items-center gap-1 overflow-x-auto whitespace-nowrap rounded-lg border border-hairline bg-panel/90 px-2 py-1 text-[11px] shadow-md backdrop-blur-sm"
        }
      >
        <span className="flex items-center gap-1 font-bold text-ink1">
          <Dna className="h-3 w-3 text-gold" />
          游资基因
        </span>
        <span className="font-mono-num text-[10px] text-ink2">
          {payload.summary.zt_count}板 / {payload.summary.zb_count}炸
          {payload.summary.lhb_count > 0 ? ` / ${payload.summary.lhb_count}龙虎` : ""}
        </span>
        <span className="mx-0.5 h-3 w-px bg-hairline" />
        <div className="flex shrink-0 items-center gap-1">
          {recent.map((m) => {
            const active = selectedMarker?.date === m.date && selectedMarker.kind === m.kind;
            return (
              <button
                key={`${m.date}-${m.kind}`}
                type="button"
                onClick={() => onSelectMarker(active ? null : m)}
                title={m.detail}
                className={`font-mono-num rounded border px-1.5 py-0.5 text-[10px] font-semibold transition-all ${markerChipTone(
                  m.kind
                )} ${active ? "ring-1 ring-optic" : "opacity-85 hover:opacity-100"}`}
              >
                {m.date.slice(5)} {m.short_label}
              </button>
            );
          })}
        </div>
      </div>

      {/* Expandable Dragon-Tiger DNA Postcard */}
      {selectedMarker && (
        <div className="glass-surface pgc-pop-in pointer-events-auto absolute left-2.5 top-11 z-30 max-h-[calc(100%-48px)] w-[min(360px,calc(100%-24px))] overflow-auto rounded-xl border border-line-strong p-3 text-xs shadow-2xl">
          <div className="flex items-start justify-between gap-2">
            <div className="min-w-0">
              <div className="flex flex-wrap items-center gap-1.5">
                <span
                  className={`rounded border px-1.5 py-0.5 text-[10px] font-bold ${markerChipTone(
                    selectedMarker.kind
                  )}`}
                >
                  {selectedMarker.short_label}
                </span>
                <span className="font-mono-num font-bold text-ink1">{selectedMarker.date}</span>
                <span
                  className={`font-mono-num font-bold ${
                    selectedMarker.pct_chg == null || !Number.isFinite(selectedMarker.pct_chg)
                      ? "text-ink2"
                      : selectedMarker.pct_chg >= 0
                        ? "text-up"
                        : "text-down"
                  }`}
                >
                  {selectedMarker.pct_chg != null && Number.isFinite(selectedMarker.pct_chg)
                    ? fmtPct(selectedMarker.pct_chg)
                    : "—"}
                </span>
              </div>
              <div className="mt-1 font-semibold text-ink1">{selectedMarker.title}</div>
              <p className="mt-0.5 text-[11px] leading-snug text-ink2">{selectedMarker.detail}</p>
            </div>
            <button
              type="button"
              aria-label="关闭席位详情"
              onClick={() => onSelectMarker(null)}
              className="rounded p-1 text-ink2 hover:bg-subtle hover:text-ink1"
            >
              <X className="h-3.5 w-3.5" />
            </button>
          </div>

          {selectedMarker.seats.length > 0 && (
            <div className="mt-2.5 space-y-1 border-t border-hairline pt-2">
              <div className="flex items-center justify-between text-[10px] font-semibold text-ink2">
                <span className="flex items-center gap-1">
                  <Users className="h-3 w-3 text-optic" />
                  当日龙虎榜席位验真明细（点大佬名查历史战绩）
                </span>
              </div>
              <div className="max-h-40 space-y-1 overflow-y-auto">
                {selectedMarker.seats.map((s, idx) => (
                  <div
                    key={`${s.seat_name}-${s.side}-${idx}`}
                    className="flex items-center justify-between gap-2 rounded-md border border-hairline bg-subtle/60 px-2 py-1 text-[11px]"
                  >
                    <div className="min-w-0">
                      <div className="flex items-center gap-1">
                        <span
                          className={`rounded px-1 text-[11px] font-bold ${
                            s.side === "BUY" ? "bg-up/15 text-up" : "bg-down/15 text-down"
                          }`}
                        >
                          {s.side === "BUY" ? "买" : "卖"}
                        </span>
                        <button
                          type="button"
                          onClick={() => openSeatDossier(s.trader_name)}
                          className="truncate font-bold text-ink1 hover:text-optic hover:underline"
                        >
                          {s.trader_name}
                        </button>
                        <span
                          className={`inline-flex shrink-0 items-center gap-0.5 rounded px-1 text-[11px] font-semibold ${
                            s.auth_grade === "HIGH"
                              ? "bg-optic/15 text-optic"
                              : s.auth_grade === "LASA"
                                ? "bg-down/15 text-down"
                                : "bg-gold/15 text-gold"
                          }`}
                        >
                          {s.auth_grade === "HIGH" && <ShieldCheck className="h-2.5 w-2.5" />}
                          {s.auth_label}
                        </span>
                      </div>
                      <div className="truncate text-[11px] text-ink2">{s.seat_name}</div>
                    </div>
                    <span
                      className={`font-mono-num shrink-0 font-bold ${
                        s.net_wan >= 0 ? "text-up" : "text-down"
                      }`}
                    >
                      {fmtWan(s.net_wan)}
                    </span>
                  </div>
                ))}
              </div>
            </div>
          )}

          {/* Cross-view trading loop footer */}
          {(() => {
            const hasLhb =
              selectedMarker.kind === "lhb_buy" ||
              selectedMarker.kind === "lhb_sell" ||
              selectedMarker.seats.length > 0;
            const hasValidDay = Boolean(selectedMarker.date && isLocalDay(selectedMarker.date));
            const lhbHref =
              "/review?tab=hotmoney&sub=daily" +
              (hasValidDay ? `&day=${encodeURIComponent(selectedMarker.date)}` : "") +
              `&symbol=${encodeURIComponent(payload.symbol)}`;
            if (!hasLhb && hiddenPlan) return null;
            return (
              <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-hairline pt-2 text-[11px]">
                {hasLhb ? (
                  <Link
                    href={lhbHref}
                    className="inline-flex items-center gap-1 font-semibold text-optic hover:underline"
                  >
                    查看当日龙虎榜
                    <ExternalLink className="h-3 w-3" />
                  </Link>
                ) : (
                  <span />
                )}
                {!hiddenPlan && (
                  <div className="flex items-center gap-1.5">
                    <button
                      type="button"
                      data-testid="kline-marker-pin-btn"
                      aria-pressed={markerPinned}
                      disabled={readOnly}
                      title={readOnly ? "登录个人账户后可钉选至参谋" : "将该日异动与席位事实钉选至参谋"}
                      onClick={handleTogglePinMarker}
                      className={`inline-flex items-center gap-1 rounded-subtle border px-2 py-0.5 font-semibold disabled:opacity-45 ${
                        markerPinned
                          ? "border-purpleWarn/55 bg-purpleWarn/15 text-purpleWarn"
                          : "border-hairline bg-subtle text-ink1 hover:border-optic hover:text-optic"
                      }`}
                    >
                      <Pin className="h-3 w-3" />
                      {markerPinned ? "已钉选" : "钉选至参谋"}
                    </button>
                    <button
                      type="button"
                      onClick={handleAddPlan}
                      className={`inline-flex items-center gap-0.5 rounded-subtle border px-2 py-0.5 font-semibold ${
                        inPlan
                          ? "border-gold/50 bg-gold/15 text-gold"
                          : "border-hairline bg-subtle text-ink1 hover:border-optic hover:text-optic"
                      }`}
                    >
                      {inPlan ? "已在计划" : "+计划"}
                    </button>
                  </div>
                )}
              </div>
            );
          })()}
        </div>
      )}
    </>
  );
}
