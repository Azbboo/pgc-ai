"use client";

import { useState } from "react";
import { BellPlus, Calculator, Check, Crosshair, RotateCcw, Scale, X } from "lucide-react";
import { api } from "@/lib/api";
import { fmtPrice, safeDiv } from "@/lib/formatters";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import { useTerminalStore, useAuthStore } from "@/stores/useTerminalStore";
import type { UniversalKlineResponse } from "@/types/terminal";

/**
 * Floating K-Line Long Risk-Reward & Smart Position Sizing Sandbox (盈亏沙盘 & 智能算仓):
 * - Synced live with the translucent red-profit / green-loss band painted on ProKlineChart
 * - Computes exact Risk-Reward ratio, recommended position %, and 100-share A-share lot size
 * - 1-click sync to Monitor Rules (低吸 + 止损) or Five-Slot Tracking Plan!
 */
export function RiskSandboxCard({
  kdata,
  onClose,
}: {
  kdata: UniversalKlineResponse;
  onClose: () => void;
}) {
  const customTrigPrice = useTerminalStore((s) => s.customTrigPrice);
  const customStopPrice = useTerminalStore((s) => s.customStopPrice);
  const customTargetPrice = useTerminalStore((s) => s.customTargetPrice);
  const setCustomPrices = useTerminalStore((s) => s.setCustomPrices);
  const setPickMode = useTerminalStore((s) => s.setPickMode);
  const sandboxCapitalWan = useTerminalStore((s) => s.sandboxCapitalWan);
  const sandboxRiskPct = useTerminalStore((s) => s.sandboxRiskPct);
  const setSandboxConfig = useTerminalStore((s) => s.setSandboxConfig);
  const accessToken = useAuthStore((s) => s.accessToken);
  const setMonitorRules = useTerminalStore((s) => s.setMonitorRules);
  const slots = useTerminalStore((s) => s.slots);
  const sopRegime = useTerminalStore((s) => s.sopRegime);
  const sopTheme = useTerminalStore((s) => s.sopTheme);
  const sopPicks = useTerminalStore((s) => s.sopPicks);
  const applyRiskBook = useTerminalStore((s) => s.applyRiskBook);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const redirectToLogin = useAuthRedirect();

  const [savingAlerts, setSavingAlerts] = useState(false);
  const [savingSlot, setSavingSlot] = useState(false);

  const entry = Math.max(0.01, customTrigPrice || kdata.quote.price);
  const stop = Math.max(0.01, customStopPrice || entry * 0.94);
  const target = Math.max(0.01, customTargetPrice || entry * 1.15);

  const riskPerShare = Math.max(entry - stop, 0.0001);
  const rewardPerShare = Math.max(target - entry, 0);
  const rrRatio = safeDiv(rewardPerShare, riskPerShare, 0);
  const riskPctPrice = safeDiv(entry - stop, entry, 0) * 100;
  const rewardPctPrice = safeDiv(target - entry, entry, 0) * 100;

  const totalCapitalYuan = Math.max(1000, sandboxCapitalWan * 10000);
  const maxLossYuan = totalCapitalYuan * (Math.min(Math.max(sandboxRiskPct, 0.2), 20) / 100);
  const rawShares = entry > stop ? Math.floor(maxLossYuan / riskPerShare) : 0;
  const maxAffordableShares = Math.floor(totalCapitalYuan / entry);
  const cappedShares = Math.min(rawShares, maxAffordableShares);
  const lotShares = Math.max(0, Math.floor(cappedShares / 100) * 100);
  const lots = Math.floor(lotShares / 100);
  const positionYuan = lotShares * entry;
  const positionPct = Math.min(100, safeDiv(positionYuan, totalCapitalYuan, 0) * 100);
  const estProfitWan = (lotShares * rewardPerShare) / 10000;
  const estLossWan = (lotShares * Math.max(entry - stop, 0)) / 10000;

  const rrTone =
    rrRatio >= 2.5
      ? "border-up/50 bg-up/15 text-up"
      : rrRatio >= 1.6
      ? "border-gold/50 bg-gold/15 text-gold"
      : "border-down/50 bg-down/15 text-down";

  const handleResetAuto = () => {
    const trig = Number((kdata.quote.ma5 * 0.99 || kdata.quote.price * 0.98).toFixed(2));
    const stp = Number((kdata.quote.ma10 * 0.96 || trig * 0.94).toFixed(2));
    const tgt = Number((trig * 1.16).toFixed(2));
    setCustomPrices({ trig, stop: stp, target: tgt });
  };

  const handleSyncAlerts = async () => {
    if (!accessToken) {
      redirectToLogin("登录后可一键挂入低吸与止损到价提醒");
      return;
    }
    setSavingAlerts(true);
    try {
      await api.createMonitorRule(accessToken, {
        symbol: kdata.symbol,
        name: kdata.name,
        rule_type: "PRICE_BELOW",
        threshold: entry,
        note: `盈亏沙盘低吸位（盈亏比 ${rrRatio.toFixed(2)}:1 · 建议${positionPct.toFixed(0)}%仓）`,
      });
      await api.createMonitorRule(accessToken, {
        symbol: kdata.symbol,
        name: kdata.name,
        rule_type: "STOP_LOSS",
        threshold: stop,
        note: `盈亏沙盘纪律止损位（单笔限亏 ${sandboxRiskPct}%）`,
      });
      const rules = await api.getMonitorRules(accessToken);
      setMonitorRules(rules);
      pushToast({
        title: `已双挂提醒：${kdata.name}`,
        description: `低吸 ${fmtPrice(entry)} / 止损 ${fmtPrice(stop)}`,
        tone: "success",
      });
    } catch (err) {
      pushToast({ title: "创建提醒失败", description: String(err), tone: "danger" });
    } finally {
      setSavingAlerts(false);
    }
  };

  const handleSyncToSlot = async () => {
    if (!accessToken) {
      redirectToLogin("登录后可写入专属五格盯盘计划");
      return;
    }
    setSavingSlot(true);
    try {
      const nextSlots = slots.map((s) => ({ ...s }));
      let idx = nextSlots.findIndex((s) => s.symbol === kdata.symbol);
      if (idx < 0) idx = nextSlots.findIndex((s) => !s.symbol);
      if (idx < 0) idx = 0;
      nextSlots[idx] = {
        ...nextSlots[idx],
        slot_idx: idx,
        symbol: kdata.symbol,
        name: kdata.name,
        theme: kdata.industry || "主线核心",
        trig: entry,
        stop,
        target,
        planned_pct: Number(positionPct.toFixed(1)),
        note: `沙盘算仓 ${lots}手(${lotShares}股) · 盈亏比 ${rrRatio.toFixed(2)}:1`,
        status: "WAITING",
      };
      const updated = await api.saveRiskBook(accessToken, {
        sop_regime: sopRegime,
        sop_theme: sopTheme,
        sop_picks: sopPicks.includes(kdata.symbol) ? sopPicks : [...sopPicks, kdata.symbol],
        slots: nextSlots,
        trade_logs: useTerminalStore.getState().tradeLogs,
      });
      applyRiskBook(updated);
      pushToast({
        title: `已写入盯盘计划第 ${idx + 1} 格：${kdata.name}`,
        description: `建议 ${positionPct.toFixed(1)}% 仓位（${lots} 手）`,
        tone: "success",
      });
    } catch (err) {
      pushToast({ title: "写入计划失败", description: String(err), tone: "danger" });
    } finally {
      setSavingSlot(false);
    }
  };

  return (
    <div className="glass-surface pgc-pop-in pointer-events-auto absolute bottom-10 left-2.5 z-30 w-[min(350px,calc(100%-24px))] rounded-xl border border-line-strong p-3 text-xs shadow-2xl">
      {/* Header */}
      <div className="flex items-center justify-between gap-2 border-b border-hairline pb-2">
        <div className="flex items-center gap-1.5 font-bold text-ink1">
          <Calculator className="h-3.5 w-3.5 text-gold" />
          <span>多头盈亏沙盘 · 智能算仓</span>
        </div>
        <div className="flex items-center gap-1">
          <span className={`font-mono-num rounded border px-1.5 py-0.5 text-[10.5px] font-bold ${rrTone}`}>
            盈亏比 {rrRatio.toFixed(2)}:1
          </span>
          <button
            type="button"
            onClick={handleResetAuto}
            title="按当前均线重新锚定三线"
            className="rounded p-1 text-ink2 hover:bg-subtle hover:text-ink1"
          >
            <RotateCcw className="h-3 w-3" />
          </button>
          <button
            type="button"
            onClick={onClose}
            className="rounded p-1 text-ink2 hover:bg-subtle hover:text-ink1"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {/* Three Price Lines (Entry / Stop / Target) */}
      <div className="mt-2.5 grid grid-cols-3 gap-1.5">
        <label className="rounded-lg border border-gold/40 bg-subtle/60 p-1.5">
          <div className="flex items-center justify-between text-[10px] text-gold">
            <span>低吸进场</span>
            <button
              type="button"
              onClick={() => setPickMode("trig")}
              title="在 K 线图上点选"
              className="hover:opacity-80"
            >
              <Crosshair className="h-2.5 w-2.5" />
            </button>
          </div>
          <input
            type="number"
            step="0.01"
            value={customTrigPrice}
            onChange={(e) => setCustomPrices({ trig: Number(e.target.value) })}
            className="font-mono-num mt-0.5 w-full bg-transparent text-xs font-bold text-ink1 outline-none"
          />
        </label>

        <label className="rounded-lg border border-down/40 bg-subtle/60 p-1.5">
          <div className="flex items-center justify-between text-[10px] text-down">
            <span>纪律止损</span>
            <button
              type="button"
              onClick={() => setPickMode("stop")}
              title="在 K 线图上点选"
              className="hover:opacity-80"
            >
              <Crosshair className="h-2.5 w-2.5" />
            </button>
          </div>
          <input
            type="number"
            step="0.01"
            value={customStopPrice}
            onChange={(e) => setCustomPrices({ stop: Number(e.target.value) })}
            className="font-mono-num mt-0.5 w-full bg-transparent text-xs font-bold text-down outline-none"
          />
        </label>

        <label className="rounded-lg border border-up/40 bg-subtle/60 p-1.5">
          <div className="flex items-center justify-between text-[10px] text-up">
            <span>止盈目标</span>
            <span className="font-mono-num text-[9.5px]">+{rewardPctPrice.toFixed(0)}%</span>
          </div>
          <input
            type="number"
            step="0.01"
            value={customTargetPrice}
            onChange={(e) => setCustomPrices({ target: Number(e.target.value) })}
            className="font-mono-num mt-0.5 w-full bg-transparent text-xs font-bold text-up outline-none"
          />
        </label>
      </div>

      {/* Capital & Risk Budget Inputs */}
      <div className="mt-2 grid grid-cols-2 gap-1.5">
        <label className="flex items-center justify-between rounded-md border border-hairline bg-subtle/40 px-2 py-1 text-[10.5px]">
          <span className="text-ink2">总资金(万)</span>
          <input
            type="number"
            min="1"
            step="5"
            value={sandboxCapitalWan}
            onChange={(e) => setSandboxConfig({ capitalWan: Number(e.target.value) })}
            className="font-mono-num w-16 bg-transparent text-right font-bold text-ink1 outline-none"
          />
        </label>
        <label className="flex items-center justify-between rounded-md border border-hairline bg-subtle/40 px-2 py-1 text-[10.5px]">
          <span className="text-ink2">单笔限亏(%)</span>
          <input
            type="number"
            min="0.5"
            max="10"
            step="0.5"
            value={sandboxRiskPct}
            onChange={(e) => setSandboxConfig({ riskPct: Number(e.target.value) })}
            className="font-mono-num w-14 bg-transparent text-right font-bold text-gold outline-none"
          />
        </label>
      </div>

      {/* Smart Sizing Output Readout */}
      <div className="mt-2.5 grid grid-cols-3 gap-1.5 rounded-lg border border-hairline bg-app/80 p-2 text-center">
        <div>
          <div className="text-[10px] text-ink2">建议仓位</div>
          <div className="font-mono-num mt-0.5 text-sm font-extrabold text-optic">
            {positionPct.toFixed(1)}%
          </div>
          <div className="font-mono-num text-[9.5px] text-ink2">{(positionYuan / 10000).toFixed(1)}万</div>
        </div>
        <div className="border-x border-hairline">
          <div className="text-[10px] text-ink2">精准手数</div>
          <div className="font-mono-num mt-0.5 text-sm font-extrabold text-ink1">{lots}手</div>
          <div className="font-mono-num text-[9.5px] text-ink2">{lotShares.toLocaleString()}股</div>
        </div>
        <div>
          <div className="text-[10px] text-ink2">目标 / 止损</div>
          <div className="font-mono-num mt-0.5 text-[11px] font-bold text-up">
            +{estProfitWan.toFixed(2)}万
          </div>
          <div className="font-mono-num text-[10px] font-semibold text-down">
            -{estLossWan.toFixed(2)}万 (-{riskPctPrice.toFixed(1)}%)
          </div>
        </div>
      </div>

      {entry <= stop && (
        <div className="mt-1.5 text-[10px] font-semibold text-down">
          提示：纪律止损价需低于低吸进场价，才能计算合理风控仓位。
        </div>
      )}

      {/* 1-Click Sync Actions */}
      <div className="mt-2.5 grid grid-cols-2 gap-1.5 text-[11px]">
        <button
          type="button"
          disabled={savingAlerts || entry <= stop}
          onClick={handleSyncAlerts}
          className="flex items-center justify-center gap-1 rounded-md border border-gold/50 bg-gold/15 py-1.5 font-semibold text-gold transition-colors hover:bg-gold hover:text-slate-950 disabled:opacity-45"
        >
          <BellPlus className="h-3.5 w-3.5" />
          {savingAlerts ? "挂载中..." : "双挂低吸/止损提醒"}
        </button>
        <button
          type="button"
          disabled={savingSlot || entry <= stop}
          onClick={handleSyncToSlot}
          className="flex items-center justify-center gap-1 rounded-md border border-optic/50 bg-optic/15 py-1.5 font-semibold text-optic transition-colors hover:bg-optic hover:text-slate-950 disabled:opacity-45"
        >
          {savingSlot ? <Check className="h-3.5 w-3.5" /> : <Scale className="h-3.5 w-3.5" />}
          {savingSlot ? "写入中..." : "写入五格盯盘计划"}
        </button>
      </div>
    </div>
  );
}
