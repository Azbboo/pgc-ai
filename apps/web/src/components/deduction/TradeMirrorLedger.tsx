"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { tradeTime } from "@/components/trade/journal";
import {
  CategoryScale,
  Chart,
  Legend,
  LinearScale,
  LineController,
  LineElement,
  PointElement,
  Tooltip,
} from "chart.js";
import { Plus, Scale, Trash2 } from "lucide-react";
import { editBook, type BookChange } from "@/lib/bookEdits";
import { fmtPct, fmtPrice, safeDiv } from "@/lib/formatters";
import { getThemeColors } from "@/lib/themeColors";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { useTerminalStore, useAuthStore } from "@/stores/useTerminalStore";
import type { TradeMirrorEntry } from "@/types/terminal";

Chart.register(CategoryScale, LinearScale, LineController, LineElement, PointElement, Tooltip, Legend);

/** Compact Behavioral Discipline Trade Ledger tailored for the Right Action Cockpit (Zero Native Selects). */
export function TradeMirrorLedger() {
  const hidden = useTerminalStore((s) => s.privacyMode);
  const tradeLogs = useTerminalStore((s) => s.tradeLogs);
  const accessToken = useAuthStore((s) => s.accessToken);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const openGuestAuthGate = useGuestAuthGate();

  const [symbol, setSymbol] = useState("");
  const [name, setName] = useState("");
  const [mode, setMode] = useState<"A_CORE_PULLBACK" | "B_CHASE_LAGGARD">("A_CORE_PULLBACK");
  const [entryPrice, setEntryPrice] = useState("");
  const [exitPrice, setExitPrice] = useState("");
  const [note, setNote] = useState("");

  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const chartRef = useRef<Pick<Chart, "destroy"> | null>(null);

  const analytics = useMemo(() => {
    const aLogs = tradeLogs.filter((l) => l.mode === "A_CORE_PULLBACK");
    const bLogs = tradeLogs.filter((l) => l.mode === "B_CHASE_LAGGARD");

    const summarize = (arr: TradeMirrorEntry[]) => {
      if (arr.length === 0) return { count: 0, winRate: 0, cum: 0 };
      const wins = arr.filter((x) => x.pnl_pct > 0).length;
      let eq = 1;
      for (const x of arr) eq *= Math.max(0.05, 1 + x.pnl_pct / 100);
      return {
        count: arr.length,
        winRate: Number((safeDiv(wins, arr.length, 0) * 100).toFixed(1)),
        cum: Number(((eq - 1) * 100).toFixed(2)),
      };
    };

    const ordered = [...tradeLogs].sort((a, b) => a.trade_date.localeCompare(b.trade_date));
    const labels = ["基准"];
    const curveA = [0];
    const curveB = [0];
    let eqA = 1;
    let eqB = 1;
    for (const item of ordered) {
      if (item.mode === "A_CORE_PULLBACK") eqA *= Math.max(0.05, 1 + item.pnl_pct / 100);
      else eqB *= Math.max(0.05, 1 + item.pnl_pct / 100);
      labels.push(`${item.trade_date.slice(5)}`);
      curveA.push(Number(((eqA - 1) * 100).toFixed(2)));
      curveB.push(Number(((eqB - 1) * 100).toFixed(2)));
    }
    return { a: summarize(aLogs), b: summarize(bLogs), labels, curveA, curveB };
  }, [tradeLogs]);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || hidden) return;
    chartRef.current?.destroy();
    const pal = getThemeColors(opticTheme, colorScheme);
    const gridColor = pal.grid;
    const textColor = pal.axisText;

    const chart = new Chart(canvas, {
      type: "line",
      data: {
        labels: analytics.labels,
        datasets: [
          {
            label: "A类·核心低吸(%)",
            data: analytics.curveA,
            borderColor: pal.up,
            backgroundColor: pal.upRgba(0.12),
            borderWidth: 2,
            tension: 0.25,
            pointRadius: 2.5,
          },
          {
            label: "B类·追高后排(%)",
            data: analytics.curveB,
            borderColor: pal.down,
            backgroundColor: pal.downRgba(0.12),
            borderWidth: 2,
            borderDash: [4, 3],
            tension: 0.25,
            pointRadius: 2.5,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        interaction: { mode: "index", intersect: false },
        plugins: {
          legend: { labels: { color: textColor, boxWidth: 10, font: { size: 10 } } },
        },
        scales: {
          x: {
            grid: { display: false },
            ticks: { color: textColor, font: { size: 9.5, family: "'JetBrains Mono', monospace" } },
          },
          y: {
            grid: { color: gridColor },
            ticks: {
              color: textColor,
              font: { size: 9.5, family: "'JetBrains Mono', monospace" },
              callback: (v) => `${v}%`,
            },
          },
        },
      },
    });
    chartRef.current = chart;
    return () => {
      chart.destroy();
      chartRef.current = null;
    };
  }, [analytics, opticTheme, colorScheme, hidden]);

  const [saving, setSaving] = useState(false);
  const persistLogs = async (
    change: Extract<BookChange, { kind: "add_log" | "remove_log" }>
  ): Promise<boolean> => {
    if (!accessToken) {
      openGuestAuthGate("登录后可保存个人交割日志");
      return false;
    }
    if (saving) return false;
    setSaving(true);
    try {
      return await editBook(accessToken, change);
    } catch (err) {
      if (useAuthStore.getState().accessToken === accessToken)
        pushToast({
          title: "保存交割日志失败",
          description: err instanceof Error ? err.message : undefined,
          tone: "danger",
        });
      return false;
    } finally {
      setSaving(false);
    }
  };

  const handleAdd = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!accessToken) {
      openGuestAuthGate("登录后可录入并保存个人交割纠偏账本");
      return;
    }
    if (!symbol.trim()) {
      pushToast({ title: "请输入股票代码（如 600410.SH）", tone: "warn" });
      return;
    }
    const en = Number(entryPrice);
    const ex = Number(exitPrice);
    if (!Number.isFinite(en) || !Number.isFinite(ex) || en <= 0 || ex <= 0) {
      pushToast({ title: "请输入有效的买卖价格", tone: "warn" });
      return;
    }
    const pnl = Number((safeDiv(ex - en, en, 0) * 100).toFixed(2));
    const entry: TradeMirrorEntry = {
      id: `log-${Date.now().toString(36)}`,
      trade_date: tradeTime().slice(0, 10),
      symbol: symbol.trim().toUpperCase(),
      name: name.trim() || symbol.trim().toUpperCase(),
      mode,
      entry_price: Number(en.toFixed(2)),
      exit_price: Number(ex.toFixed(2)),
      pnl_pct: pnl,
      note: note.trim() || (mode === "A_CORE_PULLBACK" ? "击球带回踩低吸" : "情绪高潮追买后排"),
    };
    const ok = await persistLogs({ kind: "add_log", entry });
    if (ok) {
      setSymbol("");
      setName("");
      setEntryPrice("");
      setExitPrice("");
      setNote("");
      pushToast({ title: "已录入交割记录并重算净值剪刀差", tone: "success" });
    }
  };

  const handleDelete = async (id: string) => {
    const ok = await persistLogs({ kind: "remove_log", id });
    if (ok) {
      pushToast({ title: "已删除该条交割记录", tone: "info" });
    }
  };

  if (hidden) return <p className="p-3 text-xs text-ink2">已隐藏行为复盘</p>;
  return (
    <div className="space-y-3 text-xs">
      <div>
        <div className="flex items-center gap-1.5 font-bold text-ink1">
          <Scale className="h-3.5 w-3.5 text-up" />
          交易纠偏账本 · 两类行为对比
        </div>
        <p className="mt-2 leading-5 text-ink2">
          按两类样本分别复利计算，仅用于行为复盘。查看实际成交与盈亏，请到
          <Link href="/trade" className="text-optic">
            我的交易
          </Link>
          。
        </p>
        <div className="mt-2 grid grid-cols-2 gap-1.5 text-[11px]">
          <div className="rounded-[5px] border border-up/40 bg-up/10 px-2.5 py-1.5">
            <div className="text-[10px] text-ink2">A类 · 核心低吸</div>
            <div className="font-mono-num font-bold text-up">
              胜率 {analytics.a.winRate}% · {fmtPct(analytics.a.cum)}
            </div>
          </div>
          <div className="rounded-[5px] border border-down/40 bg-down/10 px-2.5 py-1.5">
            <div className="text-[10px] text-ink2">B类 · 追高后排</div>
            <div className="font-mono-num font-bold text-down">
              胜率 {analytics.b.winRate}% · {fmtPct(analytics.b.cum)}
            </div>
          </div>
        </div>
      </div>

      {/* Compact Scissor Equity Chart */}
      <div className="panel-card rounded-[var(--desk-round)] p-2.5">
        <div className="h-36 w-full">
          <canvas ref={canvasRef} />
        </div>
      </div>

      {/* Quick Entry Form (Segmented A/B buttons, Zero Native Select) */}
      <form onSubmit={handleAdd} className="space-y-2 panel-card rounded-[var(--desk-round)] p-2.5">
        <div className="font-semibold text-ink1">录入新交割记录</div>
        <div className="grid grid-cols-2 gap-1.5">
          <button
            type="button"
            onClick={() => setMode("A_CORE_PULLBACK")}
            className={`rounded-[5px] border py-1.5 text-[11px] font-semibold transition-colors ${
              mode === "A_CORE_PULLBACK"
                ? "border-up/60 bg-up/15 text-up"
                : "border-hairline bg-subtle text-ink2"
            }`}
          >
            A类 · 主线回踩低吸
          </button>
          <button
            type="button"
            onClick={() => setMode("B_CHASE_LAGGARD")}
            className={`rounded-[5px] border py-1.5 text-[11px] font-semibold transition-colors ${
              mode === "B_CHASE_LAGGARD"
                ? "border-down/60 bg-down/15 text-down"
                : "border-hairline bg-subtle text-ink2"
            }`}
          >
            B类 · 高潮追后排
          </button>
        </div>
        <div className="grid grid-cols-2 gap-1.5">
          <input
            value={symbol}
            onChange={(e) => setSymbol(e.target.value)}
            placeholder="代码 600410.SH"
            className="font-mono-num rounded border border-hairline bg-subtle px-2 py-1 text-xs text-ink1 outline-none focus:border-optic"
          />
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="简称 华胜天成"
            className="rounded border border-hairline bg-subtle px-2 py-1 text-xs text-ink1 outline-none focus:border-optic"
          />
        </div>
        <div className="grid grid-cols-2 gap-1.5">
          <input
            type="number"
            step="0.01"
            value={entryPrice}
            onChange={(e) => setEntryPrice(e.target.value)}
            placeholder="买入价"
            className="font-mono-num rounded border border-hairline bg-subtle px-2 py-1 text-xs text-ink1 outline-none focus:border-optic"
          />
          <input
            type="number"
            step="0.01"
            value={exitPrice}
            onChange={(e) => setExitPrice(e.target.value)}
            placeholder="卖出价"
            className="font-mono-num rounded border border-hairline bg-subtle px-2 py-1 text-xs text-ink1 outline-none focus:border-optic"
          />
        </div>
        <input
          value={note}
          onChange={(e) => setNote(e.target.value)}
          placeholder="复盘归因（如：缩量回踩5日线低吸）"
          className="w-full rounded border border-hairline bg-subtle px-2 py-1 text-xs text-ink1 outline-none focus:border-optic"
        />
        <button
          type="submit"
          disabled={saving}
          className="flex w-full items-center justify-center gap-1 rounded-[5px] bg-optic py-1.5 text-xs font-semibold text-[var(--control-ink)] hover:opacity-90"
        >
          <Plus className="h-3.5 w-3.5" />
          写入账本并刷新剪刀差
        </button>
      </form>

      {/* Compact Delivery History List */}
      <div className="space-y-1.5">
        {tradeLogs.length === 0 ? (
          <div className="rounded-[var(--desk-round)] border border-dashed border-hairline py-6 text-center text-[11px] text-ink2">
            暂无交割记录 — 登录后可自动加载或录入交割单
          </div>
        ) : (
          [...tradeLogs].reverse().map((log) => (
            <div key={log.id} className="flex items-center justify-between gap-2 panel-card rounded-[var(--desk-round)] px-2.5 py-2">
              <div className="min-w-0">
                <div className="flex items-center gap-1.5">
                  <span
                    className={`rounded px-1 py-0.5 text-[9.5px] font-bold ${
                      log.mode === "A_CORE_PULLBACK" ? "bg-up/15 text-up" : "bg-down/15 text-down"
                    }`}
                  >
                    {log.mode === "A_CORE_PULLBACK" ? "A低吸" : "B追高"}
                  </span>
                  <span className="font-semibold text-ink1">{log.name}</span>
                  <span className="font-mono-num text-[10px] text-ink2">{log.trade_date.slice(5)}</span>
                </div>
                <div className="mt-0.5 truncate text-[10px] text-ink2">
                  <span className="font-mono-num mr-1.5">
                    {fmtPrice(log.entry_price)}➔{fmtPrice(log.exit_price)}
                  </span>
                  {log.note}
                </div>
              </div>
              <div className="flex shrink-0 items-center gap-1.5">
                <span className={`font-mono-num font-bold ${log.pnl_pct >= 0 ? "text-up" : "text-down"}`}>
                  {fmtPct(log.pnl_pct)}
                </span>
                <button
                  type="button"
                  onClick={() => handleDelete(log.id)}
                  title="删除"
                  className="rounded p-1 text-ink2 hover:text-up"
                >
                  <Trash2 className="h-3 w-3" />
                </button>
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
