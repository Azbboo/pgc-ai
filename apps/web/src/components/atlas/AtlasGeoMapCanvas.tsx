"use client";

import { useMemo } from "react";
import * as d3 from "d3";
import { motion } from "motion/react";
import * as topojson from "topojson-client";
import worldCountriesRaw from "world-atlas/countries-110m.json";
import { fmtPct } from "@/lib/formatters";
import type { AnatomyActiveTrack, AtlasColorMode, ColorScheme } from "@/types/terminal";
import { computePartHeatStyle } from "./atlasHeatmap";

interface GeoCountryFeature {
  type: "Feature";
  id?: string | number;
  geometry: d3.GeoGeometryObjects;
  properties?: Record<string, unknown>;
}

interface GeoCountryCollection {
  type: "FeatureCollection";
  features: GeoCountryFeature[];
}

interface AtlasGeoMapCanvasProps {
  track: AnatomyActiveTrack;
  selectedPartId: string | null;
  hoverPartId: string | null;
  colorMode: AtlasColorMode;
  colorScheme: ColorScheme;
  isDark: boolean;
  onSelectPart: (partId: string) => void;
  onHoverPart: (partId: string | null) => void;
}

const MAP_W = 960;
const MAP_H = 500;

/**
 * Interactive World Vector Geo-Event Map (d3-geo Natural Earth + offline 110m TopoJSON).
 * Visualizes climate/geopolitical shock epicenters (e.g. El Niño warm pool, Red Sea detour),
 * animated transmission arcs, and 4-mode heatmap-colored A-share beneficiary regions.
 */
export function AtlasGeoMapCanvas({
  track,
  selectedPartId,
  hoverPartId,
  colorMode,
  colorScheme,
  isDark,
  onSelectPart,
  onHoverPart,
}: AtlasGeoMapCanvasProps) {
  const { projection, landPaths, graticulePath } = useMemo(() => {
    const topo = worldCountriesRaw as unknown as Parameters<typeof topojson.feature>[0] & {
      objects: { countries: Parameters<typeof topojson.feature>[1] };
    };
    const countries = topojson.feature(topo, topo.objects.countries) as unknown as GeoCountryCollection;
    // Center Pacific slightly eastward so Asia + Pacific + Americas + Europe/Africa all read cleanly
    const proj = d3
      .geoNaturalEarth1()
      .rotate([-15, 0])
      .fitExtent(
        [
          [16, 18],
          [MAP_W - 16, MAP_H - 22],
        ],
        countries as unknown as d3.GeoPermissibleObjects
      );
    const pathGen = d3.geoPath(proj);
    const paths = countries.features.map((f, idx) => ({
      id: String(f.id ?? idx),
      d: pathGen(f as unknown as d3.GeoPermissibleObjects) ?? "",
    }));
    const grat = pathGen(d3.geoGraticule10()) ?? "";
    return { projection: proj, landPaths: paths, graticulePath: grat };
  }, []);

  const originPt = useMemo(() => {
    if (!track.geo_origin) return null;
    const xy = projection([track.geo_origin.lon, track.geo_origin.lat]);
    return xy ? { x: xy[0], y: xy[1], label: track.geo_origin.label } : null;
  }, [projection, track.geo_origin]);

  // Special visual thematic overlays (ENSO Equatorial Warm Band vs Red Sea Cape-of-Good-Hope Detour)
  const specialRoutePath = useMemo(() => {
    if (track.track_key === "red_sea_geopolitics") {
      const pts = [
        [43.3, 12.8],
        [49.0, 2.0],
        [41.0, -20.0],
        [18.4, -34.3],
        [-10.0, -5.0],
        [-18.0, 24.0],
        [4.5, 51.9],
      ]
        .map(([lon, lat]) => projection([lon, lat]))
        .filter((p): p is [number, number] => Boolean(p));
      if (pts.length < 2) return "";
      const lineGen = d3.line().curve(d3.curveCatmullRom.alpha(0.5));
      return lineGen(pts) ?? "";
    }
    return "";
  }, [projection, track.track_key]);

  const ensoBand = useMemo(() => {
    if (track.track_key !== "el_nino_climate") return null;
    const p1 = projection([-165, 5]);
    const p2 = projection([-82, -6]);
    if (!p1 || !p2) return null;
    return {
      cx: (p1[0] + p2[0]) / 2,
      cy: (p1[1] + p2[1]) / 2,
      rx: Math.max(55, Math.abs(p2[0] - p1[0]) / 2),
      ry: Math.max(18, Math.abs(p2[1] - p1[1]) * 0.9),
    };
  }, [projection, track.track_key]);

  const projectedParts = useMemo(() => {
    return track.parts.map((part) => {
      const xy =
        typeof part.geo_lon === "number" && typeof part.geo_lat === "number"
          ? projection([part.geo_lon, part.geo_lat])
          : null;
      const x = xy ? xy[0] : (part.hotspot_x / 100) * MAP_W;
      const y = xy ? xy[1] : (part.hotspot_y / 100) * MAP_H;
      return { part, x, y };
    });
  }, [projection, track.parts]);

  return (
    <div
      className={`relative flex h-full w-full flex-col overflow-hidden rounded-subtle border border-hairline ${
        isDark
          ? "bg-[radial-gradient(ellipse_at_center,#101D34_0%,#070E1B_78%)]"
          : "bg-[radial-gradient(ellipse_at_center,#F8FBFF_0%,#EAF0F8_80%)]"
      }`}
    >
      {/* Interactive SVG World Map */}
      <div className="relative flex min-h-0 flex-1 items-center justify-center p-2">
        <svg viewBox={`0 0 ${MAP_W} ${MAP_H}`} className="h-full w-full select-none" role="img" aria-label={track.name}>
          <defs>
            <radialGradient id="enso-warm-grad" cx="50%" cy="50%" r="50%">
              <stop offset="0%" stopColor="#F23645" stopOpacity="0.58" />
              <stop offset="55%" stopColor="#F59E0B" stopOpacity="0.28" />
              <stop offset="100%" stopColor="#F59E0B" stopOpacity="0" />
            </radialGradient>
            <filter id="geo-glow" x="-30%" y="-30%" width="160%" height="160%">
              <feGaussianBlur stdDeviation="3.5" result="b" />
              <feMerge>
                <feMergeNode in="b" />
                <feMergeNode in="SourceGraphic" />
              </feMerge>
            </filter>
          </defs>

          {/* Latitude / Longitude Graticule */}
          <path
            d={graticulePath}
            fill="none"
            stroke={isDark ? "#1E293B" : "#CBD5E1"}
            strokeWidth="0.55"
            strokeDasharray="2 4"
            opacity={isDark ? 0.65 : 0.7}
          />

          {/* World Landmass Polygons */}
          <g>
            {landPaths.map((c) => (
              <path
                key={c.id}
                d={c.d}
                fill={isDark ? "#162338" : "#D6E0EC"}
                stroke={isDark ? "#253652" : "#F8FAFC"}
                strokeWidth="0.6"
              />
            ))}
          </g>

          {/* El Niño Equatorial Pacific Warm Pool Band */}
          {ensoBand && (
            <g>
              <ellipse cx={ensoBand.cx} cy={ensoBand.cy} rx={ensoBand.rx} ry={ensoBand.ry} fill="url(#enso-warm-grad)" />
              <ellipse
                cx={ensoBand.cx}
                cy={ensoBand.cy}
                rx={ensoBand.rx * 0.72}
                ry={ensoBand.ry * 0.65}
                fill="none"
                stroke="#F59E0B"
                strokeWidth="1.2"
                strokeDasharray="5 4"
                opacity="0.72"
              />
            </g>
          )}

          {/* Red Sea -> Cape of Good Hope Shipping Detour Route */}
          {specialRoutePath && (
            <path
              d={specialRoutePath}
              fill="none"
              stroke="#F59E0B"
              strokeWidth="2.4"
              strokeDasharray="7 5"
              opacity="0.82"
              filter="url(#geo-glow)"
            />
          )}

          {/* Transmission Curved Arcs from Shock Origin to Every Beneficiary Region */}
          {originPt &&
            projectedParts.map(({ part, x, y }) => {
              const st = computePartHeatStyle(part, colorMode, colorScheme, isDark);
              const isSel = selectedPartId === part.part_id || hoverPartId === part.part_id;
              const mx = (originPt.x + x) / 2;
              const my = Math.min(originPt.y, y) - Math.min(82, Math.hypot(x - originPt.x, y - originPt.y) * 0.22);
              return (
                <path
                  key={`arc_${part.part_id}`}
                  d={`M ${originPt.x.toFixed(1)},${originPt.y.toFixed(1)} Q ${mx.toFixed(1)},${my.toFixed(1)} ${x.toFixed(1)},${y.toFixed(1)}`}
                  fill="none"
                  stroke={st.hex}
                  strokeWidth={isSel ? 2.8 : 1.5}
                  strokeDasharray={isSel ? undefined : "5 4"}
                  opacity={isSel ? 0.96 : Math.max(0.28, st.opacityDim * 0.62)}
                  filter={isSel ? "url(#geo-glow)" : undefined}
                />
              );
            })}

          {/* Epicenter Origin Beacon */}
          {originPt && (
            <g transform={`translate(${originPt.x}, ${originPt.y})`}>
              <circle r="22" fill="#F23645" opacity="0.16" />
              <circle r="12" fill="none" stroke="#F23645" strokeWidth="1.5" strokeDasharray="3 2" />
              <circle r="5.5" fill="#F23645" stroke="#FFFFFF" strokeWidth="1.6" />
              <rect
                x="-68"
                y="14"
                width="136"
                height="20"
                rx="10"
                fill={isDark ? "#1B1220" : "#FFF1F2"}
                stroke="#F23645"
                strokeWidth="0.9"
                opacity="0.92"
              />
              <text
                y="27.5"
                textAnchor="middle"
                fill={isDark ? "#FDA4AF" : "#BE123C"}
                fontSize="10"
                fontWeight="700"
              >
                事件源：{originPt.label}
              </text>
            </g>
          )}

          {/* Heatmap-Colored Beneficiary Region Nodes (`01`..`05`) */}
          {projectedParts.map(({ part, x, y }) => {
            const st = computePartHeatStyle(part, colorMode, colorScheme, isDark);
            const isSel = selectedPartId === part.part_id;
            const isHov = hoverPartId === part.part_id;
            const focus = isSel || isHov;
            const labelRight = x < MAP_W * 0.68;

            return (
              <g
                key={part.part_id}
                transform={`translate(${x}, ${y})`}
                className="cursor-pointer"
                opacity={focus ? 1 : st.opacityDim}
                onMouseEnter={() => onHoverPart(part.part_id)}
                onMouseLeave={() => onHoverPart(null)}
                onClick={() => onSelectPart(part.part_id)}
              >
                <circle r={focus ? 26 : 19} fill={st.hex} opacity={focus ? 0.3 : 0.18} />
                {isSel && <circle r="16" fill="none" stroke={st.hex} strokeWidth="2" opacity="0.9" />}
                <circle
                  r={focus ? 12.5 : 10.5}
                  fill={st.hex}
                  stroke="#FFFFFF"
                  strokeWidth={focus ? 2.2 : 1.6}
                  filter={focus ? "url(#geo-glow)" : undefined}
                />
                <text
                  y="3.8"
                  textAnchor="middle"
                  fill="#FFFFFF"
                  fontSize="10"
                  fontWeight="800"
                  fontFamily="var(--font-mono), monospace"
                >
                  {part.code}
                </text>

                {/* Crisp Regional Pill Tag */}
                <g transform={`translate(${labelRight ? 16 : -144}, -13)`}>
                  <rect
                    width="128"
                    height="26"
                    rx="13"
                    fill={isDark ? "#0D1729" : "#FFFFFF"}
                    stroke={focus ? st.hex : isDark ? "#334155" : "#CBD5E1"}
                    strokeWidth={focus ? 1.8 : 0.9}
                    opacity="0.94"
                  />
                  <text
                    x="10"
                    y="16.5"
                    fill={isDark ? "#F1F5F9" : "#0F172A"}
                    fontSize="11"
                    fontWeight="700"
                  >
                    {part.name.slice(0, 6)}
                  </text>
                  <text
                    x="120"
                    y="16.5"
                    textAnchor="end"
                    fill={st.hex}
                    fontSize="10"
                    fontWeight="800"
                    fontFamily="var(--font-mono), monospace"
                  >
                    {colorMode === "today_pct" ? fmtPct(part.pct_chg) : st.metricTag}
                  </text>
                </g>
              </g>
            );
          })}
        </svg>
      </div>

      {/* Bottom Interactive Region Strip (1-click scan across all 5 geo-event beneficiaries) */}
      <div className="grid shrink-0 grid-cols-2 gap-1.5 border-t border-hairline bg-panel/90 px-3 py-2 sm:grid-cols-5">
        {track.parts.map((part) => {
          const st = computePartHeatStyle(part, colorMode, colorScheme, isDark);
          const isSel = selectedPartId === part.part_id;
          return (
            <motion.button
              key={part.part_id}
              type="button"
              whileHover={{ y: -2 }}
              onMouseEnter={() => onHoverPart(part.part_id)}
              onMouseLeave={() => onHoverPart(null)}
              onClick={() => onSelectPart(part.part_id)}
              style={{
                borderColor: isSel ? st.hex : undefined,
                opacity: isSel ? 1 : st.opacityDim,
              }}
              className={`rounded-subtle border px-2 py-1.5 text-left transition-colors ${
                isSel ? "bg-subtle shadow-sm" : "border-hairline bg-rail/70 hover:bg-subtle/70"
              }`}
            >
              <div className="flex items-center justify-between gap-1">
                <span
                  style={{ backgroundColor: st.hex }}
                  className="font-mono-num rounded-subtle px-1 py-0.2 text-[11px] font-extrabold text-white"
                >
                  {part.code}
                </span>
                <span style={{ color: st.hex }} className="font-mono-num text-[11px] font-extrabold">
                  {colorMode === "today_pct" ? fmtPct(part.pct_chg) : st.metricTag}
                </span>
              </div>
              <div className="mt-1 truncate text-[11px] font-bold text-ink1">{part.name}</div>
              <div className="truncate text-[11px] text-ink2">{part.geo_region || part.causal_bridge}</div>
            </motion.button>
          );
        })}
      </div>
    </div>
  );
}
