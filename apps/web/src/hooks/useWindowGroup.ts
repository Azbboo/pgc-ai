"use client";

import { validTicker } from "@/lib/routes";
import { focusChart } from "@/stores/compareSymbols";
import { useEffect } from "react";
import { useAuthStore, useTerminalStore, type TerminalStore } from "@/stores/useTerminalStore";

export const groupNames = { off: "独立", amber: "金组", sky: "蓝组", violet: "紫组" };
type Group = TerminalStore["windowGroup"];
type Market = TerminalStore["marketMode"];

export function readGroupValue(x: unknown): Group {
  return x === "amber" || x === "sky" || x === "violet" ? x : "off";
}

export function canFollow(s: TerminalStore) {
  if (
    s.hideSymbols ||
    s.quickViewSymbol ||
    s.commandPaletteOpen ||
    s.pickMode ||
    s.lockedCopilotSymbol ||
    s.notificationDrawerOpen ||
    s.settingsModalOpen ||
    s.drillModalOpen ||
    s.stockContextMenu
  )
    return false;
  if (s.marketMode === "US") return s.activeView === "us_options" || s.activeView === "us_stocks";
  return s.activeView === "watch" && s.watchPanel === "chart" && s.dayIdx >= 0;
}

function chosen(s: TerminalStore) {
  return s.marketMode === "US" ? s.usSelectedSymbol : s.activeSymbol;
}

function receive(symbol: string) {
  const s = useTerminalStore.getState();
  if (s.marketMode === "US") s.setUsSelectedSymbol(symbol);
  else {
    useTerminalStore.setState({
      ...focusChart(s, symbol),
      activeSymbol: symbol,
      pickMode: null,
      chartPlan: null,
      chartAlertVersion: null,
      mainline: null,
    });
  }
  useTerminalStore.setState({ waitingSymbol: null });
}

export function followPending() {
  const s = useTerminalStore.getState();
  if (s.waitingSymbol && validTicker(s.waitingSymbol, s.marketMode) && canFollow(s)) receive(s.waitingSymbol);
}

export function useWindowGroup(market: Market) {
  const group = useTerminalStore((s) => s.windowGroup);
  const hidden = useTerminalStore((s) => s.hideSymbols);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  useEffect(() => {
    if (!owner) {
      useTerminalStore.setState({ windowGroup: "off", waitingSymbol: null });
      return;
    }
    const key = "pgc-group:" + market + ":" + owner;
    let joined: Group = "off";
    try {
      joined = readGroupValue(sessionStorage.getItem(key));
    } catch {}
    useTerminalStore.setState({ windowGroup: joined, waitingSymbol: null });
    return useTerminalStore.subscribe((s, p) => {
      if (s.windowGroup !== p.windowGroup && useAuthStore.getState().authUser?.user_id === owner) {
        try {
          sessionStorage.setItem(key, s.windowGroup);
        } catch {}
      }
    });
  }, [owner, market]);

  useEffect(() => {
    if (
      !owner ||
      hidden ||
      group === "off" ||
      !("BroadcastChannel" in window) ||
      group !== useTerminalStore.getState().windowGroup
    )
      return;
    let channel: BroadcastChannel;
    try {
      channel = new BroadcastChannel(["pgc-quotes", owner, market, group].join(":"));
    } catch {
      useTerminalStore.setState({ windowGroup: "off" });
      useTerminalStore.getState().pushToast({ title: "浏览器不支持窗口联动", tone: "info" });
      return;
    }
    let handling = false;
    const active = (s: TerminalStore) =>
      s.windowGroup === group &&
      s.marketMode === market &&
      !s.hideSymbols &&
      owner === useAuthStore.getState().authUser?.user_id;
    const release = useTerminalStore.subscribe((s, p) => {
      if (handling || !active(s) || !active(p) || chosen(s) === chosen(p)) return;
      if (s.waitingSymbol) useTerminalStore.setState({ waitingSymbol: null });
      if (canFollow(s) && validTicker(chosen(s), market)) channel.postMessage(chosen(s));
    });
    channel.onmessage = ({ data }) => {
      const s = useTerminalStore.getState();
      if (!active(s) || !validTicker(data, market)) return;
      if (data === chosen(s)) {
        if (s.waitingSymbol) useTerminalStore.setState({ waitingSymbol: null });
        return;
      }
      if (
        !canFollow(s) ||
        document.querySelector('[role="dialog"],[role="alertdialog"]') ||
        document.activeElement?.closest('textarea,input,select,[contenteditable="true"]')
      ) {
        useTerminalStore.setState({ waitingSymbol: data });
        return;
      }
      handling = true;
      try {
        receive(data);
      } finally {
        handling = false;
      }
    };
    return () => {
      release();
      channel.close();
    };
  }, [group, owner, market, hidden]);
}
