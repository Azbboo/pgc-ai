"use client";

import { useEffect, useRef } from "react";
import * as d3 from "d3";
import type { ApiUsGexStructureResponse } from "@pgc-ai/api-contract";
import { fmtPrice, safeNum } from "@/lib/formatters";
import { getThemeColors } from "@/lib/themeColors";
import { fmtGex } from "@/lib/usOptionsHelpers";
import { useTerminalStore } from "@/stores/useTerminalStore";

interface UsGexProfileChartProps {
  structure: ApiUsGexStructureResponse | null;
}

/** D3 SVG horizontal strike-level GEX distribution chart reacting to opticTheme & colorScheme. */
export function UsGexProfileChart({ structure }: UsGexProfileChartProps) {
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const wrapRef = useRef<HTMLDivElement | null>(null);
  const svgRef = useRef<SVGSVGElement | null>(null);

  useEffect(() => {
    const wrap = wrapRef.current;
    const svgEl = svgRef.current;
    if (!wrap || !svgEl) return;

    const pal = getThemeColors(opticTheme, colorScheme);

    const draw = () => {
      const width = Math.max(160, wrap.clientWidth);
      const height = Math.max(120, wrap.clientHeight);
      const svg = d3.select(svgEl);
      svg.selectAll("*").remove();
      svg.attr("viewBox", `0 0 ${width} ${height}`).attr("width", width).attr("height", height);

      svg
        .append("rect")
        .attr("x", 0)
        .attr("y", 0)
        .attr("width", width)
        .attr("height", height)
        .attr("rx", 6)
        .attr("fill", pal.chartBg);

      const rawStrikes = structure?.per_strike ?? [];
      const spot = safeNum(structure?.spot_price ?? structure?.spot, 0);
      const validStrikes = rawStrikes
        .filter((s) => Number.isFinite(s.strike) && s.strike > 0)
        .sort((a, b) => Math.abs(a.strike - spot) - Math.abs(b.strike - spot))
        .slice(0, 14)
        .sort((a, b) => b.strike - a.strike);

      if (validStrikes.length === 0) {
        svg
          .append("text")
          .attr("x", width / 2)
          .attr("y", height / 2)
          .attr("text-anchor", "middle")
          .attr("fill", pal.axisText)
          .attr("font-size", "11px")
          .text("暂无行权价分布");
        return;
      }

      const padL = 44;
      const padR = 10;
      const padT = 18;
      const padB = 18;
      const innerW = Math.max(40, width - padL - padR);
      const innerH = Math.max(40, height - padT - padB);

      const maxAbs = Math.max(
        1,
        ...validStrikes.map((s) =>
          Math.max(Math.abs(safeNum(s.call_gex, 0)), Math.abs(safeNum(s.put_gex, 0)), Math.abs(safeNum(s.net_gex, 0)))
        )
      );

      const xScale = d3.scaleLinear().domain([-maxAbs, maxAbs]).range([padL, padL + innerW]);
      const yScale = d3
        .scaleBand<string>()
        .domain(validStrikes.map((s) => String(s.strike)))
        .range([padT, padT + innerH])
        .padding(0.28);

      const zeroX = xScale(0);
      if (Number.isFinite(zeroX)) {
        svg
          .append("line")
          .attr("x1", zeroX)
          .attr("x2", zeroX)
          .attr("y1", padT)
          .attr("y2", padT + innerH)
          .attr("stroke", pal.zeroLine)
          .attr("stroke-dasharray", "3 3");
      }

      const barH = Math.max(3, yScale.bandwidth());
      for (const row of validStrikes) {
        const y = yScale(String(row.strike));
        if (y === undefined || !Number.isFinite(y)) continue;

        const net = safeNum(row.net_gex, 0);
        const callVal = Math.max(0, safeNum(row.call_gex, 0));
        const putVal = Math.min(0, safeNum(row.put_gex, 0));

        // Draw diverging Call (+) and Put (-) bars or Net GEX bar with explicit pal.up / pal.down fills
        if (callVal > 0 || putVal < 0) {
          if (callVal > 0) {
            const xEnd = xScale(callVal);
            const w = Math.max(1, xEnd - zeroX);
            if (Number.isFinite(w) && Number.isFinite(zeroX)) {
              svg
                .append("rect")
                .attr("x", zeroX)
                .attr("y", y)
                .attr("width", w)
                .attr("height", barH)
                .attr("rx", 2)
                .attr("fill", pal.up)
                .attr("fill-opacity", 0.78);
            }
          }
          if (putVal < 0) {
            const xStart = xScale(putVal);
            const w = Math.max(1, zeroX - xStart);
            if (Number.isFinite(w) && Number.isFinite(xStart)) {
              svg
                .append("rect")
                .attr("x", xStart)
                .attr("y", y)
                .attr("width", w)
                .attr("height", barH)
                .attr("rx", 2)
                .attr("fill", pal.down)
                .attr("fill-opacity", 0.78);
            }
          }
        } else {
          const xVal = xScale(net);
          const rx = Math.min(zeroX, xVal);
          const rw = Math.max(1, Math.abs(xVal - zeroX));
          if (Number.isFinite(rx) && Number.isFinite(rw)) {
            svg
              .append("rect")
              .attr("x", rx)
              .attr("y", y)
              .attr("width", rw)
              .attr("height", barH)
              .attr("rx", 2)
              .attr("fill", net >= 0 ? pal.up : pal.down)
              .attr("fill-opacity", 0.8);
          }
        }

        svg
          .append("text")
          .attr("x", padL - 4)
          .attr("y", y + barH / 2 + 3)
          .attr("text-anchor", "end")
          .attr("fill", pal.axisText)
          .attr("font-family", "'JetBrains Mono', monospace")
          .attr("font-size", "9px")
          .text(row.strike.toFixed(row.strike % 1 === 0 ? 0 : 1));
      }

      svg
        .append("text")
        .attr("x", padL)
        .attr("y", 12)
        .attr("fill", pal.axisText)
        .attr("font-size", "9.5px")
        .attr("font-weight", "600")
        .text(`行权价 GEX 分布 (${fmtGex(structure?.total_net_gex ?? 0)})`);

      svg
        .append("text")
        .attr("x", padL + innerW)
        .attr("y", height - 5)
        .attr("text-anchor", "end")
        .attr("fill", pal.axisText)
        .attr("font-family", "'JetBrains Mono', monospace")
        .attr("font-size", "8.5px")
        .text(`Put墙 ${fmtPrice(structure?.put_wall, 0)} · Call墙 ${fmtPrice(structure?.call_wall, 0)}`);
    };

    draw();
    const ro = new ResizeObserver(draw);
    ro.observe(wrap);
    return () => {
      ro.disconnect();
      d3.select(svgEl).selectAll("*").remove();
    };
  }, [structure, opticTheme, colorScheme]);

  return (
    <div ref={wrapRef} className="h-full w-full overflow-hidden rounded-lg border border-hairline">
      <svg ref={svgRef} className="block h-full w-full" />
    </div>
  );
}
