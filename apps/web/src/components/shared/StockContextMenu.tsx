"use client";

import { useEffect, useRef } from "react";
import {
  ArrowUpRight,
  Columns2,
  FolderPlus,
  Grid2x2,
  History,
  LineChart,
  Plus,
  Sparkles,
  Star,
} from "lucide-react";
import { api } from "@/lib/api";
import { persistSopPicks } from "@/lib/sopSync";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { useTerminalStore, useAuthStore } from "@/stores/useTerminalStore";

/**
 * Global Floating Stock Right-Click Context Menu:
 * Triggered by right-clicking any stock card/row across all 5 views.
 * Offers 1-click access to Quick-View, Full Watch, Dual Compare, Quad Monitor, Watchlist, Tomorrow Plan, Research Pool, and AI Copilot.
 */
export function StockContextMenu() {
  const ctx = useTerminalStore((s) => s.stockContextMenu);
  const close = useTerminalStore((s) => s.closeStockContextMenu);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const openFullWatch = useTerminalStore((s) => s.openFullWatch);
  const openDualCompare = useTerminalStore((s) => s.openDualCompare);
  const loadIntoQuad = useTerminalStore((s) => s.loadIntoQuad);
  const openDrillModal = useTerminalStore((s) => s.openDrillModal);
  const watchlistItems = useTerminalStore((s) => s.watchlistItems);
  const setWatchlist = useTerminalStore((s) => s.setWatchlist);
  const setResearchPool = useTerminalStore((s) => s.setResearchPool);
  const sopPicks = useTerminalStore((s) => s.sopPicks);
  const accessToken = useAuthStore((s) => s.accessToken);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const openGuestAuthGate = useGuestAuthGate();

  const menuRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!ctx) return;
    const onDown = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        close();
      }
    };
    const onScroll = () => close();
    window.addEventListener("mousedown", onDown);
    window.addEventListener("scroll", onScroll, true);
    return () => {
      window.removeEventListener("mousedown", onDown);
      window.removeEventListener("scroll", onScroll, true);
    };
  }, [ctx, close]);

  if (!ctx) return null;

  const sym = ctx.symbol.toUpperCase();
  const matchedWatch = watchlistItems.find((w) => w.symbol === sym);
  const name = ctx.name || matchedWatch?.name || sym.split(".")[0];
  const inWatch = Boolean(matchedWatch);
  const inPlan = sopPicks.includes(sym);

  // Clamp inside viewport cleanly
  const vw = typeof window !== "undefined" ? window.innerWidth : 1280;
  const vh = typeof window !== "undefined" ? window.innerHeight : 800;
  const menuW = 224;
  const menuH = 315;
  const left = Math.max(8, Math.min(ctx.x, vw - menuW - 8));
  const top = Math.max(8, Math.min(ctx.y, vh - menuH - 8));

  const handleToggleWatch = async () => {
    close();
    if (!accessToken) {
      openGuestAuthGate("登录后可同步和管理你的专属自选股");
      return;
    }
    try {
      const res = inWatch
        ? await api.removeWatchlist(accessToken, sym)
        : await api.addWatchlist(accessToken, sym, "主线核心");
      setWatchlist(res.groups, res.items);
      pushToast({
        title: inWatch ? `已移出自选：${name}` : `已加入自选：${name}`,
        tone: "success",
      });
    } catch (err) {
      pushToast({ title: "自选操作失败", description: String(err), tone: "danger" });
    }
  };

  const handleTogglePlan = async () => {
    close();
    if (!accessToken) {
      openGuestAuthGate("登录后可保存并同步《明日博弈计划》观察标的");
      return;
    }
    if (inPlan) {
      await persistSopPicks(
        accessToken,
        sopPicks.filter((s) => s !== sym)
      );
      pushToast({ title: `已从明日计划移出：${name}`, tone: "info" });
    } else {
      await persistSopPicks(accessToken, [...sopPicks, sym]);
      pushToast({ title: `已加入并保存《明日博弈计划》：${name}`, tone: "success" });
    }
  };

  const handleAddPool = async () => {
    close();
    if (!accessToken) {
      openGuestAuthGate("登录后可将标的加入研选作战池并自动测算低吸与止损位");
      return;
    }
    try {
      const pool = await api.addResearchPool(accessToken, [sym], "右键加入作战");
      setResearchPool(pool);
      pushToast({ title: `已加入研选作战池并完成量化风控评级：${name}`, tone: "success" });
    } catch (err) {
      pushToast({ title: "入池失败", description: String(err), tone: "danger" });
    }
  };

  return (
    <div
      ref={menuRef}
      style={{ left, top, width: menuW }}
      onContextMenu={(e) => e.preventDefault()}
      className="glass-surface pgc-pop-in fixed z-[70] overflow-hidden rounded-xl border border-line-strong py-1.5 text-xs shadow-2xl"
    >
      {/* Header */}
      <div className="flex items-center justify-between border-b border-hairline px-3 py-1.5">
        <span className="truncate font-bold text-ink1">{name}</span>
        <span className="font-mono-num shrink-0 text-[10.5px] text-ink2">{sym}</span>
      </div>

      {/* Group 1: Viewing & Multi-Screen */}
      <div className="py-1">
        <button
          type="button"
          onClick={() => {
            close();
            selectStock(sym, true);
          }}
          className="flex w-full items-center gap-2 px-3 py-1.5 text-left text-ink1 hover:bg-optic/15 hover:text-optic"
        >
          <LineChart className="h-3.5 w-3.5 text-optic" />
          原位查看 K 线与筹码
        </button>
        <button
          type="button"
          onClick={() => openFullWatch(sym, { layoutMode: "single" })}
          className="flex w-full items-center gap-2 px-3 py-1.5 text-left text-ink1 hover:bg-optic/15 hover:text-optic"
        >
          <ArrowUpRight className="h-3.5 w-3.5 text-optic" />
          进入全屏实盘盯盘
        </button>
        <button
          type="button"
          onClick={() => {
            openDualCompare(sym);
            pushToast({ title: `已开启双图强弱对比：加入 ${name}`, tone: "info" });
          }}
          className="flex w-full items-center gap-2 px-3 py-1.5 text-left text-ink1 hover:bg-gold/15 hover:text-gold"
        >
          <Columns2 className="h-3.5 w-3.5 text-gold" />
          设为双图强弱对比股
        </button>
        <button
          type="button"
          onClick={() => {
            loadIntoQuad(sym, undefined, true);
            pushToast({ title: `已装入四宫格盯龙台：${name}`, tone: "success" });
          }}
          className="flex w-full items-center gap-2 px-3 py-1.5 text-left text-ink1 hover:bg-gold/15 hover:text-gold"
        >
          <Grid2x2 className="h-3.5 w-3.5 text-gold" />
          装入四宫格盯龙台
        </button>
        <button
          type="button"
          onClick={() => openDrillModal({ symbol: sym, mode: "target" })}
          className="flex w-full items-center gap-2 px-3 py-1.5 text-left text-ink1 hover:bg-purpleWarn/15 hover:text-purpleWarn"
        >
          <History className="h-3.5 w-3.5 text-purpleWarn" />
          用此股开启时光机练盘
        </button>
      </div>

      {/* Group 2: Actions & AI */}
      <div className="border-t border-hairline py-1">
        <button
          type="button"
          onClick={handleToggleWatch}
          className="flex w-full items-center gap-2 px-3 py-1.5 text-left text-ink1 hover:bg-subtle"
        >
          <Star className={`h-3.5 w-3.5 ${inWatch ? "fill-gold text-gold" : "text-gold"}`} />
          {inWatch ? "移出我的自选" : "加入我的自选"}
        </button>
        <button
          type="button"
          onClick={handleTogglePlan}
          className="flex w-full items-center gap-2 px-3 py-1.5 text-left text-ink1 hover:bg-subtle"
        >
          <Plus className="h-3.5 w-3.5 text-up" />
          {inPlan ? "从明日计划移出" : "加入明日博弈计划"}
        </button>
        <button
          type="button"
          onClick={handleAddPool}
          className="flex w-full items-center gap-2 px-3 py-1.5 text-left text-ink1 hover:bg-subtle"
        >
          <FolderPlus className="h-3.5 w-3.5 text-optic" />
          加入研究池并量化风控评级
        </button>
        <button
          type="button"
          onClick={() =>
            openFullWatch(sym, {
              rightTab: "copilot",
              question: `请以游资短线视角，结合 ${name}(${sym}) 当前K线形态、龙虎榜席位与板块地位，给出明日强弱分界与低吸止损策略。`,
            })
          }
          className="flex w-full items-center gap-2 px-3 py-1.5 text-left font-medium text-up hover:bg-up/10"
        >
          <Sparkles className="h-3.5 w-3.5 text-up" />
          问 AI 副驾驶深度诊股
        </button>
      </div>
    </div>
  );
}
