"use client";

import { useRef, useState } from "react";
import { api } from "@/lib/api";
import { fmtPrice } from "@/lib/formatters";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { positivePrice } from "./tacticalModel";

export function useTacticalAlerts(symbol: string, name: string) {
  const [alertBusy, setBusy] = useState(false);
  const [alertDone, setDone] = useState<{ entry: number; stop: number } | null>(null);
  const pending = useRef(false);

  async function onSetAlerts(entry: number, stop: number) {
    const desk = useTerminalStore.getState();
    const { accessToken: token, generation } = useAuthStore.getState();
    if (pending.current || desk.activeSymbol !== symbol || desk.privacyMode || desk.hideSymbols || desk.hideResearch)
      return;
    if (!positivePrice(stop) || !positivePrice(entry) || stop >= entry || entry > 999999) return;
    if (!token) return desk.openGuestAuthGate("登录后可一键挂入场与防守双价提醒");
    pending.current = true;
    setBusy(true);
    const active = () => useAuthStore.getState().generation === generation;
    try {
      const { rules, created } = await api.savePricePair(token, { symbol, name, source: "sandbox", entry, stop });
      if (!active()) return;
      const current = useTerminalStore.getState();
      current.setMonitorRules(rules);
      setDone({ entry, stop });
      if (!current.privacyMode) current.pushToast({
        title: name + (created ? " · 已挂双价提醒" : " · 提醒已存在"),
        description: "入场 " + fmtPrice(entry) + " · 防守 " + fmtPrice(stop),
        tone: "success",
      });
    } catch {
      if (active()) desk.pushToast({ title: "双价提醒未保存，请稍后重试", tone: "danger" });
    } finally {
      pending.current = false;
      setBusy(false);
    }
  }

  return { alertBusy, alertDone, onSetAlerts };
}
