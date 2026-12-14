"use client";

import { useEffect, useRef } from "react";
import { getThemeColors } from "@/lib/themeColors";
import type { ColorScheme, IntradayBarPoint, LiveTick, OpticTheme } from "@/types/terminal";

interface ProIntradayCanvasProps {
  hostRef: React.RefObject<HTMLDivElement | null>;
  intradayBars: IntradayBarPoint[];
  prevClose: number;
  opticTheme: OpticTheme;
  colorScheme: ColorScheme;
  liveTick?: LiveTick;
  compact?: boolean;
}

/** High-DPI Intraday 分时 + 均价黄线 + 悬停十字光标 Canvas */
export function ProIntradayCanvas({
  hostRef,
  intradayBars,
  prevClose,
  opticTheme,
  colorScheme,
  liveTick,
  compact = false,
}: ProIntradayCanvasProps) {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const hoverIdxRef = useRef<number | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    const host = hostRef.current;
    if (!canvas || !host || intradayBars.length === 0) return;

    const effective =
      liveTick && !liveTick.is_snapshot && liveTick.vwap != null && liveTick.vwap>0 && liveTick.pct_chg!=null && intradayBars.length > 0
        ? [
            ...intradayBars.slice(0, -1),
            {
              ...intradayBars[intradayBars.length - 1],
              price: liveTick.price,
              vwap: liveTick.vwap,
              pct: liveTick.pct_chg,
            },
          ]
        : intradayBars;

    const padL = compact ? 44 : 56;
    const padR = compact ? 46 : 56;
    const padT = compact ? 16 : 20;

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

      const pal = getThemeColors(opticTheme, colorScheme);
      ctx.fillStyle = pal.chartBg;
      ctx.fillRect(0, 0, w, h);

      const priceH = Math.round(h * (compact ? 0.68 : 0.72));
      const volTop = padT + priceH + (compact ? 10 : 14);
      const volH = Math.max(24, h - volTop - 22);
      const plotW = Math.max(60, w - padL - padR);

      const base = prevClose > 0 ? prevClose : effective[0].price;
      const maxDev = Math.max(
        0.02,
        ...effective.map((b) => Math.abs(b.price - base) / Math.max(base, 0.01)),
        ...effective.map((b) => Math.abs(b.vwap - base) / Math.max(base, 0.01))
      );
      const span = maxDev * 1.15;

      const yOf = (px: number) => {
        const dev = (px - base) / Math.max(base, 0.01);
        return padT + ((span - dev) / (2 * span)) * priceH;
      };
      const xOf = (i: number) => padL + (i / Math.max(1, effective.length - 1)) * plotW;

      ctx.font = compact
        ? "500 9.5px 'JetBrains Mono', monospace"
        : "500 11px 'JetBrains Mono', monospace";
      for (let step = 0; step <= 4; step++) {
        const frac = step / 4;
        const y = padT + frac * priceH;
        const pctVal = (span - frac * 2 * span) * 100;
        const pxVal = base * (1 + pctVal / 100);

        ctx.strokeStyle = step === 2 ? pal.zeroLine : pal.grid;
        ctx.setLineDash(step === 2 ? [4, 4] : []);
        ctx.beginPath();
        ctx.moveTo(padL, y);
        ctx.lineTo(w - padR, y);
        ctx.stroke();
        ctx.setLineDash([]);

        const col =
          pctVal > 0.01 ? pal.up : pctVal < -0.01 ? pal.down : pal.axisText;

        ctx.fillStyle = col;
        ctx.textAlign = "right";
        ctx.fillText(pxVal.toFixed(2), padL - 5, y + 3.5);
        ctx.textAlign = "left";
        ctx.fillText(`${pctVal > 0 ? "+" : ""}${pctVal.toFixed(1)}%`, w - padR + 5, y + 3.5);
      }

      const grad = ctx.createLinearGradient(0, padT, 0, padT + priceH);
      grad.addColorStop(0, pal.opticRgba(0.16));
      grad.addColorStop(1, pal.opticRgba(0.0));
      ctx.fillStyle = grad;
      ctx.beginPath();
      effective.forEach((b, i) => {
        const x = xOf(i);
        const y = yOf(b.price);
        if (i === 0) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.lineTo(xOf(effective.length - 1), padT + priceH);
      ctx.lineTo(xOf(0), padT + priceH);
      ctx.closePath();
      ctx.fill();

      const maxVol = Math.max(1, ...effective.map((b) => b.volRatio ?? 0));
      const bw = Math.max(2, plotW / Math.max(1, effective.length) - 2.5);
      effective.forEach((b, i) => {
        const prevP = i > 0 ? effective[i - 1].price : base;
        const bh = ((b.volRatio ?? 0) / maxVol) * volH;
        const isHovered = hoverIdxRef.current === i;
        ctx.fillStyle =
          b.price >= prevP
            ? pal.upRgba(isHovered ? 0.95 : 0.62)
            : pal.downRgba(isHovered ? 0.95 : 0.62);
        ctx.fillRect(xOf(i) - bw / 2, volTop + (volH - bh), bw, bh);
      });

      ctx.strokeStyle = pal.gold;
      ctx.lineWidth = compact ? 1.3 : 1.6;
      ctx.beginPath();
      effective.forEach((b, i) => {
        if (i === 0) ctx.moveTo(xOf(i), yOf(b.vwap));
        else ctx.lineTo(xOf(i), yOf(b.vwap));
      });
      ctx.stroke();

      ctx.strokeStyle = pal.optic;
      ctx.lineWidth = compact ? 1.6 : 2;
      ctx.beginPath();
      effective.forEach((b, i) => {
        if (i === 0) ctx.moveTo(xOf(i), yOf(b.price));
        else ctx.lineTo(xOf(i), yOf(b.price));
      });
      ctx.stroke();

      ctx.fillStyle = pal.axisText;
      ctx.textAlign = "center";
      const timePts = compact
        ? [0, Math.floor(effective.length * 0.5), effective.length - 1]
        : [
            0,
            Math.floor(effective.length * 0.25),
            Math.floor(effective.length * 0.5),
            Math.floor(effective.length * 0.75),
            effective.length - 1,
          ];
      timePts.forEach((idx) => {
        if (effective[idx]) ctx.fillText(effective[idx].time, xOf(idx), h - 6);
      });

      const hi = hoverIdxRef.current;
      if (hi !== null && effective[hi]) {
        const pt = effective[hi];
        const cx = xOf(hi);
        const cy = yOf(pt.price);
        const vy = yOf(pt.vwap);
        const pct = ((pt.price - base) / Math.max(base, 0.01)) * 100;

        ctx.strokeStyle = pal.crosshair;
        ctx.lineWidth = 1;
        ctx.setLineDash([3, 3]);
        ctx.beginPath();
        ctx.moveTo(cx, padT);
        ctx.lineTo(cx, volTop + volH);
        ctx.moveTo(padL, cy);
        ctx.lineTo(w - padR, cy);
        ctx.stroke();
        ctx.setLineDash([]);

        ctx.fillStyle = pal.opticRgba(0.28);
        ctx.beginPath();
        ctx.arc(cx, cy, 7, 0, Math.PI * 2);
        ctx.fill();
        ctx.fillStyle = pal.optic;
        ctx.beginPath();
        ctx.arc(cx, cy, 3.2, 0, Math.PI * 2);
        ctx.fill();

        ctx.fillStyle = pal.gold;
        ctx.beginPath();
        ctx.arc(cx, vy, 2.8, 0, Math.PI * 2);
        ctx.fill();

        const pillColor = pct >= 0 ? pal.up : pal.down;
        ctx.fillStyle = pillColor;
        ctx.fillRect(2, cy - 8, padL - 4, 16);
        ctx.fillRect(w - padR + 2, cy - 8, padR - 4, 16);
        ctx.fillStyle = "#ffffff";
        ctx.font = "600 9.5px 'JetBrains Mono', monospace";
        ctx.textAlign = "right";
        ctx.fillText(pt.price.toFixed(2), padL - 5, cy + 3);
        ctx.textAlign = "left";
        ctx.fillText(`${pct >= 0 ? "+" : ""}${pct.toFixed(2)}%`, w - padR + 5, cy + 3);

        const aboveAvg = pt.price >= pt.vwap ? "均线上" : "均线下";
        const hudText = compact
          ? `${pt.time}  ${pt.price.toFixed(2)} (${pct >= 0 ? "+" : ""}${pct.toFixed(2)}%)  均${pt.vwap.toFixed(2)}`
          : `${pt.time}  现价 ${pt.price.toFixed(2)} (${pct >= 0 ? "+" : ""}${pct.toFixed(2)}%)  均价 ${pt.vwap.toFixed(2)} (${aboveAvg})  量比 ${pt.volRatio?.toFixed(2) ?? "—"}x`;
        ctx.font = compact
          ? "600 10px 'JetBrains Mono', monospace"
          : "600 11px 'JetBrains Mono', monospace";
        const tw = ctx.measureText(hudText).width + 16;
        const bx = Math.min(Math.max(padL + 6, cx - tw / 2), w - padR - tw - 6);
        ctx.fillStyle = pal.tooltipBg;
        ctx.strokeStyle = pal.isLight ? "rgba(15,23,42,0.16)" : pal.opticRgba(0.4);
        ctx.lineWidth = 1;
        ctx.beginPath();
        ctx.roundRect(bx, 3, tw, 18, 5);
        ctx.fill();
        ctx.stroke();
        ctx.fillStyle = pal.tooltipText;
        ctx.textAlign = "left";
        ctx.fillText(hudText, bx + 8, 15);
      } else {
        ctx.textAlign = "left";
        ctx.fillStyle = pal.optic;
        ctx.fillText("— 分时价", padL + 8, padT + 12);
        ctx.fillStyle = pal.gold;
        ctx.fillText("— 均价线", padL + (compact ? 64 : 74), padT + 12);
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
          Math.min(effective.length - 1, Math.round(ratio * (effective.length - 1)))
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
  }, [hostRef, intradayBars, prevClose, opticTheme, colorScheme, liveTick, compact]);

  return <canvas ref={canvasRef} className="block h-full w-full cursor-crosshair" />;
}
