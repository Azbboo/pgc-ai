"use client";

import { useEffect, useState } from "react";
import { BellPlus, FolderPlus, LineChart, RotateCcw, ShieldAlert, Sliders, X } from "lucide-react";
import { persistSopPicks } from "@/lib/sopSync";
import { fmtPct, fmtPrice, safeNum } from "@/lib/formatters";
import { api } from "@/lib/api";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { SafetySpaceMode, SafetySpaceSimulateResponse, SafetySpaceStockRow } from "@/types/theme";

interface Props {
  row: SafetySpaceStockRow;
  tradeDate: string;
  mode: SafetySpaceMode;
  assumedIndexPct: number;
  isLatestClose: boolean;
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
  isLatestClose,
  onClose,
  onSelectKline,
}: Props) {
  const accessToken = useAuthStore((s) => s.accessToken);
  const setMonitorRules = useTerminalStore((s) => s.setMonitorRules);
  const setResearchPool = useTerminalStore((s) => s.setResearchPool);
  const sopPicks = useTerminalStore((s) => s.sopPicks);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const redirectToLogin = useAuthRedirect();

  const [overrides, setOverrides] = useState<Record<number, number>>({});
  const [simResult, setSimResult] = useState<SafetySpaceSimulateResponse | null>(null);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);
  const [saving, setSaving] = useState<"alert" | "pool" | null>(null);
  const current = () => !!accessToken && accessToken === useAuthStore.getState().accessToken;

  // Reset overrides when switching stock or global mode
  useEffect(() => {
    setOverrides({});
    setSimResult(null);
  }, [row.symbol, tradeDate, mode, assumedIndexPct]);

  useEffect(() => {
    const keys = Object.keys(overrides);
    setSimResult(null);
    setFailed(false);
    setBusy(keys.length > 0);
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
        .catch(() => {
          if (active) setFailed(true);
        })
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
      redirectToLogin("登录后即可一键挂载到价提醒");
      return;
    }
    if (!isLatestClose || saving || !current()) return;
    const trigPx = activeRow.t1_trigger_price;
    if (!trigPx || trigPx <= 0) {
      pushToast({ title: "当前暂无有效触线价格", tone: "warn" });
      return;
    }
    setSaving("alert");
    try {
      const created = await api.createMonitorRule(accessToken, {
        symbol: row.symbol,
        name: row.name,
        rule_type: "PRICE_ABOVE",
        threshold: trigPx,
        note: `异动推演 · ${tradeDate} 参考价 ¥${trigPx.toFixed(2)}`,
      });
      if (!current()) return;
      const currentRules = useTerminalStore.getState().monitorRules;
      setMonitorRules([created, ...currentRules.filter((r) => r.rule_id !== created.rule_id)]);
      pushToast({
        title: `已保存到价提醒 · ${row.name}`,
        description: `参考价 ¥${trigPx.toFixed(2)}，按个人提醒设置通知`,
        tone: "success",
      });
    } catch (err) {
      if (current())
        pushToast({
          title: "保存提醒失败",
          description: err instanceof Error ? err.message : undefined,
          tone: "danger",
        });
    } finally {
      setSaving(null);
    }
  };

  const handleJoinPool = async () => {
    if (!accessToken) {
      redirectToLogin("登录后即可加入待买预案");
      return;
    }
    if (saving || !current()) return;
    setSaving("pool");
    try {
      const updated = await api.addResearchPool(accessToken, [row.symbol], "异动推演加入");
      if (!current()) return;
      setResearchPool(updated);
      const clean = row.symbol.toUpperCase();
      const saved = sopPicks.includes(clean) || (await persistSopPicks(accessToken, [clean]));
      if (!current()) return;
      pushToast(
        saved
          ? { title: "已加入待买预案 · " + row.name, tone: "success" }
          : { title: "已加入待买预案，明日观察保存失败", tone: "warn" }
      );
    } catch {
      if (current()) pushToast({ title: "加入待买预案失败", tone: "danger" });
    } finally {
      setSaving(null);
    }
  };

  return (
    <div className="rounded-subtle border border-hairline bg-rail/60 p-2.5 text-xs tabular-nums">
      {/* Header Row */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-hairline pb-2">
        <div className="flex flex-wrap items-center gap-2">
          <Sliders className="h-3.5 w-3.5 text-optic" />
          <span className="font-bold text-ink1">
            {row.name}（<span className="font-mono-num">{row.code}</span>）· 异动推演
          </span>
          <span className="rounded-subtle bg-panel px-1.5 py-0.5 text-[10px] text-ink2">
            {row.board_label}
            {row.reference ? " · 参考" + row.reference : " · 纯涨幅"}
          </span>
          {row.ord_anomaly_count_10d > 0 && (
            <span
              className={`font-mono-num tabular-nums rounded-subtle border px-1.5 py-0.5 text-[10px] font-semibold ${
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
            className="flex items-center gap-1 rounded-subtle border border-hairline bg-panel px-2 py-1 text-[11px] font-medium text-ink1 hover:border-optic"
          >
            <LineChart className="h-3 w-3 text-optic" />看 K 线
          </button>
          <button
            type="button"
            onClick={handleMountAlert}
            disabled={!isLatestClose || busy || failed || !!saving || !activeRow.t1_trigger_price}
            title={isLatestClose ? "按所示参考价创建提醒" : "历史推演仅供回看"}
            className="flex items-center gap-1 rounded-subtle border border-purpleWarn/40 bg-purpleWarn/10 px-2 py-1 text-[11px] font-medium text-purpleWarn hover:bg-purpleWarn/20"
          >
            <BellPlus className="h-3 w-3" />
            {isLatestClose ? "设到价提醒" : "历史推演仅供回看"}
          </button>
          <button
            type="button"
            onClick={handleJoinPool}
            disabled={!!saving}
            className="flex items-center gap-1 rounded-subtle bg-optic/15 px-2 py-1 text-[11px] font-medium text-optic hover:bg-optic hover:text-[var(--control-ink)]"
          >
            <FolderPlus className="h-3 w-3" />
            入明日池
          </button>
          <button
            type="button"
            onClick={onClose}
            aria-label="关闭沙盘"
            className="rounded-subtle p-1 text-ink2 hover:bg-panel hover:text-ink1"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {/* Metrics & Deviation Gauges */}
      <div className="mt-2.5 grid grid-cols-1 gap-2.5 lg:grid-cols-12">
        <div className="space-y-2 rounded-subtle border border-hairline bg-panel/70 p-2.5 lg:col-span-4">
          <div className="flex items-center justify-between text-[11px]">
            <span className="text-ink2">当前 10 日累计偏离</span>
            <span className="font-mono-num tabular-nums font-bold text-ink1">{fmtPct(row.dev_10d_pct, 1, false)} / 100%</span>
          </div>
          <div className="h-1 overflow-hidden rounded-subtle bg-subtle">
            <div
              className={`h-full rounded-subtle ${
                row.dev_10d_pct >= 85 ? "bg-purpleWarn" : row.dev_10d_pct >= 65 ? "bg-gold" : "bg-optic"
              }`}
              style={{ width: `${Math.min(100, Math.max(0, safeNum(row.dev_10d_pct)))}%` }}
            />
          </div>

          <div className="flex items-center justify-between text-[11px]">
            <span className="text-ink2">当前 30 日累计偏离</span>
            <span className="font-mono-num tabular-nums font-bold text-ink1">{fmtPct(row.dev_30d_pct, 1, false)} / 200%</span>
          </div>
          <div className="h-1 overflow-hidden rounded-subtle bg-subtle">
            <div
              className={`h-full rounded-subtle ${
                row.dev_30d_pct >= 175 ? "bg-purpleWarn" : row.dev_30d_pct >= 140 ? "bg-gold" : "bg-optic"
              }`}
              style={{ width: `${Math.min(100, Math.max(0, safeNum(row.dev_30d_pct) / 2))}%` }}
            />
          </div>

          <div className="font-mono-num tabular-nums grid grid-cols-2 gap-1.5 pt-1 text-[11px]">
            <div className="rounded-subtle bg-subtle px-2 py-1">
              <div className="text-ink2">次日模拟上限</div>
              <div className="font-bold text-gold">
                {activeRow.t1_safe_cap_price > 0 ? `¥${activeRow.t1_safe_cap_price.toFixed(2)}` : "—"}
              </div>
            </div>
            <div className="rounded-subtle bg-subtle px-2 py-1">
              <div className="text-ink2">次日模拟触线价</div>
              <div className="font-bold text-purpleWarn">
                {activeRow.t1_trigger_price > 0
                  ? `¥${activeRow.t1_trigger_price.toFixed(2)} (${fmtSigned(activeRow.t1_trigger_pct, 1)})`
                  : "—"}
              </div>
            </div>
          </div>

          {row.control_hint && (
            <div className="flex items-start gap-1.5 rounded-subtle border border-gold/30 bg-gold/10 px-2 py-1.5 text-[11px] text-ink1">
              <ShieldAlert className="mt-0.5 h-3.5 w-3.5 shrink-0 text-gold" />
              <span>{row.control_hint}</span>
            </div>
          )}
        </div>

        {/* Interactive T+1..T+5 Overrides */}
        <div className="space-y-2 rounded-subtle border border-hairline bg-panel/70 p-2.5 lg:col-span-8">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="text-[11px] font-semibold text-ink1">
              调整前五日涨跌幅，比较十日模拟路径
              {failed && (
                <span role="alert" className="ml-2 text-gold">
                  本次计算失败，当前展示原路径
                </span>
              )}
            </div>
            <div className="flex flex-wrap items-center gap-1.5">
              <button
                type="button"
                onClick={() => setOverrides({ 1: -3.0 })}
                className="rounded-subtle border border-hairline bg-subtle px-2 py-0.5 text-[10px] text-ink1 hover:border-optic"
              >
                明日回踩 -3% 控异动
              </button>
              <button
                type="button"
                onClick={() => setOverrides({ 1: 0.0 })}
                className="rounded-subtle border border-hairline bg-subtle px-2 py-0.5 text-[10px] text-ink1 hover:border-optic"
              >
                明日平盘横盘 0%
              </button>
              {hasOverrides && (
                <button
                  type="button"
                  onClick={() => setOverrides({})}
                  className="flex items-center gap-1 rounded-subtle border border-hairline bg-subtle px-2 py-0.5 text-[10px] text-ink2 hover:text-ink1"
                >
                  <RotateCcw className="h-2.5 w-2.5" />
                  恢复默认推演
                </button>
              )}
            </div>
          </div>

          <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
            {(activeRow.days ?? []).slice(0, 5).map((cell) => {
              const isOverridden = overrides[cell.day_idx] !== undefined;
              const sliderVal = isOverridden ? overrides[cell.day_idx] : cell.pct_chg;
              return (
                <div
                  key={cell.day_idx}
                  className={`rounded-subtle border p-2 ${
                    cell.would_trigger
                      ? "border-purpleWarn/60 bg-purpleWarn/10"
                      : isOverridden
                        ? "border-optic/60 bg-optic/10"
                        : "border-hairline bg-subtle/60"
                  }`}
                >
                  <div className="flex items-center justify-between text-[10px]">
                    <span className="font-mono-num tabular-nums font-semibold text-ink1">
                      {cell.label} ({cell.mmdd})
                    </span>
                    {cell.would_trigger && <span className="font-bold text-purpleWarn">触红线</span>}
                  </div>
                  <input
                    type="range"
                    aria-label={cell.label + " 模拟涨跌幅"}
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
                  <div className="font-mono-num tabular-nums mt-1 flex items-center justify-between text-[11px]">
                    <span
                      className={`font-bold ${
                        sliderVal > 0 ? "text-up" : sliderVal < 0 ? "text-down" : "text-ink2"
                      }`}
                    >
                      {fmtSigned(sliderVal)}
                    </span>
                    <span className="text-[10px] text-ink2">¥{fmtPrice(cell.sim_close)}</span>
                  </div>
                </div>
              );
            })}
          </div>

          {/* Simulated 10-day Strip + Delta */}
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-subtle bg-subtle px-2.5 py-1.5 text-[11px]">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="text-ink2">{busy ? "推演计算中..." : "当前路径十日空间："}</span>
              <span
                className={`font-mono-num tabular-nums font-bold ${activeRow.cum_10d_pct >= 0 ? "text-up" : "text-down"}`}
              >
                {fmtSigned(activeRow.cum_10d_pct)}
              </span>
              {hasOverrides && (
                <span
                  className={`font-mono-num tabular-nums rounded-subtle px-1.5 py-0.5 text-[10px] font-semibold ${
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
              {(activeRow.days ?? []).map((d) => (
                <span
                  key={d.day_idx}
                  title={`${d.label || "待核"} (${d.mmdd || "—"}) · ${fmtSigned(d.pct_chg)}`}
                  className={`font-mono-num tabular-nums rounded-subtle px-1.5 py-0.5 text-[10px] ${
                    d.status === "TRIGGERED"
                      ? "bg-purpleWarn/25 font-bold text-purpleWarn"
                      : d.status === "LIMIT_UP"
                        ? "bg-amber-400/85 font-bold text-amber-950"
                        : d.status === "PARTIAL"
                          ? "bg-gold/20 text-ink1"
                          : "bg-optic/10 text-ink1"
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
