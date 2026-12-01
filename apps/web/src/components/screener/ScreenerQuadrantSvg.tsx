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
  const k = Math.min(12, c.sw * 0.25, c.sh * 0.25);
  const badgeText = `★ ${quadrant.sweet_label} · ${sweetInView}只`;
  const badgeW = Math.max(76, Math.min(c.sw - 12, Math.max(94, badgeText.length * 9.5 + 16)));

  return (
    <svg
      ref={svgRef}
      viewBox={`0 0 ${c.W} ${c.H}`}
      className="block h-auto w-full select-none"
      onMouseLeave={() => onHover(null)}
    >
      <defs>
        <radialGradient id={`${idPrefix}-bg`} cx="70%" cy="28%" r="75%">
          <stop offset="0%" stopColor={pal.bgStart} />
          <stop offset="100%" stopColor={pal.bgEnd} />
        </radialGradient>
        <radialGradient id={`${idPrefix}-sweetGlow`} cx="50%" cy="50%" r="65%">
          <stop offset="0%" stopColor={pal.gold} stopOpacity={isLight ? 0.16 : 0.2} />
          <stop offset="100%" stopColor={pal.gold} stopOpacity={isLight ? 0.04 : 0.05} />
        </radialGradient>
        <pattern
          id={`${idPrefix}-hatch`}
          width="8"
          height="8"
          patternUnits="userSpaceOnUse"
          patternTransform="rotate(45)"
        >
          <line x1="0" y1="0" x2="0" y2="8" stroke={pal.sweetHatch} strokeWidth="1.5" />
        </pattern>
        <radialGradient id={`${idPrefix}-orb-S`} cx="35%" cy="30%" r="68%">
          <stop offset="0%" stopColor={pal.upLight} />
          <stop offset="52%" stopColor={pal.up} />
          <stop offset="100%" stopColor={pal.upDeep} />
        </radialGradient>
        <radialGradient id={`${idPrefix}-orb-A`} cx="35%" cy="30%" r="68%">
          <stop offset="0%" stopColor={pal.goldLight} />
          <stop offset="55%" stopColor={pal.gold} />
          <stop offset="100%" stopColor={pal.goldDeep} />
        </radialGradient>
        <radialGradient id={`${idPrefix}-orb-B`} cx="35%" cy="30%" r="68%">
          <stop offset="0%" stopColor={pal.opticLight} />
          <stop offset="55%" stopColor={pal.optic} />
          <stop offset="100%" stopColor={pal.opticDeep} />
        </radialGradient>
        <filter id={`${idPrefix}-glow`} x="-50%" y="-50%" width="200%" height="200%">
          <feGaussianBlur stdDeviation="3.2" result="blur" />
          <feMerge>
            <feMergeNode in="blur" />
            <feMergeNode in="SourceGraphic" />
          </feMerge>
        </filter>
      </defs>

      <rect x={0} y={0} width={c.W} height={c.H} fill={`url(#${idPrefix}-bg)`} />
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
              y={c.H - 22}
              textAnchor="middle"
              fill={pal.axis}
              fontSize="10"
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
              y={y + 3.5}
              textAnchor="end"
              fill={pal.axis}
              fontSize="10"
              fontFamily="'JetBrains Mono', monospace"
            >
              {fmtAxisNum(t)}
            </text>
          </g>
        );
      })}

      {c.zeroX !== null && (
        <line
          x1={c.zeroX}
          y1={c.padT}
          x2={c.zeroX}
          y2={c.padT + c.innerH}
          stroke={pal.zeroLine}
          strokeWidth="1"
          strokeDasharray="4 3"
        />
      )}
      {c.zeroY !== null && (
        <line
          x1={c.padL}
          y1={c.zeroY}
          x2={c.padL + c.innerW}
          y2={c.zeroY}
          stroke={pal.zeroLine}
          strokeWidth="1"
          strokeDasharray="4 3"
        />
      )}

      {/* Golden Sweet-Zone Reticle */}
      <g>
        <rect x={c.sx} y={c.sy} width={c.sw} height={c.sh} rx={10} fill={`url(#${idPrefix}-sweetGlow)`} />
        <rect
          x={c.sx}
          y={c.sy}
          width={c.sw}
          height={c.sh}
          rx={10}
          fill={`url(#${idPrefix}-hatch)`}
          stroke={pal.sweetStroke}
          strokeWidth="1.15"
          strokeDasharray="5 4"
        />
        <g stroke={pal.gold} strokeWidth="2.2" fill="none" strokeLinecap="round">
          <path d={`M ${c.sx} ${c.sy + k} L ${c.sx} ${c.sy + 2} Q ${c.sx} ${c.sy} ${c.sx + 2} ${c.sy} L ${c.sx + k} ${c.sy}`} />
          <path d={`M ${c.sx + c.sw - k} ${c.sy} L ${c.sx + c.sw - 2} ${c.sy} Q ${c.sx + c.sw} ${c.sy} ${c.sx + c.sw} ${c.sy + 2} L ${c.sx + c.sw} ${c.sy + k}`} />
          <path d={`M ${c.sx} ${c.sy + c.sh - k} L ${c.sx} ${c.sy + c.sh - 2} Q ${c.sx} ${c.sy + c.sh} ${c.sx + 2} ${c.sy + c.sh} L ${c.sx + k} ${c.sy + c.sh}`} />
          <path d={`M ${c.sx + c.sw - k} ${c.sy + c.sh} L ${c.sx + c.sw - 2} ${c.sy + c.sh} Q ${c.sx + c.sw} ${c.sy + c.sh} ${c.sx + c.sw} ${c.sy + c.sh - 2} L ${c.sx + c.sw} ${c.sy + c.sh - k}`} />
        </g>
        <g pointerEvents="none">
          <rect
            x={c.sx + 7}
            y={c.sy + 7}
            width={badgeW}
            height={18}
            rx={5}
            fill={isLight ? "rgba(255,251,235,0.92)" : "rgba(15,20,32,0.84)"}
            stroke={pal.sweetStroke}
            strokeWidth="0.9"
          />
          <text x={c.sx + 14} y={c.sy + 19.5} fill={pal.gold} fontSize="10" fontWeight="700">
            {badgeText}
          </text>
        </g>
      </g>

      {activeNode && (
        <g pointerEvents="none">
          <line
            x1={activeNode.cx}
            y1={c.padT}
            x2={activeNode.cx}
            y2={c.padT + c.innerH}
            stroke={pal.optic}
            strokeOpacity="0.45"
            strokeWidth="1"
            strokeDasharray="3 3"
          />
          <line
            x1={c.padL}
            y1={activeNode.cy}
            x2={c.padL + c.innerW}
            y2={activeNode.cy}
            stroke={pal.optic}
            strokeOpacity="0.45"
            strokeWidth="1"
            strokeDasharray="3 3"
          />
          <rect x={activeNode.cx - 22} y={c.padT + c.innerH + 3} width={44} height={15} rx={4} fill={pal.optic} />
          <text
            x={activeNode.cx}
            y={c.padT + c.innerH + 13.5}
            textAnchor="middle"
            fill="#06090e"
            fontSize="9.5"
            fontWeight="700"
            fontFamily="'JetBrains Mono', monospace"
          >
            {fmtAxisNum(activeNode.item.quadrant.x)}
          </text>
          <rect x={8} y={activeNode.cy - 8} width={44} height={16} rx={4} fill={pal.optic} />
          <text
            x={30}
            y={activeNode.cy + 3.2}
            textAnchor="middle"
            fill="#06090e"
            fontSize="9.5"
            fontWeight="700"
            fontFamily="'JetBrains Mono', monospace"
          >
            {fmtAxisNum(activeNode.item.quadrant.y)}
          </text>
        </g>
      )}

      <text x={c.padL + c.innerW / 2} y={c.H - 6} textAnchor="middle" fill={pal.axis} fontSize="11" fontWeight="600">
        {quadrant.x_label}
      </text>
      <text
        x={16}
        y={c.padT + c.innerH / 2}
        textAnchor="middle"
        fill={pal.axis}
        fontSize="11"
        fontWeight="600"
        transform={`rotate(-90 16 ${c.padT + c.innerH / 2})`}
      >
        {quadrant.y_label}
      </text>

      {/* Layer 1: Luminous Orbs */}
      {c.nodes.map(({ item, rank, cx, cy, r }) => {
        const isActive = activeItem?.symbol === item.symbol;
        const inPool = inPoolSet.has(item.symbol);
        const gradId =
          item.grade === "S"
            ? `${idPrefix}-orb-S`
            : item.grade === "A"
            ? `${idPrefix}-orb-A`
            : `${idPrefix}-orb-B`;
        const solidCol = item.grade === "S" ? pal.up : item.grade === "A" ? pal.gold : pal.optic;
        const drawR = isActive ? r + 2.5 : r;
        const dimmed = Boolean(hovered && !isActive);

        return (
          <g
            key={`dot-${item.symbol}`}
            className="cursor-pointer transition-opacity duration-150"
            opacity={dimmed ? 0.34 : 1}
            onMouseEnter={() => onHover(item)}
            onClick={() => onSelectStock(item.symbol)}
            onContextMenu={(e) => {
              e.preventDefault();
              onContextMenu({ x: e.clientX, y: e.clientY, symbol: item.symbol, name: item.name });
            }}
          >
            {isActive && (
              <circle
                cx={cx}
                cy={cy}
                r={drawR + 6.5}
                fill={solidCol}
                fillOpacity="0.18"
                stroke={solidCol}
                strokeOpacity="0.55"
                strokeWidth="1"
              />
            )}
            {item.quadrant.sweet && (
              <circle
                cx={cx}
                cy={cy}
                r={drawR + 3.2}
                fill="none"
                stroke={pal.gold}
                strokeOpacity={isActive ? 0.92 : 0.55}
                strokeWidth="1.25"
                strokeDasharray={isActive ? undefined : "3 2"}
              />
            )}
            <circle
              cx={cx}
              cy={cy}
              r={drawR}
              fill={`url(#${gradId})`}
              stroke={inPool ? "#ffffff" : isActive ? pal.ink : "rgba(255,255,255,0.28)"}
              strokeWidth={inPool || isActive ? 1.8 : 0.9}
              filter={isActive || item.grade === "S" ? `url(#${idPrefix}-glow)` : undefined}
            />
            <circle
              cx={cx - drawR * 0.32}
              cy={cy - drawR * 0.32}
              r={Math.max(1.4, drawR * 0.18)}
              fill="#ffffff"
              fillOpacity="0.55"
              pointerEvents="none"
            />
            {drawR >= 10.5 && (
              <text
                x={cx}
                y={cy + 3.3}
                textAnchor="middle"
                fill="#ffffff"
                fontSize="9"
                fontWeight="800"
                fontFamily="'JetBrains Mono', monospace"
                pointerEvents="none"
              >
                {rank <= 9 ? rank : item.grade}
              </text>
            )}
          </g>
        );
      })}

      {/* Layer 2: Leader-Anchored Static Pill Labels */}
      {c.nodes.map(({ item, cx, cy, labelBox }) => {
        if (!labelBox || item.symbol === hovered?.symbol) return null;
        const isActive = activeItem?.symbol === item.symbol;
        const solidCol = item.grade === "S" ? pal.up : item.grade === "A" ? pal.gold : pal.optic;
        return (
          <g
            key={`lbl-${item.symbol}`}
            className="cursor-pointer transition-opacity duration-150"
            opacity={hovered ? 0.35 : 0.96}
            onMouseEnter={() => onHover(item)}
            onClick={() => onSelectStock(item.symbol)}
            onContextMenu={(e) => {
              e.preventDefault();
              onContextMenu({ x: e.clientX, y: e.clientY, symbol: item.symbol, name: item.name });
            }}
          >
            <line
              x1={cx}
              y1={cy}
              x2={labelBox.edgeX}
              y2={labelBox.edgeY}
              stroke={isActive ? pal.optic : pal.pillStroke}
              strokeWidth="0.9"
              strokeOpacity="0.65"
            />
            <rect
              x={labelBox.x}
              y={labelBox.y}
              width={labelBox.w}
              height={labelBox.h}
              rx={5}
              fill={pal.pillBg}
              stroke={isActive ? pal.optic : pal.pillStroke}
              strokeWidth={isActive ? 1.1 : 0.75}
            />
            <circle cx={labelBox.x + 4.5} cy={labelBox.y + labelBox.h / 2} r={2} fill={solidCol} />
            <text
              x={
                labelBox.anchor === "middle"
                  ? labelBox.textX + 2.5
                  : labelBox.anchor === "start"
                  ? labelBox.x + 9.5
                  : labelBox.textX
              }
              y={labelBox.textY}
              textAnchor={labelBox.anchor}
              fill={isActive ? pal.ink : pal.axis}
              fontSize="9.8"
              fontWeight={isActive ? "700" : "600"}
            >
              {item.name.replace(/\s+/g, "")}
            </text>
          </g>
        );
      })}

      {/* Layer 3: Hover HUD Tooltip */}
      {hovered &&
        activeNode &&
        (() => {
          const nm = hovered.name.replace(/\s+/g, "");
          const pctStr = fmtPct(hovered.pct_chg);
          const line1 = `${hovered.grade}级 ${nm}  ${fmtPrice(hovered.price)} (${pctStr})`;
          const line2 = `${hovered.signal_tag} · 评分 ${hovered.score.toFixed(0)}${hovered.quadrant.sweet ? " · ★甜区" : ""}`;
          const bw = Math.max(168, Math.max(line1.length * 7.6, line2.length * 7.2) + 22);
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
                rx={8}
                fill={pal.tooltipBg}
                stroke={accent}
                strokeWidth="1.25"
              />
              <rect x={bx} y={by + 7} width={3.2} height={bh - 14} rx={1.6} fill={accent} />
              <text
                x={bx + 11}
                y={by + 16.5}
                fill="#f8fafc"
                fontSize="10.8"
                fontWeight="700"
                fontFamily="'Plus Jakarta Sans', 'PingFang SC', sans-serif"
              >
                {nm}{" "}
                <tspan fill={hovered.pct_chg >= 0 ? "#ff6b78" : "#34d399"} fontFamily="'JetBrains Mono', monospace">
                  {fmtPrice(hovered.price)} {pctStr}
                </tspan>
              </text>
              <text x={bx + 11} y={by + 32.5} fill="#cbd5e1" fontSize="9.8" fontWeight="600">
                {line2}
              </text>
            </g>
          );
        })()}
    </svg>
  );
}
