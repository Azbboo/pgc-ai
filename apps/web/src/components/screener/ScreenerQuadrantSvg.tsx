"use client";

import type { RefObject } from "react";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import type {
  StockContextMenuState,
  StrategyArenaPickItem,
  StrategyQuadrantSpec,
} from "@/types/terminal";
import {
  fmtAxisNum,
  type ScreenerQuadrantLayout,
  type ScreenerQuadrantPalette,
} from "./screenerQuadrantLayout";

interface ScreenerQuadrantSvgProps {
  chart: ScreenerQuadrantLayout;
  quadrant: StrategyQuadrantSpec;
  pal: ScreenerQuadrantPalette;
  isLight: boolean;
  idPrefix: string;
  svgRef: RefObject<SVGSVGElement | null>;
  activeItem: StrategyArenaPickItem | null;
  hovered: StrategyArenaPickItem | null;
  inPoolSet: Set<string>;
  onHover: (item: StrategyArenaPickItem | null) => void;
  onSelectStock: (symbol: string) => void;
  onContextMenu: (ctx: StockContextMenuState) => void;
}

function diamondPath(cx: number, cy: number, s: number): string {
  return `M ${cx} ${cy - s} L ${cx + s} ${cy} L ${cx} ${cy + s} L ${cx - s} ${cy} Z`;
}

export function ScreenerQuadrantSvg({
  chart: c,
  quadrant,
  pal,
  isLight,
  idPrefix,
  svgRef,
  activeItem,
  hovered,
  inPoolSet,
  onHover,
  onSelectStock,
  onContextMenu,
}: ScreenerQuadrantSvgProps) {
  const activeNode = activeItem
    ? c.nodes.find((n) => n.item.symbol === activeItem.symbol) ?? null
    : null;
  const sweetInView = c.nodes.filter((n) => n.item.quadrant.sweet).length;
  const k = Math.min(10, c.sw * 0.22, c.sh * 0.22);
  const badgeText = `★ ${quadrant.sweet_label} · ${sweetInView}只`;
  const badgeW = Math.max(82, Math.min(c.sw - 10, badgeText.length * 9.6 + 16));

  const leftW = Math.max(0, c.midX - c.padL);
  const rightW = Math.max(0, c.padL + c.innerW - c.midX);
  const topH = Math.max(0, c.midY - c.padT);
  const botH = Math.max(0, c.padT + c.innerH - c.midY);

  return (
    <svg
      ref={svgRef}
      viewBox={`0 0 ${c.W} ${c.H}`}
      className="block h-auto w-full select-none"
      onMouseLeave={() => onHover(null)}
    >
      <defs>
        <linearGradient id={`${idPrefix}-bg`} x1="0%" y1="0%" x2="0%" y2="100%">
          <stop offset="0%" stopColor={pal.bgStart} />
          <stop offset="100%" stopColor={pal.bgEnd} />
        </linearGradient>
      </defs>

      {/* Flat Architectural Plane + Subtle Alternating Quadrant Tints */}
      <rect x={0} y={0} width={c.W} height={c.H} fill={`url(#${idPrefix}-bg)`} />
      <rect x={c.midX} y={c.padT} width={rightW} height={topH} fill={pal.quadTintAlt} />
      <rect x={c.padL} y={c.midY} width={leftW} height={botH} fill={pal.quadTintAlt} />

      {/* Precision Grid & Tick Readouts */}
      {c.xTicks.map((t, idx) => {
        const x = c.mapX(t);
        return (
          <g key={`xg-${idx}`}>
            <line
              x1={x}
              y1={c.padT}
              x2={x}
              y2={c.padT + c.innerH}
              stroke={pal.grid}
              strokeWidth="1"
              strokeDasharray={idx === 0 || idx === 4 ? undefined : "2 4"}
            />
            <text
              x={x}
              y={c.H - 21}
              textAnchor="middle"
              fill={pal.axis}
              fontSize="9.8"
              fontFamily="'JetBrains Mono', monospace"
            >
              {fmtAxisNum(t)}
            </text>
          </g>
        );
      })}
      {c.yTicks.map((t, idx) => {
        const y = c.mapY(t);
        return (
          <g key={`yg-${idx}`}>
            <line
              x1={c.padL}
              y1={y}
              x2={c.padL + c.innerW}
              y2={y}
              stroke={pal.grid}
              strokeWidth="1"
              strokeDasharray={idx === 0 || idx === 4 ? undefined : "2 4"}
            />
            <text
              x={c.padL - 8}
              y={y + 3.4}
              textAnchor="end"
              fill={pal.axis}
              fontSize="9.8"
              fontFamily="'JetBrains Mono', monospace"
            >
              {fmtAxisNum(t)}
            </text>
          </g>
        );
      })}

      {/* Four-Quadrant Median Crosshairs & Corner Watermarks */}
      <line
        x1={c.midX}
        y1={c.padT}
        x2={c.midX}
        y2={c.padT + c.innerH}
        stroke={pal.crosshair}
        strokeWidth="1"
        strokeDasharray="4 4"
      />
      <line
        x1={c.padL}
        y1={c.midY}
        x2={c.padL + c.innerW}
        y2={c.midY}
        stroke={pal.crosshair}
        strokeWidth="1"
        strokeDasharray="4 4"
      />
      {/* Center Optical Crosshair Tick */}
      <path
        d={`M ${c.midX - 5} ${c.midY} L ${c.midX + 5} ${c.midY} M ${c.midX} ${c.midY - 5} L ${c.midX} ${c.midY + 5}`}
        stroke={pal.axis}
        strokeOpacity="0.45"
        strokeWidth="1.1"
      />

      {c.zeroX !== null && Math.abs(c.zeroX - c.midX) > 14 && (
        <line
          x1={c.zeroX}
          y1={c.padT}
          x2={c.zeroX}
          y2={c.padT + c.innerH}
          stroke={pal.zeroLine}
          strokeWidth="1"
          strokeDasharray="3 3"
        />
      )}
      {c.zeroY !== null && Math.abs(c.zeroY - c.midY) > 14 && (
        <line
          x1={c.padL}
          y1={c.zeroY}
          x2={c.padL + c.innerW}
          y2={c.zeroY}
          stroke={pal.zeroLine}
          strokeWidth="1"
          strokeDasharray="3 3"
        />
      )}

      {/* Subtle Four-Corner Chinese Quadrant Watermarks */}
      <g pointerEvents="none" fill={pal.zoneWatermark} fontSize="10" fontWeight="600">
        <text x={c.padL + 10} y={c.padT + 16} textAnchor="start">
          ⌜ {c.zoneLabels.topLeft}
        </text>
        <text x={c.padL + c.innerW - 10} y={c.padT + 16} textAnchor="end">
          {c.zoneLabels.topRight} ⌝
        </text>
        <text x={c.padL + 10} y={c.padT + c.innerH - 8} textAnchor="start">
          ⌞ {c.zoneLabels.bottomLeft}
        </text>
        <text x={c.padL + c.innerW - 10} y={c.padT + c.innerH - 8} textAnchor="end">
          {c.zoneLabels.bottomRight} ⌟
        </text>
      </g>

      {/* Outer Optical Plot Frame */}
      <rect
        x={c.padL}
        y={c.padT}
        width={c.innerW}
        height={c.innerH}
        rx={4}
        fill="none"
        stroke={pal.frameStroke}
        strokeWidth="1"
      />

      {/* Golden Sweet-Zone Architectural Scope Box */}
      <g pointerEvents="none">
        {/* Extended subtle guide hairlines */}
        <line x1={c.sx} y1={c.padT} x2={c.sx} y2={c.padT + c.innerH} stroke={pal.sweetGuide} strokeDasharray="2 4" />
        <line x1={c.sx + c.sw} y1={c.padT} x2={c.sx + c.sw} y2={c.padT + c.innerH} stroke={pal.sweetGuide} strokeDasharray="2 4" />
        <rect
          x={c.sx}
          y={c.sy}
          width={c.sw}
          height={c.sh}
          rx={3}
          fill={pal.sweetFill}
          stroke={pal.sweetStroke}
          strokeWidth="1"
          strokeDasharray="4 3"
        />
        {/* Crisp L-Corner Optical Brackets */}
        <g stroke={pal.gold} strokeWidth="1.8" fill="none" strokeLinecap="square">
          <path d={`M ${c.sx} ${c.sy + k} L ${c.sx} ${c.sy} L ${c.sx + k} ${c.sy}`} />
          <path d={`M ${c.sx + c.sw - k} ${c.sy} L ${c.sx + c.sw} ${c.sy} L ${c.sx + c.sw} ${c.sy + k}`} />
          <path d={`M ${c.sx} ${c.sy + c.sh - k} L ${c.sx} ${c.sy + c.sh} L ${c.sx + k} ${c.sy + c.sh}`} />
          <path d={`M ${c.sx + c.sw - k} ${c.sy + c.sh} L ${c.sx + c.sw} ${c.sy + c.sh} L ${c.sx + c.sw} ${c.sy + c.sh - k}`} />
        </g>
        {c.sw >= 88 && c.sh >= 26 && (
          <g>
            <rect
              x={c.sx + 6}
              y={c.sy + 5}
              width={badgeW}
              height={16}
              rx={3}
              fill={isLight ? "rgba(255,251,235,0.94)" : "rgba(10,15,24,0.88)"}
              stroke={pal.sweetStroke}
              strokeWidth="0.8"
            />
            <text x={c.sx + 12} y={c.sy + 16} fill={pal.gold} fontSize="9.5" fontWeight="700">
              {badgeText}
            </text>
          </g>
        )}
      </g>

      {/* Active Node Laser Crosshair & Axis Readout Pills */}
      {activeNode && (
        <g pointerEvents="none">
          <line
            x1={activeNode.cx}
            y1={c.padT}
            x2={activeNode.cx}
            y2={c.padT + c.innerH}
            stroke={pal.optic}
            strokeOpacity="0.42"
            strokeWidth="1"
            strokeDasharray="2 3"
          />
          <line
            x1={c.padL}
            y1={activeNode.cy}
            x2={c.padL + c.innerW}
            y2={activeNode.cy}
            stroke={pal.optic}
            strokeOpacity="0.42"
            strokeWidth="1"
            strokeDasharray="2 3"
          />
          <rect x={activeNode.cx - 21} y={c.padT + c.innerH + 3} width={42} height={14} rx={3} fill={pal.optic} />
          <text
            x={activeNode.cx}
            y={c.padT + c.innerH + 13}
            textAnchor="middle"
            fill="#06090e"
            fontSize="9.2"
            fontWeight="700"
            fontFamily="'JetBrains Mono', monospace"
          >
            {fmtAxisNum(activeNode.item.quadrant.x)}
          </text>
          <rect x={8} y={activeNode.cy - 7.5} width={42} height={15} rx={3} fill={pal.optic} />
          <text
            x={29}
            y={activeNode.cy + 3}
            textAnchor="middle"
            fill="#06090e"
            fontSize="9.2"
            fontWeight="700"
            fontFamily="'JetBrains Mono', monospace"
          >
            {fmtAxisNum(activeNode.item.quadrant.y)}
          </text>
        </g>
      )}

      {/* Axis Titles */}
      <text x={c.padL + c.innerW / 2} y={c.H - 5} textAnchor="middle" fill={pal.axis} fontSize="10.5" fontWeight="600">
        {quadrant.x_label}
      </text>
      <text
        x={15}
        y={c.padT + c.innerH / 2}
        textAnchor="middle"
        fill={pal.axis}
        fontSize="10.5"
        fontWeight="600"
        transform={`rotate(-90 15 ${c.padT + c.innerH / 2})`}
      >
        {quadrant.y_label}
      </text>

      {/* Layer 1: Crisp Elbow Leader Lines & High-Contrast Tactical Stock Micro-Tags */}
      {c.nodes.map(({ item, cx, cy, labelBox }) => {
        if (!labelBox || item.symbol === hovered?.symbol) return null;
        const isActive = activeItem?.symbol === item.symbol;
        const inPool = inPoolSet.has(item.symbol);
        const solidCol = item.grade === "S" ? pal.up : item.grade === "A" ? pal.gold : pal.optic;
        const pctCol = item.pct_chg >= 0 ? pal.up : pal.down;

        return (
          <g
            key={`lbl-${item.symbol}`}
            className="cursor-pointer transition-opacity duration-150"
            opacity={hovered ? 0.28 : 0.96}
            onMouseEnter={() => onHover(item)}
            onClick={() => onSelectStock(item.symbol)}
            onContextMenu={(e) => {
              e.preventDefault();
              onContextMenu({ x: e.clientX, y: e.clientY, symbol: item.symbol, name: item.name });
            }}
          >
            <polyline
              points={`${cx},${cy} ${labelBox.elbowX},${labelBox.elbowY} ${labelBox.edgeX},${labelBox.edgeY}`}
              fill="none"
              stroke={isActive ? pal.optic : pal.leaderStroke}
              strokeWidth={isActive ? "1.1" : "0.85"}
            />
            <rect
              x={labelBox.x}
              y={labelBox.y}
              width={labelBox.w}
              height={labelBox.h}
              rx={3}
              fill={pal.pillBg}
              stroke={isActive ? pal.optic : inPool ? pal.gold : pal.pillStroke}
              strokeWidth={isActive ? 1.15 : 0.8}
            />
            {/* Flat Left Grade Stripe */}
            <rect x={labelBox.x} y={labelBox.y} width={2.4} height={labelBox.h} rx={1} fill={solidCol} />
            <text
              x={labelBox.x + 6}
              y={labelBox.y + 11.4}
              textAnchor="start"
              fill={pal.ink}
              fontSize="9.6"
              fontWeight={isActive || item.grade === "S" ? "700" : "600"}
            >
              {labelBox.nameText}
              <tspan
                dx={4}
                fill={pctCol}
                fontSize="9"
                fontWeight="700"
                fontFamily="'JetBrains Mono', monospace"
              >
                {labelBox.pctText}
              </tspan>
            </text>
          </g>
        );
      })}

      {/* Layer 2: Flat Geometric Optical Reticles (Zero 3D Spheres, Zero Specular Dots, Zero Numbers) */}
      {c.nodes.map(({ item, cx, cy, r }) => {
        const isActive = activeItem?.symbol === item.symbol;
        const inPool = inPoolSet.has(item.symbol);
        const solidCol = item.grade === "S" ? pal.up : item.grade === "A" ? pal.gold : pal.optic;
        const dimmed = Boolean(hovered && !isActive);
        const lockS = r + 5.5;

        return (
          <g
            key={`ret-${item.symbol}`}
            className="cursor-pointer transition-opacity duration-150"
            opacity={dimmed ? 0.3 : 1}
            onMouseEnter={() => onHover(item)}
            onClick={() => onSelectStock(item.symbol)}
            onContextMenu={(e) => {
              e.preventDefault();
              onContextMenu({ x: e.clientX, y: e.clientY, symbol: item.symbol, name: item.name });
            }}
          >
            {/* Invisible Comfortable Hit Target */}
            <circle cx={cx} cy={cy} r={Math.max(10, r + 5)} fill="transparent" />

            {/* Active Tactical Target-Lock Corner Brackets [ ] */}
            {isActive && (
              <g stroke={solidCol} strokeWidth="1.4" fill="none">
                <path d={`M ${cx - lockS} ${cy - lockS + 3.5} L ${cx - lockS} ${cy - lockS} L ${cx - lockS + 3.5} ${cy - lockS}`} />
                <path d={`M ${cx + lockS - 3.5} ${cy - lockS} L ${cx + lockS} ${cy - lockS} L ${cx + lockS} ${cy - lockS + 3.5}`} />
                <path d={`M ${cx - lockS} ${cy + lockS - 3.5} L ${cx - lockS} ${cy + lockS} L ${cx - lockS + 3.5} ${cy + lockS}`} />
                <path d={`M ${cx + lockS - 3.5} ${cy + lockS} L ${cx + lockS} ${cy + lockS} L ${cx + lockS} ${cy + lockS - 3.5}`} />
              </g>
            )}

            {/* In-Battle-Pool Subtle Outer Square Frame */}
            {inPool && !isActive && (
              <rect
                x={cx - r - 2.6}
                y={cy - r - 2.6}
                width={(r + 2.6) * 2}
                height={(r + 2.6) * 2}
                rx={2}
                fill="none"
                stroke={pal.gold}
                strokeWidth="1.1"
              />
            )}

            {/* Grade-Specific Flat Optical Marker */}
            {item.grade === "S" ? (
              <>
                <path
                  d={diamondPath(cx, cy, r + 2.4)}
                  fill={solidCol}
                  fillOpacity={isLight ? 0.14 : 0.18}
                  stroke={item.quadrant.sweet ? pal.gold : solidCol}
                  strokeOpacity={item.quadrant.sweet ? 0.85 : 0.65}
                  strokeWidth="1.1"
                />
                <path d={diamondPath(cx, cy, r - 0.6)} fill={solidCol} />
              </>
            ) : item.grade === "A" ? (
              <>
                <circle
                  cx={cx}
                  cy={cy}
                  r={r + 1.8}
                  fill={solidCol}
                  fillOpacity={isLight ? 0.12 : 0.15}
                  stroke={solidCol}
                  strokeOpacity="0.65"
                  strokeWidth="1"
                />
                <circle cx={cx} cy={cy} r={Math.max(2.8, r - 1.0)} fill={solidCol} />
              </>
            ) : (
              <>
                <circle
                  cx={cx}
                  cy={cy}
                  r={r}
                  fill={pal.bgEnd}
                  stroke={solidCol}
                  strokeWidth="1.5"
                />
                <circle cx={cx} cy={cy} r={1.4} fill={solidCol} />
              </>
            )}
          </g>
        );
      })}

      {/* Layer 3: Precision Hover HUD Readout Card */}
      {hovered &&
        activeNode &&
        (() => {
          const nm = hovered.name.replace(/\s+/g, "");
          const pctStr = fmtPct(hovered.pct_chg);
          const line1 = `${hovered.grade}级 ${nm} ${fmtPrice(hovered.price)} ${pctStr}`;
          const line2 = `${hovered.signal_tag} · 综合 ${hovered.score.toFixed(0)}分${hovered.quadrant.sweet ? " · ★甜区" : ""}`;
          const bw = Math.max(172, Math.max(line1.length * 7.8, line2.length * 7.4) + 24);
          const bh = 42;
          const bx = Math.max(c.padL + 6, Math.min(c.padL + c.innerW - bw - 6, activeNode.cx - bw / 2));
          const aboveY = activeNode.cy - activeNode.r - bh - 12;
          const by =
            aboveY < c.padT + 4
              ? Math.min(c.padT + c.innerH - bh - 4, activeNode.cy + activeNode.r + 12)
              : aboveY;
          const accent = hovered.grade === "S" ? pal.up : hovered.grade === "A" ? pal.gold : pal.optic;

          return (
            <g pointerEvents="none">
              <rect
                x={bx}
                y={by}
                width={bw}
                height={bh}
                rx={5}
                fill={pal.tooltipBg}
                stroke={accent}
                strokeWidth="1.15"
              />
              <rect x={bx} y={by + 6} width={2.8} height={bh - 12} rx={1} fill={accent} />
              <text
                x={bx + 10}
                y={by + 16.5}
                fill="#f8fafc"
                fontSize="10.6"
                fontWeight="700"
                fontFamily="'Plus Jakarta Sans', 'PingFang SC', sans-serif"
              >
                {nm}{" "}
                <tspan fill="#94a3b8" fontSize="9.5" fontFamily="'JetBrains Mono', monospace">
                  {hovered.code}{" "}
                </tspan>
                <tspan fill={hovered.pct_chg >= 0 ? pal.upLight : pal.downLight} fontFamily="'JetBrains Mono', monospace">
                  {fmtPrice(hovered.price)} {pctStr}
                </tspan>
              </text>
              <text x={bx + 10} y={by + 32.5} fill="#cbd5e1" fontSize="9.6" fontWeight="600">
                {line2}
              </text>
            </g>
          );
        })()}
    </svg>
  );
}
