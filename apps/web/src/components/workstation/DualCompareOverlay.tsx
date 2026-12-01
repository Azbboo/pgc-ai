"use client";

import { useEffect, useMemo, useRef } from "react";
import { Flame, Scale } from "lucide-react";
import type { LiveTick, OpticTheme, UniversalKlineResponse } from "@/types/terminal";

interface Props {
  primary: UniversalKlineResponse | null;
  secondary: UniversalKlineResponse | null;
  primaryTick?: LiveTick;
  secondaryTick?: LiveTick;
  opticTheme: OpticTheme;
}

/**
 * Dual-Stock Normalized Intraday Relative-Strength Overlay (分时强弱同轴叠加曲线):
 * Plots Stock A (Red) vs Stock B (Sky Blue) on a shared 0%-origin percentage axis,
 * highlighting the live strength spread (剪刀差) so traders spot who ignited first and who is lagging.
 */
export function DualCompareOverlay({
  primary,
  secondary,
  primaryTick,
  secondaryTick,
  opticTheme,
}: Props) {
  const hostRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const hoverIdxRef = useRef<number | null>(null);

  const aligned = useMemo(() => {
    const aBars = primary?.intraday_bars ?? [];
    const bBars = secondary?.intraday_bars ?? [];
    if (aBars.length === 0 || bBars.length === 0) return [];
    const bMap = new Map(bBars.map((x) => [x.time, x]));
    const rows: Array<{ time: string; aPct: number; bPct: number }> = [];
    for (let i = 0; i < aBars.length; i++) {
      const a = aBars[i];
      const b = bMap.get(a.time) ?? bBars[Math.min(i, bBars.length - 1)];
      if (!b) continue;
      rows.push({
        time: a.time,
        aPct: Number.isFinite(a.pct) ? a.pct : 0,
        bPct: Number.isFinite(b.pct) ? b.pct : 0,
      });
    }
    if (rows.length > 0) {
      const last = rows[rows.length - 1];
      if (primaryTick && Number.isFinite(primaryTick.pct_chg)) last.aPct = primaryTick.pct_chg;
      if (secondaryTick && Number.isFinite(secondaryTick.pct_chg)) last.bPct = secondaryTick.pct_chg;
    }
    return rows;
  }, [primary, secondary, primaryTick, secondaryTick]);

  const latest = aligned.length > 0 ? aligned[aligned.length - 1] : null;
  const spread = latest ? latest.aPct - latest.bPct : 0;

  useEffect(() => {
    const host = hostRef.current;
    const canvas = canvasRef.current;
    if (!host || !canvas || aligned.length === 0) return;

    const padL = 44;
    const padR = 44;
    const padT = 18;
    const padB = 18;

    const paint = () => {
      const dpr = window.devicePixelRatio || 1;
      const w = host.clientWidth;
      const h = host.clientHeight;
      if (w <= 0 || h <= 0) return;
      canvas.width = Math.round(w * dpr);
      canvas.height = Math.round(h * dpr);
      const ctx = canvas.getContext("2d");
      if (!ctx) return;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      const isLight = opticTheme === "daylight";
      ctx.clearRect(0, 0, w, h);

      const plotW = Math.max(60, w - padL - padR);
      const plotH = Math.max(40, h - padT - padB);

      const maxAbs = Math.max(
        1.5,
        ...aligned.map((r) => Math.abs(r.aPct)),
        ...aligned.map((r) => Math.abs(r.bPct))
      );
      const span = maxAbs * 1.15;

      const xOf = (i: number) => padL + (i / Math.max(1, aligned.length - 1)) * plotW;
      const yOf = (pct: number) => padT + ((span - pct) / (2 * span)) * plotH;

      // Grid lines (+span, 0%, -span)
      ctx.font = "500 10px 'JetBrains Mono', monospace";
      [span, 0, -span].forEach((val, idx) => {
        const y = yOf(val);
        ctx.strokeStyle =
          idx === 1
            ? isLight
              ? "rgba(15,23,42,0.22)"
              : "rgba(148,163,184,0.26)"
            : isLight
            ? "rgba(15,23,42,0.06)"
            : "rgba(148,163,184,0.08)";
        ctx.setLineDash(idx === 1 ? [4, 4] : []);
        ctx.beginPath();
        ctx.moveTo(padL, y);
        ctx.lineTo(w - padR, y);
        ctx.stroke();
        ctx.setLineDash([]);

        ctx.fillStyle =
          val > 0.01 ? "#f23645" : val < -0.01 ? "#089981" : isLight ? "#64748b" : "#94a3b8";
        ctx.textAlign = "right";
        ctx.fillText(`${val > 0 ? "+" : ""}${val.toFixed(1)}%`, padL - 5, y + 3);
      });

      // Subtle spread fill between A and B
      ctx.beginPath();
      aligned.forEach((r, i) => {
        if (i === 0) ctx.moveTo(xOf(i), yOf(r.aPct));
        else ctx.lineTo(xOf(i), yOf(r.aPct));
      });
      for (let i = aligned.length - 1; i >= 0; i--) {
        ctx.lineTo(xOf(i), yOf(aligned[i].bPct));
      }
      ctx.closePath();
      ctx.fillStyle = spread >= 0 ? "rgba(242,54,69,0.09)" : "rgba(56,189,248,0.09)";
      ctx.fill();

      // Secondary B curve (Sky Blue)
      ctx.strokeStyle = "#38bdf8";
      ctx.lineWidth = 1.6;
      ctx.beginPath();
      aligned.forEach((r, i) => {
        if (i === 0) ctx.moveTo(xOf(i), yOf(r.bPct));
        else ctx.lineTo(xOf(i), yOf(r.bPct));
      });
      ctx.stroke();

      // Primary A curve (A-Share Red)
      ctx.strokeStyle = "#f23645";
      ctx.lineWidth = 2;
      ctx.beginPath();
      aligned.forEach((r, i) => {
        if (i === 0) ctx.moveTo(xOf(i), yOf(r.aPct));
        else ctx.lineTo(xOf(i), yOf(r.aPct));
      });
      ctx.stroke();

      // Time axis landmarks
      ctx.fillStyle = isLight ? "#64748b" : "#94a3b8";
      ctx.textAlign = "center";
      [0, Math.floor(aligned.length * 0.5), aligned.length - 1].forEach((idx) => {
        if (aligned[idx]) ctx.fillText(aligned[idx].time, xOf(idx), h - 4);
      });

      // Interactive Hover Crosshair + Spread HUD
      const hi = hoverIdxRef.current;
      if (hi !== null && aligned[hi]) {
        const pt = aligned[hi];
        const cx = xOf(hi);
        const ya = yOf(pt.aPct);
        const yb = yOf(pt.bPct);

        ctx.strokeStyle = isLight ? "rgba(15,23,42,0.35)" : "rgba(226,232,240,0.38)";
        ctx.lineWidth = 1;
        ctx.setLineDash([3, 3]);
        ctx.beginPath();
        ctx.moveTo(cx, padT);
        ctx.lineTo(cx, padT + plotH);
        ctx.stroke();
        ctx.setLineDash([]);

        // Dots
        ctx.fillStyle = "#f23645";
        ctx.beginPath();
        ctx.arc(cx, ya, 3.5, 0, Math.PI * 2);
        ctx.fill();

        ctx.fillStyle = "#38bdf8";
        ctx.beginPath();
        ctx.arc(cx, yb, 3.5, 0, Math.PI * 2);
        ctx.fill();

        const diff = pt.aPct - pt.bPct;
        const hud = `${pt.time}  主:${pt.aPct >= 0 ? "+" : ""}${pt.aPct.toFixed(2)}%  对:${pt.bPct >= 0 ? "+" : ""}${pt.bPct.toFixed(2)}%  差:${diff >= 0 ? "+" : ""}${diff.toFixed(2)}%`;
        ctx.font = "600 10.5px 'JetBrains Mono', monospace";
        const tw = ctx.measureText(hud).width + 14;
        const bx = Math.min(Math.max(padL + 4, cx - tw / 2), w - padR - tw - 4);
        ctx.fillStyle = isLight ? "rgba(255,255,255,0.92)" : "rgba(13,18,28,0.92)";
        ctx.strokeStyle = isLight ? "rgba(15,23,42,0.16)" : "rgba(148,163,184,0.28)";
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.roundRect(bx, 2, tw, 17, 5);
        ctx.fill();
        ctx.stroke();
        ctx.fillStyle = isLight ? "#0f172a" : "#f1f5f9";
        ctx.textAlign = "left";
        ctx.fillText(hud, bx + 7, 14);
      }
    };

    const onMove = (e: MouseEvent) => {
      const rect = canvas.getBoundingClientRect();
      const x = e.clientX - rect.left;
      const plotW = Math.max(60, rect.width - padL - padR);
      if (x < padL || x > rect.width - padR) {
        hoverIdxRef.current = null;
      } else {
        const ratio = (x - padL) / plotW;
        hoverIdxRef.current = Math.max(
          0,
          Math.min(aligned.length - 1, Math.round(ratio * (aligned.length - 1)))
        );
      }
      paint();
    };

    const onLeave = () => {
      hoverIdxRef.current = null;
      paint();
    };

    paint();
    const ro = new ResizeObserver(paint);
    ro.observe(host);
    canvas.addEventListener("mousemove", onMove);
    canvas.addEventListener("mouseleave", onLeave);
    return () => {
      ro.disconnect();
      canvas.removeEventListener("mousemove", onMove);
      canvas.removeEventListener("mouseleave", onLeave);
    };
  }, [aligned, opticTheme, spread]);

  const verdict =
    Math.abs(spread) < 0.4
      ? { label: "势均力敌 · 同步共振", cls: "border-gold/50 bg-gold/10 text-gold" }
      : spread > 0
      ? {
          label: `${primary?.name || "主焦"}领先 +${spread.toFixed(2)}% · 更具龙相`,
          cls: "border-up/50 bg-up/15 text-up",
        }
      : {
          label: `${secondary?.name || "对比股"}领跑 +${Math.abs(spread).toFixed(2)}% · 防弱势跟风`,
          cls: "border-optic/50 bg-optic/15 text-optic",
        };

  return (
    <div className="shrink-0 border-b border-hairline bg-panel/70 px-3 py-1.5">
      <div className="mb-1 flex flex-wrap items-center justify-between gap-2 text-[11px]">
        <div className="flex flex-wrap items-center gap-3">
          <span className="flex items-center gap-1 font-bold text-ink1">
            <Scale className="h-3.5 w-3.5 text-gold" />
            分时强弱同轴对比（谁先点火 · 谁是真龙）
          </span>
          <span className="flex items-center gap-1 text-up">
            <span className="h-2 w-2 rounded-full bg-up" />
            {primary?.name || "主焦股"}
            {latest && (
              <b className="font-mono-num">
                {latest.aPct >= 0 ? "+" : ""}
                {latest.aPct.toFixed(2)}%
              </b>
            )}
          </span>
          <span className="flex items-center gap-1 text-optic">
            <span className="h-2 w-2 rounded-full bg-optic" />
            {secondary?.name || "对比股"}
            {latest && (
              <b className="font-mono-num">
                {latest.bPct >= 0 ? "+" : ""}
                {latest.bPct.toFixed(2)}%
              </b>
            )}
          </span>
        </div>

        <span className={`font-mono-num flex items-center gap-1 rounded border px-2 py-0.5 text-[10.5px] font-semibold ${verdict.cls}`}>
          <Flame className="h-3 w-3" />
          {verdict.label}
        </span>
      </div>

      <div ref={hostRef} className="relative h-[108px] w-full">
        {aligned.length === 0 ? (
          <div className="flex h-full items-center justify-center text-[11px] text-ink2">
            正在对齐两只股票的分时强弱曲线...
          </div>
        ) : (
          <canvas ref={canvasRef} className="h-full w-full cursor-crosshair" />
        )}
      </div>
    </div>
  );
}
