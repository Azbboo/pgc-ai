"use client";

import type { RefObject } from "react";
import { fmtPct } from "@/lib/formatters";
import type { ThemeRadarItem } from "@/types/terminal";
import {
  fmtThemeTick,
  type ThemeQuadKey,
  type ThemeQuadrantLayout,
  type ThemeQuadrantPalette,
} from "./themeQuadrantLayout";

interface ThemeQuadrantSvgProps {
  layout: ThemeQuadrantLayout;
  pal: ThemeQuadrantPalette;
  isLight: boolean;
  yMetric: "net" | "pct";
  selectedSym: string;
  active: ThemeRadarItem | null;
  hovered: ThemeRadarItem | null;
  idPrefix: string;
  svgRef: RefObject<SVGSVGElement | null>;
  onHover: (item: ThemeRadarItem | null) => void;
  onSelectTheme: (themeSymbol: string) => void;
}

function quadColor(quadKey: ThemeQuadKey, pal: ThemeQuadrantPalette): string {
  if (quadKey === "mainline") return pal.up;
  if (quadKey === "start") return pal.optic;
  if (quadKey === "diverge") return pal.gold;
  return pal.down;
}

export function ThemeQuadrantSvg({
  layout: c,
  pal,
  isLight,
  yMetric,
  selectedSym,
  active,
  hovered,
  idPrefix,
  svgRef,
  onHover,
  onSelectTheme,
}: ThemeQuadrantSvgProps) {
  const focusedNode = active ? c.nodes.find((n) => n.t.theme_symbol === active.theme_symbol) ?? null : null;
  const hoveredNode = hovered ? c.nodes.find((n) => n.t.theme_symbol === hovered.theme_symbol) ?? null : null;

  const rightW = Math.max(0, c.padL + c.innerW - c.midX);
  const leftW = Math.max(0, c.midX - c.padL);
  const topH = Math.max(0, c.midY - c.padT);
  const botH = Math.max(0, c.padT + c.innerH - c.midY);

  return (
    <svg
      ref={svgRef}
      viewBox={`0 0 ${c.W} ${c.H}`}
      className="h-full w-full select-none rounded-subtle border border-hairline"
      onMouseLeave={() => onHover(null)}
    >
      <defs>
        <radialGradient id={`${idPrefix}-bg`} cx="75%" cy="22%" r="80%">
          <stop offset="0%" stopColor={pal.bgStart} />
          <stop offset="100%" stopColor={pal.bgEnd} />
        </radialGradient>
        <radialGradient id={`${idPrefix}-q-main`} cx="85%" cy="15%" r="90%">
          <stop offset="0%" stopColor={pal.up} stopOpacity={isLight ? 0.12 : 0.16} />
          <stop offset="100%" stopColor={pal.up} stopOpacity="0" />
        </radialGradient>
        <radialGradient id={`${idPrefix}-q-start`} cx="15%" cy="15%" r="90%">
          <stop offset="0%" stopColor={pal.optic} stopOpacity={isLight ? 0.1 : 0.12} />
          <stop offset="100%" stopColor={pal.optic} stopOpacity="0" />
        </radialGradient>
        <radialGradient id={`${idPrefix}-q-div`} cx="85%" cy="85%" r="90%">
          <stop offset="0%" stopColor={pal.gold} stopOpacity={isLight ? 0.08 : 0.1} />
          <stop offset="100%" stopColor={pal.gold} stopOpacity="0" />
        </radialGradient>
        <radialGradient id={`${idPrefix}-q-weak`} cx="15%" cy="85%" r="90%">
          <stop offset="0%" stopColor={pal.down} stopOpacity={isLight ? 0.08 : 0.1} />
          <stop offset="100%" stopColor={pal.down} stopOpacity="0" />
        </radialGradient>
        <radialGradient id={`${idPrefix}-star-mainline`} cx="35%" cy="30%" r="68%">
          <stop offset="0%" stopColor={pal.upLight} />
          <stop offset="55%" stopColor={pal.up} />
          <stop offset="100%" stopColor={pal.upDeep} />
        </radialGradient>
        <radialGradient id={`${idPrefix}-star-start`} cx="35%" cy="30%" r="68%">
          <stop offset="0%" stopColor={pal.opticLight} />
          <stop offset="55%" stopColor={pal.optic} />
          <stop offset="100%" stopColor={pal.opticDeep} />
        </radialGradient>
        <radialGradient id={`${idPrefix}-star-diverge`} cx="35%" cy="30%" r="68%">
          <stop offset="0%" stopColor={pal.goldLight} />
          <stop offset="55%" stopColor={pal.gold} />
          <stop offset="100%" stopColor={pal.goldDeep} />
        </radialGradient>
        <radialGradient id={`${idPrefix}-star-weak`} cx="35%" cy="30%" r="68%">
          <stop offset="0%" stopColor={pal.downLight} />
          <stop offset="55%" stopColor={pal.down} />
          <stop offset="100%" stopColor={pal.downDeep} />
        </radialGradient>
        <filter id={`${idPrefix}-glow`} x="-55%" y="-55%" width="210%" height="210%">
          <feGaussianBlur stdDeviation="2.8" result="b" />
          <feMerge>
            <feMergeNode in="b" />
            <feMergeNode in="SourceGraphic" />
          </feMerge>
        </filter>
      </defs>

      <rect x={0} y={0} width={c.W} height={c.H} fill={`url(#${idPrefix}-bg)`} />
      <rect x={c.midX} y={c.padT} width={rightW} height={topH} fill={`url(#${idPrefix}-q-main)`} />
      <rect x={c.padL} y={c.padT} width={leftW} height={topH} fill={`url(#${idPrefix}-q-start)`} />
      <rect x={c.midX} y={c.midY} width={rightW} height={botH} fill={`url(#${idPrefix}-q-div)`} />
      <rect x={c.padL} y={c.midY} width={leftW} height={botH} fill={`url(#${idPrefix}-q-weak)`} />
      <rect
        x={c.padL}
        y={c.padT}
        width={c.innerW}
        height={c.innerH}
        rx={6}
        fill="none"
        stroke={pal.frameStroke}
        strokeWidth="1"
      />

      {c.xTicks.map((tv, idx) => {
        const x = c.mapX(tv);
        return (
          <g key={`tx-${idx}`}>
            <line x1={x} y1={c.padT} x2={x} y2={c.padT + c.innerH} stroke={pal.grid} strokeDasharray="2 4" />
            <text
              x={x}
              y={c.padT + c.innerH + 12}
              textAnchor="middle"
              fill={pal.axis}
              fontSize="11"
              fontFamily="'JetBrains Mono', monospace"
            >
              {fmtThemeTick(tv, "%")}
            </text>
          </g>
        );
      })}
      {c.yTicks.map((tv, idx) => {
        const y = c.mapY(tv);
        return (
          <g key={`ty-${idx}`}>
            <line x1={c.padL} y1={y} x2={c.padL + c.innerW} y2={y} stroke={pal.grid} strokeDasharray="2 4" />
            <text
              x={c.padL - 6}
              y={y + 3}
              textAnchor="end"
              fill={pal.axis}
              fontSize="11"
              fontFamily="'JetBrains Mono', monospace"
            >
              {fmtThemeTick(tv, yMetric === "net" ? "亿" : "%")}
            </text>
          </g>
        );
      })}

      <line
        x1={c.midX}
        y1={c.padT}
        x2={c.midX}
        y2={c.padT + c.innerH}
        stroke={pal.cross}
        strokeWidth="1.15"
        strokeDasharray="5 3"
      />
      <line
        x1={c.padL}
        y1={c.midY}
        x2={c.padL + c.innerW}
        y2={c.midY}
        stroke={pal.cross}
        strokeWidth="1.15"
        strokeDasharray="5 3"
      />
      <g stroke={pal.up} strokeWidth="1.8" strokeOpacity="0.6" fill="none" strokeLinecap="round">
        <path
          d={`M ${c.padL + c.innerW - 14} ${c.padT + 1} L ${c.padL + c.innerW - 1} ${c.padT + 1} L ${c.padL + c.innerW - 1} ${c.padT + 14}`}
        />
      </g>

      {/* 4 Quadrant Pill Corner Badges */}
      <g pointerEvents="none">
        <rect
          x={c.padL + c.innerW - 96}
          y={c.padT + 5}
          width={90}
          height={17}
          rx={4.5}
          fill={pal.pillBg}
          fillOpacity={0.9}
          stroke={pal.up}
          strokeOpacity="0.45"
          strokeWidth="0.8"
        />
        <text x={c.padL + c.innerW - 51} y={c.padT + 16.5} textAnchor="middle" fill={pal.up} fontSize="11" fontWeight="700">
          ★ 持续真主线 {c.qCounts.mainline}
        </text>

        <rect
          x={c.padL + 6}
          y={c.padT + 5}
          width={88}
          height={17}
          rx={4.5}
          fill={pal.pillBg}
          fillOpacity={0.9}
          stroke={pal.optic}
          strokeOpacity="0.4"
          strokeWidth="0.8"
        />
        <text x={c.padL + 50} y={c.padT + 16.5} textAnchor="middle" fill={pal.optic} fontSize="11" fontWeight="700">
          ⚡ 新启动试错 {c.qCounts.start}
        </text>

        <rect
          x={c.padL + c.innerW - 96}
          y={c.padT + c.innerH - 22}
          width={90}
          height={16}
          rx={4}
          fill={pal.pillBg}
          fillOpacity={0.88}
          stroke={pal.gold}
          strokeOpacity="0.35"
          strokeWidth="0.7"
        />
        <text x={c.padL + c.innerW - 51} y={c.padT + c.innerH - 11} textAnchor="middle" fill={pal.gold} fontSize="11" fontWeight="600">
          高位分歧 {c.qCounts.diverge}
        </text>

        <rect
          x={c.padL + 6}
          y={c.padT + c.innerH - 22}
          width={92}
          height={16}
          rx={4}
          fill={pal.pillBg}
          fillOpacity={0.88}
          stroke={pal.down}
          strokeOpacity="0.35"
          strokeWidth="0.7"
        />
        <text x={c.padL + 52} y={c.padT + c.innerH - 11} textAnchor="middle" fill={pal.down} fontSize="11" fontWeight="600">
          一日游/反抽 {c.qCounts.weak}
        </text>
      </g>

      {focusedNode && (
        <g pointerEvents="none">
          <line
            x1={focusedNode.cx}
            y1={c.padT}
            x2={focusedNode.cx}
            y2={c.padT + c.innerH}
            stroke={pal.gold}
            strokeOpacity="0.4"
            strokeDasharray="3 3"
          />
          <line
            x1={c.padL}
            y1={focusedNode.cy}
            x2={c.padL + c.innerW}
            y2={focusedNode.cy}
            stroke={pal.gold}
            strokeOpacity="0.4"
            strokeDasharray="3 3"
          />
        </g>
      )}

      <text x={c.padL + c.innerW / 2} y={c.H - 4} textAnchor="middle" fill={pal.axis} fontSize="11" fontWeight="600">
        近5日主线持续度（累计涨幅% · 虚线阈值 +3%）➔
      </text>
      <text
        x={13}
        y={c.padT + c.innerH / 2}
        textAnchor="middle"
        fill={pal.axis}
        fontSize="11"
        fontWeight="600"
        transform={`rotate(-90 13 ${c.padT + c.innerH / 2})`}
      >
        {yMetric === "net" ? "今日主力净额(亿)" : "今日涨幅(%)"}
      </text>

      {/* Layer 1: Specular Star Orbs */}
      {c.nodes.map(({ t, cx, cy, r, quadKey }) => {
        const isSel = t.theme_symbol === selectedSym;
        const isHov = hovered?.theme_symbol === t.theme_symbol;
        const activeStar = isSel || isHov;
        const drawR = activeStar ? r + 2 : r;
        const solidCol = quadColor(quadKey, pal);
        const dimmed = Boolean(hovered && !isHov && !isSel);

        return (
          <g
            key={t.theme_symbol}
            className="cursor-pointer transition-opacity duration-150"
            opacity={dimmed ? 0.3 : 1}
            onMouseEnter={() => onHover(t)}
            onClick={() => onSelectTheme(t.theme_symbol)}
          >
            {(activeStar || (t.zt_count ?? 0) >= 3) && (
              <circle
                cx={cx}
                cy={cy}
                r={drawR + (activeStar ? 5.5 : 3.5)}
                fill={solidCol}
                fillOpacity={activeStar ? 0.2 : 0.11}
                stroke={isSel ? pal.gold : solidCol}
                strokeOpacity={isSel ? 0.9 : 0.45}
                strokeWidth={isSel ? 1.5 : 0.9}
                strokeDasharray={isSel ? "3 2" : undefined}
              />
            )}
            <circle
              cx={cx}
              cy={cy}
              r={drawR}
              fill={`url(#${idPrefix}-star-${quadKey})`}
              stroke={isSel ? "#ffffff" : activeStar ? pal.ink : "rgba(255,255,255,0.28)"}
              strokeWidth={isSel ? 1.8 : 0.85}
              filter={activeStar || (t.zt_count ?? 0) >= 3 ? `url(#${idPrefix}-glow)` : undefined}
            />
            <circle
              cx={cx - drawR * 0.32}
              cy={cy - drawR * 0.32}
              r={Math.max(1.2, drawR * 0.18)}
              fill="#ffffff"
              fillOpacity="0.58"
              pointerEvents="none"
            />
            {drawR >= 9.5 && (t.zt_count ?? 0) > 0 && (
              <text
                x={cx}
                y={cy + 3.1}
                textAnchor="middle"
                fill="#ffffff"
                fontSize="8.8"
                fontWeight="800"
                fontFamily="'JetBrains Mono', monospace"
                pointerEvents="none"
              >
                {t.zt_count}
              </text>
            )}
          </g>
        );
      })}

      {/* Layer 2: Leader-Anchored Static Labels */}
      {c.nodes.map(({ t, cx, cy, shortLbl, labelBox, quadKey }) => {
        if (!labelBox || t.theme_symbol === hovered?.theme_symbol) return null;
        const isSel = t.theme_symbol === selectedSym;
        return (
          <g
            key={`tl-${t.theme_symbol}`}
            className="cursor-pointer transition-opacity duration-150"
            opacity={hovered && !isSel ? 0.32 : 0.96}
            onMouseEnter={() => onHover(t)}
            onClick={() => onSelectTheme(t.theme_symbol)}
          >
            <line
              x1={cx}
              y1={cy}
              x2={labelBox.edgeX}
              y2={labelBox.edgeY}
              stroke={isSel ? pal.gold : pal.pillStroke}
              strokeWidth="0.85"
              strokeOpacity="0.65"
            />
            <rect
              x={labelBox.x}
              y={labelBox.y}
              width={labelBox.w}
              height={labelBox.h}
              rx={4.5}
              fill={pal.pillBg}
              stroke={isSel ? pal.gold : pal.pillStroke}
              strokeWidth={isSel ? 1.1 : 0.7}
            />
            <circle cx={labelBox.x + 4.5} cy={labelBox.y + labelBox.h / 2} r={1.9} fill={quadColor(quadKey, pal)} />
            <text
              x={
                labelBox.anchor === "middle"
                  ? labelBox.tx + 2.2
                  : labelBox.anchor === "start"
                  ? labelBox.x + 9
                  : labelBox.tx
              }
              y={labelBox.ty}
              textAnchor={labelBox.anchor}
              fill={isSel ? pal.ink : pal.axis}
              fontSize="9.2"
              fontWeight={isSel ? "700" : "600"}
            >
              {shortLbl}
            </text>
          </g>
        );
      })}

      {/* Layer 3: Hover HUD Card */}
      {hovered &&
        hoveredNode &&
        (() => {
          const l1 = `${hovered.theme_name}  ${fmtPct(hovered.pct_chg)}`;
          const l2 = `5日 ${fmtPct(hovered.cum_5d_pct)} · 净流 ${hovered.main_net_yi == null ? "—" : (hovered.main_net_yi > 0 ? "+" : "") + hovered.main_net_yi.toFixed(1) + "亿"} · ${hovered.zt_count}涨停`;
          const bw = Math.max(178, Math.max(l1.length * 8.2, l2.length * 6.9) + 22);
          const bh = 40;
          const bx = Math.max(c.padL + 6, Math.min(c.padL + c.innerW - bw - 6, hoveredNode.cx - bw / 2));
          const aboveY = hoveredNode.cy - hoveredNode.r - bh - 10;
          const by =
            aboveY < c.padT + 4
              ? Math.min(c.padT + c.innerH - bh - 4, hoveredNode.cy + hoveredNode.r + 10)
              : aboveY;
          const accent = quadColor(hoveredNode.quadKey, pal);

          return (
            <g pointerEvents="none">
              <rect
                x={bx}
                y={by}
                width={bw}
                height={bh}
                rx={7}
                fill={pal.tooltipBg}
                stroke={accent}
                strokeWidth="1.2"
              />
              <rect x={bx} y={by + 6} width={3} height={bh - 12} rx={1.5} fill={accent} />
              <text x={bx + 10} y={by + 16} fill="#f8fafc" fontSize="11" fontWeight="700">
                {hovered.theme_name}{" "}
                <tspan fill={hovered.pct_chg == null ? "#cbd5e1" : hovered.pct_chg >= 0 ? pal.upLight : pal.downLight} fontFamily="'JetBrains Mono', monospace">
                  {fmtPct(hovered.pct_chg)}
                </tspan>
              </text>
              <text x={bx + 10} y={by + 31.5} fill="#cbd5e1" fontSize="9.4" fontFamily="'JetBrains Mono', monospace">
                {l2}
              </text>
            </g>
          );
        })()}
    </svg>
  );
}
