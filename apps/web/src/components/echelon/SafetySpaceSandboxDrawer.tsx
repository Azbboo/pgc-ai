"use client";

import { useEffect, useState } from "react";
import { BellPlus, FolderPlus, LineChart, RotateCcw, ShieldAlert, Sliders, X } from "lucide-react";
import { api } from "@/lib/api";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type {
  SafetySpaceMode,
  SafetySpaceSimulateResponse,
  SafetySpaceStockRow,
} from "@/types/theme";

interface Props {
  row: SafetySpaceStockRow;
  tradeDate: string;
  mode: SafetySpaceMode;
  assumedIndexPct: number;
  onClose: () => void;
  onSelectKline: (symbol: string) => void;
}

function fmtSigned(v: number, digits = 2): string {
  const safe = Number.isFinite(v) ? v : 0;
  return `${safe >= 0 ? "+" : ""}${safe.toFixed(digits)}%`;
}

export function SafetySpaceSandboxDrawer({
  row,
  tradeDate,
  mode,
  assumedIndexPct,
  onClose,
  onSelectKline,
}: Props) {
  const accessToken = useAuthStore((s) => s.accessToken);
  const setMonitorRules = useTerminalStore((s) => s.setMonitorRules);
  const setResearchPool = useTerminalStore((s) => s.setResearchPool);
  const sopPicks = useTerminalStore((s) => s.sopPicks);
  const setSopFields = useTerminalStore((s) => s.setSopFields);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const redirectToLogin = useAuthRedirect();

  const [overrides, setOverrides] = useState<Record<number, number>>({});
  const [simResult, setSimResult] = useState<SafetySpaceSimulateResponse | null>(null);
  const [busy, setBusy] = useState(false);

  // Reset overrides when switching stock or global mode
  useEffect(() => {
    setOverrides({});
    setSimResult(null);
  }, [row.symbol, tradeDate, mode, assumedIndexPct]);

  useEffect(() => {
    const keys = Object.keys(overrides);
    if (keys.length === 0) {
      setSimResult(null);
      return;
    }
    let active = true;
    const timer = setTimeout(() => {
      setBusy(true);
      api
        .echelonSafetySimulate({
          symbol: row.symbol,
          trade_date: tradeDate,
          mode,
          assumed_index_pct: assumedIndexPct,
          custom_overrides: overrides,
        })
        .then((res) => {
          if (active) setSimResult(res);
        })
        .catch(() => {})
        .finally(() => {
          if (active) setBusy(false);
        });
    }, 180);
    return () => {
      active = false;
      clearTimeout(timer);
    };
  }, [overrides, row.symbol, tradeDate, mode, assumedIndexPct]);

  const activeRow = simResult?.row ?? row;
  const maxLim = row.limit_ratio_pct || 10;
  const hasOverrides = Object.keys(overrides).length > 0;
  const deltaCum = simResult?.delta_cum_10d_pct ?? 0;

  const handleMountAlert = async () => {
    if (!accessToken) {
      redirectToLogin("登录后即可一键挂载压异动价盯盘提醒");
      return;
    }
    const trigPx = row.t1_trigger_price > 0 ? row.t1_trigger_price : row.t1_safe_cap_price;
    if (!trigPx || trigPx <= 0) {
      pushToast({ title: "当前暂无有效触线价格", tone: "warn" });
      return;
    }
    try {
      const created = await api.createMonitorRule(accessToken, {
        symbol: row.symbol,
        name: row.name,
        rule_type: "PRICE_ABOVE",
        threshold: trigPx,
        note: `压异动触线预警（安全上限 ¥${row.t1_safe_cap_price.toFixed(2)}）`,
      });
      const currentRules = useTerminalStore.getState().monitorRules;
      setMonitorRules([created, ...currentRules]);
      pushToast({
        title: `已挂载压异动预警：${row.name}`,
        description: `上穿触线价 ¥${trigPx.toFixed(2)} 时实时弹窗提示`,
        tone: "success",
      });
    } catch (err) {
      pushToast({ title: "挂载预警失败", description: String(err), tone: "danger" });
    }
  };

  const handleJoinPool = async () => {
    if (!accessToken) {
      redirectToLogin("登录后即可加入明日作战池");
      return;
    }
    try {
      const updated = await api.addResearchPool(accessToken, [row.symbol], "安全空间推演加入");
      setResearchPool(updated);
      const clean = row.symbol.toUpperCase();
      if (!sopPicks.includes(clean)) {
        setSopFields({ sopPicks: [...sopPicks, clean] });
      }
      pushToast({ title: `已加入「明日作战池」：${row.name}`, tone: "success" });
    } catch (err) {
      pushToast({ title: "入池失败", description: String(err), tone: "danger" });
    }
  };

  return (
    <div className="rounded-lg border border-optic/35 bg-subtle/90 p-3 text-xs shadow-inner">
      {/* Header Row */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline pb-2">
        <div className="flex flex-wrap items-center gap-2">
          <Sliders className="h-3.5 w-3.5 text-optic" />
          <span className="font-bold text-ink1">
            {row.name}（<span className="font-mono-num">{row.code}</span>）· 控异动沙盘推演
          </span>
          <span className="rounded bg-panel px-1.5 py-0.5 text-[10px] text-ink2">
            {row.board_label}
          </span>
          {row.ord_anomaly_count_10d > 0 && (
            <span
              className={`font-mono-num rounded border px-1.5 py-0.5 text-[10px] font-semibold ${
                row.ord_anomaly_risk === "DANGER"
                  ? "border-purpleWarn/50 bg-purpleWarn/15 text-purpleWarn"
                  : "border-gold/40 bg-gold/10 text-gold"
              }`}
            >
              近10日普通异动 {row.ord_anomaly_count_10d}/{row.ord_anomaly_limit} 次
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <button
            type="button"
            onClick={() => onSelectKline(row.symbol)}
            className="flex items-center gap-1 rounded border border-hairline bg-panel px-2 py-1 text-[11px] font-medium text-ink1 hover:border-optic"
          >
            <LineChart className="h-3 w-3 text-optic" />
            看 K 线
          </button>
          <button
            type="button"
            onClick={handleMountAlert}
            className="flex items-center gap-1 rounded border border-purpleWarn/40 bg-purpleWarn/10 px-2 py-1 text-[11px] font-medium text-purpleWarn hover:bg-purpleWarn/20"
          >
            <BellPlus className="h-3 w-3" />
            挂触线提醒
          </button>
          <button
            type="button"
            onClick={handleJoinPool}
            className="flex items-center gap-1 rounded bg-optic/15 px-2 py-1 text-[11px] font-medium text-optic hover:bg-optic hover:text-slate-950"
          >
            <FolderPlus className="h-3 w-3" />
            入明日池
          </button>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭沙盘"
            className="rounded p-1 text-ink2 hover:bg-panel hover:text-ink1"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {/* Metrics & Deviation Gauges */}
      <div className="mt-2.5 grid grid-cols-1 gap-2.5 lg:grid-cols-12">
        <div className="space-y-2 rounded-md border border-hairline bg-panel/70 p-2.5 lg:col-span-4">
          <div className="flex items-center justify-between text-[11px]">
            <span className="text-ink2">当前 10 日累计偏离</span>
            <span className="font-mono-num font-bold text-ink1">
              {row.dev_10d_pct.toFixed(1)}% / 100%
            </span>
          </div>
          <div className="h-1.5 overflow-hidden rounded-full bg-subtle">
            <div
              className={`h-full rounded-full ${
                row.dev_10d_pct >= 85 ? "bg-purpleWarn" : row.dev_10d_pct >= 65 ? "bg-gold" : "bg-optic"
              }`}
              style={{ width: `${Math.min(100, Math.max(2, row.dev_10d_pct))}%` }}
            />
          </div>

          <div className="flex items-center justify-between text-[11px]">
            <span className="text-ink2">当前 30 日累计偏离</span>
            <span className="font-mono-num font-bold text-ink1">
              {row.dev_30d_pct.toFixed(1)}% / 200%
            </span>
          </div>
          <div className="h-1.5 overflow-hidden rounded-full bg-subtle">
            <div
              className={`h-full rounded-full ${
                row.dev_30d_pct >= 175 ? "bg-purpleWarn" : row.dev_30d_pct >= 140 ? "bg-gold" : "bg-optic"
              }`}
              style={{ width: `${Math.min(100, Math.max(2, row.dev_30d_pct / 2))}%` }}
            />
          </div>

          <div className="font-mono-num grid grid-cols-2 gap-1.5 pt-1 text-[10.5px]">
            <div className="rounded bg-subtle px-2 py-1">
              <div className="text-ink2">明日安全上限价</div>
              <div className="font-bold text-gold">
                {row.t1_safe_cap_price > 0 ? `¥${row.t1_safe_cap_price.toFixed(2)}` : "—"}
              </div>
            </div>
            <div className="rounded bg-subtle px-2 py-1">
              <div className="text-ink2">触线停牌预警价</div>
              <div className="font-bold text-purpleWarn">
                {row.t1_trigger_price > 0
                  ? `¥${row.t1_trigger_price.toFixed(2)} (${fmtSigned(row.t1_trigger_pct, 1)})`
                  : "—"}
              </div>
            </div>
          </div>

          {row.control_hint && (
            <div className="flex items-start gap-1.5 rounded border border-gold/30 bg-gold/10 px-2 py-1.5 text-[10.5px] text-ink1">
              <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0 text-gold" />
              <span>{row.control_hint}</span>
            </div>
          )}
        </div>

        {/* Interactive T+1..T+5 Overrides */}
        <div className="space-y-2 rounded-md border border-hairline bg-panel/70 p-2.5 lg:col-span-8">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="text-[11px] font-semibold text-ink1">
              手动模拟 T+1 至 T+5 涨跌幅（拖动验证“压异动低吸”对后续空间的释放）
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                onClick={() => setOverrides({ 1: -3.0 })}
                className="rounded border border-hairline bg-subtle px-2 py-0.5 text-[10px] text-ink1 hover:border-optic"
              >
                明日回踩 -3% 控异动
              </button>
              <button
                type="button"
                onClick={() => setOverrides({ 1: 0.0 })}
                className="rounded border border-hairline bg-subtle px-2 py-0.5 text-[10px] text-ink1 hover:border-optic"
              >
                明日平盘横盘 0%
              </button>
              {hasOverrides && (
                <button
                  type="button"
                  onClick={() => setOverrides({})}
                  className="flex items-center gap-1 rounded border border-hairline bg-subtle px-2 py-0.5 text-[10px] text-ink2 hover:text-ink1"
                >
                  <RotateCcw className="h-2.5 w-2.5" />
                  恢复默认推演
                </button>
              )}
            </div>
          </div>

          <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
            {activeRow.days.slice(0, 5).map((cell) => {
              const isOverridden = overrides[cell.day_idx] !== undefined;
              const sliderVal = isOverridden ? overrides[cell.day_idx] : cell.pct_chg;
              return (
                <div
                  key={cell.day_idx}
                  className={`rounded border p-2 ${
                    cell.would_trigger
                      ? "border-purpleWarn/60 bg-purpleWarn/10"
                      : isOverridden
                      ? "border-optic/60 bg-optic/10"
                      : "border-hairline bg-subtle/60"
                  }`}
                >
                  <div className="flex items-center justify-between text-[10px]">
                    <span className="font-mono-num font-semibold text-ink1">
                      {cell.label} ({cell.mmdd})
                    </span>
                    {cell.would_trigger && (
                      <span className="font-bold text-purpleWarn">触红线</span>
                    )}
                  </div>
                  <input
                    type="range"
                    min={-maxLim}
                    max={maxLim}
                    step={0.5}
                    value={sliderVal}
                    onChange={(e) => {
                      const val = Number(e.target.value);
                      setOverrides((prev) => ({ ...prev, [cell.day_idx]: val }));
                    }}
                    className="mt-1.5 w-full accent-amber-500"
                  />
                  <div className="font-mono-num mt-1 flex items-center justify-between text-[11px]">
                    <span
                      className={`font-bold ${
                        sliderVal > 0 ? "text-up" : sliderVal < 0 ? "text-down" : "text-ink2"
                      }`}
                    >
                      {fmtSigned(sliderVal)}
                    </span>
                    <span className="text-[10px] text-ink2">¥{cell.sim_close.toFixed(2)}</span>
                  </div>
                </div>
              );
            })}
          </div>

          {/* Simulated 10-day Strip + Delta */}
          <div className="flex flex-wrap items-center justify-between gap-2 rounded bg-subtle px-2.5 py-1.5 text-[11px]">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-ink2">{busy ? "推演计算中..." : "当前路径十日空间："}</span>
              <span
                className={`font-mono-num font-bold ${
                  activeRow.cum_10d_pct >= 0 ? "text-up" : "text-down"
                }`}
              >
                {fmtSigned(activeRow.cum_10d_pct)}
              </span>
              {hasOverrides && (
                <span
                  className={`font-mono-num rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                    deltaCum > 0
                      ? "bg-up/15 text-up"
                      : deltaCum < 0
                      ? "bg-down/15 text-down"
                      : "bg-panel text-ink2"
                  }`}
                >
                  较默认 {fmtSigned(deltaCum)}
                </span>
              )}
            </div>

            <div className="flex flex-wrap items-center gap-1">
              {activeRow.days.map((d) => (
                <span
                  key={d.day_idx}
                  title={`${d.label} (${d.mmdd}): ${fmtSigned(d.pct_chg)}`}
                  className={`font-mono-num rounded px-1.5 py-0.5 text-[10px] ${
                    d.status === "TRIGGERED"
                      ? "bg-purpleWarn/25 font-bold text-purpleWarn"
                      : d.status === "LIMIT_UP"
                      ? "bg-amber-400/85 font-bold text-amber-950"
                      : d.status === "PARTIAL"
                      ? "bg-gold/20 text-ink1"
                      : "bg-optic/12 text-ink2"
                  }`}
                >
                  {d.label}:{fmtSigned(d.pct_chg, 1)}
                </span>
              ))}
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
