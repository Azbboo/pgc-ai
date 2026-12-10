"use client";

import { useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { ArrowRightLeft, CheckSquare, Radio, ShieldAlert, Trash2, X } from "lucide-react";
import { api } from "@/lib/api";
import { fmtPct, fmtPrice, safeDiv } from "@/lib/formatters";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import { useTerminalStore, useAuthStore, useRealtimeTickStore } from "@/stores/useTerminalStore";
import type { PositionSlot } from "@/types/terminal";

const THREE_QUESTIONS = [
  "① 属于当日主线前排核心（非午后跟风杂毛）",
  "② 买点位于回踩均线低吸带（绝不追高 +5%）",
  "③ 止损位明确且低吸盈亏比 ≥ 2 : 1",
];

function signalMeta(signal: string) {
  if (signal === "STOP_BREACHED") return { label: "跌破止损", cls: "border-statusDanger/60 bg-statusDanger/15 text-statusDanger" };
  if (signal === "IN_STRIKE") return { label: "进入低吸带", cls: "border-gold/60 bg-gold/15 text-gold" };
  if (signal === "TARGET_HIT") return { label: "触及目标", cls: "border-statusSuccess/60 bg-statusSuccess/15 text-statusSuccess" };
  if (signal === "WAITING") return { label: "盯盘守候", cls: "border-optic/40 bg-optic/10 text-optic" };
  return { label: "空闲", cls: "border-hairline bg-subtle text-ink2" };
}

/** High-density 5-Slot Watch Plan tailored for the Right Action Cockpit. */
export function PositionSlotTracker() {
  const slots = useTerminalStore((s) => s.slots);
  const liveTicks = useRealtimeTickStore((s) => s.liveTicks);
  const sopRegime = useTerminalStore((s) => s.sopRegime);
  const sopTheme = useTerminalStore((s) => s.sopTheme);
  const sopPicks = useTerminalStore((s) => s.sopPicks);
  const tradeLogs = useTerminalStore((s) => s.tradeLogs);
  const accessToken = useAuthStore((s) => s.accessToken);
  const applyRiskBook = useTerminalStore((s) => s.applyRiskBook);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const redirectToLogin = useAuthRedirect();

  const [checks, setChecks] = useState<[boolean, boolean, boolean]>([false, false, false]);
  const [settleSlot, setSettleSlot] = useState<PositionSlot | null>(null);
  const [settleMode, setSettleMode] = useState<"A_CORE_PULLBACK" | "B_CHASE_LAGGARD">("A_CORE_PULLBACK");
  const [entryPx, setEntryPx] = useState("");
  const [exitPx, setExitPx] = useState("");
  const [settleNote, setSettleNote] = useState("");

  const allChecked = checks.every(Boolean);

  const handleClearSlot = async (slotIdx: number) => {
    if (!accessToken) {
      redirectToLogin("登录后可编辑和保存你的五格盯盘计划");
      return;
    }
    const next = slots.map((s) =>
      s.slot_idx === slotIdx
        ? {
            slot_idx: slotIdx,
            symbol: "",
            name: "",
            theme: "",
            trig: 0,
            stop: 0,
            target: 0,
            planned_pct: 0,
            note: "",
            status: "EMPTY",
            track_signal: "EMPTY",
          }
        : s
    );
    try {
      const updated = await api.saveRiskBook(accessToken, {
        sop_regime: sopRegime,
        sop_theme: sopTheme,
        sop_picks: sopPicks,
        slots: next,
        trade_logs: tradeLogs,
      });
      applyRiskBook(updated);
      pushToast({ title: `已清空盯盘计划 ${slotIdx + 1}`, tone: "info" });
    } catch (err) {
      pushToast({ title: "清空失败", description: String(err), tone: "danger" });
    }
  };

  const openSettleModal = (slot: PositionSlot, livePx: number) => {
    setSettleSlot(slot);
    setSettleMode("A_CORE_PULLBACK");
    setEntryPx(String(slot.trig || livePx));
    setExitPx(String(livePx || slot.target));
    setSettleNote(`盯盘计划 ${slot.slot_idx + 1} 结算`);
  };

  const submitConvert = async () => {
    if (!settleSlot) return;
    if (!accessToken) {
      setSettleSlot(null);
      redirectToLogin("登录后可结算盯盘计划并写入交易纠偏账本");
      return;
    }
    try {
      const updated = await api.convertSlotToLog(accessToken, settleSlot.slot_idx, {
        mode: settleMode,
        entry_price: Number(entryPx),
        exit_price: Number(exitPx),
        note: settleNote,
        clear_slot: true,
      });
      applyRiskBook(updated);
      setSettleSlot(null);
      pushToast({ title: "已结算转入交割账本并更新收益曲线", tone: "success" });
    } catch (err) {
      pushToast({ title: "结算失败", description: String(err), tone: "danger" });
    }
  };

  return (
    <div className="space-y-3 text-xs">
      <div className="flex items-center justify-between gap-2">
        <span className="flex items-center gap-1.5 font-bold text-ink1">
          <Radio className="h-3.5 w-3.5 text-gold" />
          五格盯盘计划（现价偏离与止损监控）
        </span>
        <span
          className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
            allChecked ? "border-down/50 bg-down/15 text-down" : "border-gold/50 bg-gold/10 text-gold"
          }`}
        >
          {allChecked ? "买前三问已通过" : "下单前勾选三问"}
        </span>
      </div>

      {/* Discipline Checklist */}
      <div className="space-y-1.5 panel-card p-2.5">
        {THREE_QUESTIONS.map((q, i) => (
          <label key={i} className="flex cursor-pointer items-center gap-2 text-[11px] text-ink1">
            <input
              type="checkbox"
              checked={checks[i]}
              onChange={(e) => {
                const next: [boolean, boolean, boolean] = [...checks] as [boolean, boolean, boolean];
                next[i] = e.target.checked;
                setChecks(next);
              }}
              className="accent-optic"
            />
            <span>{q}</span>
          </label>
        ))}
      </div>

      {/* 5 High-Density Vertical Cards */}
      <div className="space-y-2">
        {slots.map((slot) => {
          const tick = slot.symbol ? liveTicks[slot.symbol.toUpperCase()] : undefined;
          const livePx = tick?.price ?? slot.live_price ?? slot.trig;
          const liveChg = tick?.pct_chg ?? slot.live_chg_pct ?? 0;

          let signal = slot.track_signal || "EMPTY";
          let distTrig = slot.dist_to_trig_pct ?? 0;
          let distStop = slot.dist_to_stop_pct ?? 0;
          if (slot.symbol && livePx > 0) {
            distTrig = Number((safeDiv(livePx - slot.trig, slot.trig, 0) * 100).toFixed(2));
            distStop = Number((safeDiv(livePx - slot.stop, slot.stop, 0) * 100).toFixed(2));
            if (slot.stop > 0 && livePx <= slot.stop) signal = "STOP_BREACHED";
            else if (slot.target > 0 && livePx >= slot.target) signal = "TARGET_HIT";
            else if (slot.trig > 0 && Math.abs(distTrig) <= 2.5) signal = "IN_STRIKE";
            else signal = "WAITING";
          }
          const sm = signalMeta(signal);

          return (
            <div key={slot.slot_idx} className="panel-card p-2.5">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-1.5">
                  <span className="font-mono-num rounded bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">
                    计划 {slot.slot_idx + 1}
                  </span>
                  {slot.symbol ? (
                    <button
                      type="button"
                      onClick={() => selectStock(slot.symbol, true)}
                      className="font-bold text-ink1 hover:text-optic"
                    >
                      {slot.name}{" "}
                      <span className="font-mono-num text-[10px] font-normal text-ink2">
                        {slot.symbol.split(".")[0]}
                      </span>
                    </button>
                  ) : (
                    <span className="flex items-center gap-1 text-[11px] text-ink2">
                      <CheckSquare className="h-3 w-3 opacity-50" />
                      空仓位计划
                    </span>
                  )}
                </div>

                <div className="flex items-center gap-1.5">
                  {slot.symbol && (
                    <span className="font-mono-num text-xs font-bold text-ink1">
                      {fmtPrice(livePx)}{" "}
                      <span className={liveChg >= 0 ? "text-[11px] text-up" : "text-[11px] text-down"}>
                        {fmtPct(liveChg)}
                      </span>
                    </span>
                  )}
                  <span className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${sm.cls}`}>
                    {sm.label}
                  </span>
                </div>
              </div>

              {slot.symbol && (
                <>
                  <div className="font-mono-num mt-2 grid grid-cols-3 gap-1.5 rounded bg-subtle px-2 py-1.5 text-[10px]">
                    <div>
                      <span className="text-ink2">低吸 </span>
                      <b className="text-gold">{fmtPrice(slot.trig)}</b>
                      <span className="ml-1 text-ink2">({fmtPct(distTrig)})</span>
                    </div>
                    <div>
                      <span className="text-ink2">止损 </span>
                      <b className="text-down">{fmtPrice(slot.stop)}</b>
                      <span className="ml-1 text-ink2">({fmtPct(distStop)})</span>
                    </div>
                    <div className="text-right">
                      <span className="text-ink2">目标 </span>
                      <b className="text-optic">{fmtPrice(slot.target)}</b>
                      <span className="ml-1 text-ink2">≤{slot.planned_pct}%</span>
                    </div>
                  </div>
                  <div className="mt-2 flex items-center justify-between gap-2">
                    <span className="truncate text-[10.5px] text-ink2">{slot.note || "按计划耐心等回踩"}</span>
                    <div className="flex shrink-0 items-center gap-1">
                      <button
                        type="button"
                        onClick={() => openSettleModal(slot, livePx)}
                        className="flex items-center gap-1 rounded bg-optic/15 px-2 py-1 text-[10px] font-semibold text-optic hover:bg-optic/25"
                      >
                        <ArrowRightLeft className="h-3 w-3" />
                        转账本
                      </button>
                      <button
                        type="button"
                        onClick={() => handleClearSlot(slot.slot_idx)}
                        title="清空"
                        className="rounded border border-hairline p-1 text-ink2 hover:text-up"
                      >
                        <Trash2 className="h-3 w-3" />
                      </button>
                    </div>
                  </div>
                </>
              )}
            </div>
          );
        })}
      </div>

      {/* Settlement Dialog */}
      <Dialog.Root open={settleSlot !== null} onOpenChange={(open) => !open && setSettleSlot(null)}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-40 bg-black/65 backdrop-blur-sm" />
          <Dialog.Content className="fixed left-1/2 top-24 z-50 w-[92vw] max-w-md -translate-x-1/2 rounded-xl border border-hairline bg-panel p-5 shadow-2xl outline-none">
            <div className="flex items-center justify-between border-b border-hairline pb-3">
              <Dialog.Title className="flex items-center gap-2 text-sm font-bold text-ink1">
                <ShieldAlert className="h-4 w-4 text-optic" />
                结算转入交易账本
              </Dialog.Title>
              <Dialog.Close className="rounded p-1 text-ink2 hover:text-ink1">
                <X className="h-4 w-4" />
              </Dialog.Close>
            </div>
            {settleSlot && (
              <div className="mt-3 space-y-3 text-xs">
                <div className="subtle-card p-2.5">
                  <span className="font-bold text-ink1">{settleSlot.name}</span>{" "}
                  <span className="font-mono-num text-ink2">{settleSlot.symbol.split(".")[0]}</span>
                </div>
                <div className="grid grid-cols-2 gap-1.5">
                  <button
                    type="button"
                    onClick={() => setSettleMode("A_CORE_PULLBACK")}
                    className={`rounded-md border py-2 text-xs font-semibold ${
                      settleMode === "A_CORE_PULLBACK"
                        ? "border-up/60 bg-up/15 text-up"
                        : "border-hairline bg-subtle text-ink2"
                    }`}
                  >
                    A类 · 核心回踩低吸
                  </button>
                  <button
                    type="button"
                    onClick={() => setSettleMode("B_CHASE_LAGGARD")}
                    className={`rounded-md border py-2 text-xs font-semibold ${
                      settleMode === "B_CHASE_LAGGARD"
                        ? "border-down/60 bg-down/15 text-down"
                        : "border-hairline bg-subtle text-ink2"
                    }`}
                  >
                    B类 · 情绪追高后排
                  </button>
                </div>
                <div className="grid grid-cols-2 gap-2">
                  <input
                    type="number"
                    step="0.01"
                    value={entryPx}
                    onChange={(e) => setEntryPx(e.target.value)}
                    placeholder="买入价"
                    className="font-mono-num rounded border border-hairline bg-subtle px-2.5 py-1.5 text-xs text-ink1"
                  />
                  <input
                    type="number"
                    step="0.01"
                    value={exitPx}
                    onChange={(e) => setExitPx(e.target.value)}
                    placeholder="卖出价"
                    className="font-mono-num rounded border border-hairline bg-subtle px-2.5 py-1.5 text-xs text-ink1"
                  />
                </div>
                <input
                  value={settleNote}
                  onChange={(e) => setSettleNote(e.target.value)}
                  placeholder="操作备注"
                  className="w-full rounded border border-hairline bg-subtle px-2.5 py-1.5 text-xs text-ink1"
                />
                <button
                  type="button"
                  onClick={submitConvert}
                  className="w-full rounded-lg bg-optic py-2 text-xs font-semibold text-slate-950"
                >
                  确认结算并更新收益对比曲线
                </button>
              </div>
            )}
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}
