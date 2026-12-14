"use client";

import { useCallback, useMemo, useRef, useState, type MouseEvent } from "react";
import { motion, useMotionValue, useSpring, useTransform, useReducedMotion } from "motion/react";
import { RotateCcw, Sparkles, ZoomIn, ZoomOut } from "lucide-react";
import { fmtPct } from "@/lib/formatters";
import type { AnatomyActiveTrack, AtlasColorMode, ColorScheme } from "@/types/terminal";
import { computePartHeatStyle } from "./atlasHeatmap";
import { STUDIO_TRACK_ASSETS } from "./atlasPhotoAnchors";

interface AtlasStudio25DStageProps {
  track: AnatomyActiveTrack;
  selectedPartId: string | null;
  hoverPartId: string | null;
  colorMode: AtlasColorMode;
  colorScheme: ColorScheme;
  isDark: boolean;
  onSelectPart: (partId: string) => void;
  onHoverPart: (partId: string | null) => void;
}

/**
 * Flagship Photorealistic 2.5D Studio Cutaway Stage:
 * - Renders bespoke 16:9 Octane/KeyShot studio hardware renders (dual Midnight Titanium & Daylight Pearl-Silver)
 * - Smooth spring-driven 2.5D spatial parallax tilt as pointer moves across the stage
 * - Click-to-zoom close-up lens ("局部特写") with glowing scanning reticle on the exact mechanical component
 * - Real-time 4-mode radial thermal heatmap fields & floating frosted callout pills
 */
export function AtlasStudio25DStage({
  track,
  selectedPartId,
  hoverPartId,
  colorMode,
  colorScheme,
  isDark,
  onSelectPart,
  onHoverPart,
}: AtlasStudio25DStageProps) {
  const stageRef = useRef<HTMLDivElement | null>(null);
  const reduceMotion = useReducedMotion();
  const [depth, setDepth] = useState(true);
  const parallaxOn = depth && !reduceMotion;
  const [zoomFocus, setZoomFocus] = useState(false);

  // Smooth spring-driven mouse normalized coordinates (-0.5..0.5)
  const rawX = useMotionValue(0);
  const rawY = useMotionValue(0);
  const springX = useSpring(rawX, { stiffness: 160, damping: 22 });
  const springY = useSpring(rawY, { stiffness: 160, damping: 22 });

  const rotateY = useTransform(springX, [-0.5, 0.5], [-7.5, 7.5]);
  const rotateX = useTransform(springY, [-0.5, 0.5], [5.5, -5.5]);
  const pillShiftX = useTransform(springX, [-0.5, 0.5], [10, -10]);
  const pillShiftY = useTransform(springY, [-0.5, 0.5], [7, -7]);

  const handlePointerMove = useCallback(
    (e: MouseEvent<HTMLDivElement>) => {
      if (!parallaxOn || zoomFocus || !stageRef.current) return;
      const r = stageRef.current.getBoundingClientRect();
      if (r.width <= 0 || r.height <= 0) return;
      rawX.set((e.clientX - r.left) / r.width - 0.5);
      rawY.set((e.clientY - r.top) / r.height - 0.5);
    },
    [parallaxOn, zoomFocus, rawX, rawY]
  );

  const handlePointerLeave = useCallback(() => {
    rawX.set(0);
    rawY.set(0);
  }, [rawX, rawY]);

  const assets = STUDIO_TRACK_ASSETS[track.track_key];
  const imgSrc = assets ? (isDark ? assets.darkImg : assets.lightImg) : "/anatomy/humanoid_robot_light.jpg";

  const anchoredParts = useMemo(() => {
    const map = assets ? (isDark ? assets.darkAnchors : assets.lightAnchors) : {};
    return track.parts.map((part) => {
      const cal = map[part.part_id];
      return {
        part,
        hx: cal ? cal.hx : part.hotspot_x,
        hy: cal ? cal.hy : part.hotspot_y,
        side: cal ? cal.side : part.callout_side,
        cy: cal ? cal.cy : part.callout_y,
        haloR: cal?.haloR ?? 8.0,
      };
    });
  }, [assets, isDark, track.parts]);

  const activeEntry = useMemo(
    () => anchoredParts.find((x) => x.part.part_id === selectedPartId) ?? anchoredParts[0] ?? null,
    [anchoredParts, selectedPartId]
  );

  // Smooth zoom-to-part camera transform (centers active hardware part cleanly at 1.48x)
  const zoomTarget = useMemo(() => {
    if (!zoomFocus || !activeEntry) return { scale: 1, x: "0%", y: "0%" };
    const dx = Math.max(-18, Math.min(18, (50 - activeEntry.hx) * 1.1));
    const dy = Math.max(-24, Math.min(24, (50 - activeEntry.hy) * 1.15));
    return { scale: 1.46, x: `${dx.toFixed(1)}%`, y: `${dy.toFixed(1)}%` };
  }, [zoomFocus, activeEntry]);

  return (
    <div
      ref={stageRef}
      onMouseMove={handlePointerMove}
      onMouseLeave={handlePointerLeave}
      style={{ perspective: "1200px" }}
      className={`atlas-stage relative flex h-full w-full items-center justify-center overflow-hidden rounded-xl border border-hairline select-none ${
        isDark ? "bg-[#09101D]" : "bg-[#E6ECF4]"
      }`}
    >
      {/* Top-Right Studio Controls: Zoom-to-Part + 2.5D Parallax Toggle + Reset */}
      <div className="absolute right-3 top-3 z-30 flex items-center gap-1.5">
        <button
          type="button"
          onClick={() => {
            setZoomFocus((v) => !v);
            rawX.set(0);
            rawY.set(0);
          }}
          className={`flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-bold backdrop-blur-md transition-all ${
            zoomFocus
              ? "border-gold/70 bg-gold/20 text-gold shadow-md"
              : isDark
                ? "border-slate-700 bg-slate-900/80 text-slate-100 hover:border-optic/60"
                : "border-slate-300 bg-white/90 text-slate-800 hover:border-blue-500"
          }`}
        >
          {zoomFocus ? <ZoomOut className="h-3.5 w-3.5" /> : <ZoomIn className="h-3.5 w-3.5" />}
          {zoomFocus ? "还原全景" : "局部特写"}
        </button>

        <button
          type="button"
          aria-pressed={parallaxOn}
          disabled={!!reduceMotion}
          onClick={() => {
            setDepth((v) => !v);
            rawX.set(0);
            rawY.set(0);
          }}
          className={`flex items-center gap-1 rounded-lg border px-2 py-1 text-[11px] font-semibold backdrop-blur-md transition-colors ${
            parallaxOn && !zoomFocus
              ? isDark
                ? "border-optic/55 bg-optic/15 text-optic"
                : "border-blue-400 bg-blue-50/90 text-blue-700"
              : isDark
                ? "border-slate-700 bg-slate-900/75 text-slate-400"
                : "border-slate-300 bg-white/80 text-slate-500"
          }`}
        >
          <Sparkles className="h-3 w-3" />
          景深
        </button>

        {zoomFocus && (
          <button
            type="button"
            onClick={() => {
              setZoomFocus(false);
              rawX.set(0);
              rawY.set(0);
            }}
            className={`flex items-center gap-1 rounded-lg border px-2 py-1 text-[11px] font-semibold backdrop-blur-md ${
              isDark
                ? "border-slate-700 bg-slate-900/80 text-slate-200 hover:border-optic/60"
                : "border-slate-300 bg-white/90 text-slate-700 hover:border-blue-500"
            }`}
          >
            <RotateCcw className="h-3 w-3" />
            复位
          </button>
        )}
      </div>

      {/* Main 2.5D Perspective Stage (Exact 16:9 Container matching studio renders) */}
      <motion.div
        style={{
          rotateX: parallaxOn && !zoomFocus ? rotateX : 0,
          rotateY: parallaxOn && !zoomFocus ? rotateY : 0,
          transformStyle: "preserve-3d",
        }}
        animate={zoomTarget}
        transition={{ type: "spring", stiffness: 150, damping: 24 }}
        className="atlas-photo relative aspect-[16/9] max-h-full w-full max-w-full"
      >
        {/* High-Resolution Octane/KeyShot Studio Hardware Render */}
        <motion.img
          key={imgSrc}
          src={imgSrc}
          alt={`${track.name} 写实工业拆解图`}
          initial={{ opacity: 0.25, scale: 0.985 }}
          animate={{ opacity: 1, scale: 1 }}
          transition={{ duration: 0.35, ease: "easeOut" }}
          draggable={false}
          className="h-full w-full object-contain"
        />

        {/* Dynamic Radial Thermal Heatmap Aura & Crisp Leader Hairlines */}
        <svg
          viewBox="0 0 160 90"
          preserveAspectRatio="none"
          className="pointer-events-none absolute inset-0 h-full w-full"
          aria-hidden="true"
        >
          <defs>
            {anchoredParts.map(({ part }) => {
              const st = computePartHeatStyle(part, colorMode, colorScheme, isDark);
              return (
                <radialGradient
                  key={`rg_${part.part_id}`}
                  id={`heat_${part.part_id}`}
                  cx="50%"
                  cy="50%"
                  r="50%"
                >
                  <stop offset="0%" stopColor={st.hex} stopOpacity={isDark ? 0.56 : 0.42} />
                  <stop offset="52%" stopColor={st.hex} stopOpacity={isDark ? 0.24 : 0.19} />
                  <stop offset="100%" stopColor={st.hex} stopOpacity="0" />
                </radialGradient>
              );
            })}
          </defs>

          {anchoredParts.map(({ part, hx, hy, side, cy, haloR }) => {
            const st = computePartHeatStyle(part, colorMode, colorScheme, isDark);
            const focus = selectedPartId === part.part_id || hoverPartId === part.part_id;
            const px = (hx / 100) * 160;
            const py = (hy / 100) * 90;
            const pillEdgeX = side === "left" ? 50.5 : 109.5;
            const pillY = (cy / 100) * 90;
            const radius = (haloR / 100) * 160 * (focus ? 1.28 : 1.0);

            return (
              <g key={`layer_${part.part_id}`} opacity={focus ? 1 : st.opacityDim}>
                {/* Translucent Radial Thermal Field right over the physical component */}
                <circle
                  cx={px}
                  cy={py}
                  r={radius}
                  fill={`url(#heat_${part.part_id})`}
                  style={{ mixBlendMode: isDark ? "screen" : "multiply" }}
                />

                {/* Precision Scanning Reticle Ring around Selected Part */}
                {selectedPartId === part.part_id && (
                  <circle
                    cx={px}
                    cy={py}
                    r={radius * 0.52}
                    fill="none"
                    stroke={st.hex}
                    strokeWidth="0.32"
                    strokeDasharray="1.8 1.2"
                    opacity="0.92"
                  />
                )}

                {/* Crisp Bent/Straight Leader Line to Floating Pill (hidden when zoomed close-up) */}
                {!zoomFocus && (
                  <path
                    d={`M ${pillEdgeX.toFixed(1)},${pillY.toFixed(1)} L ${(side === "left" ? pillEdgeX + 4.5 : pillEdgeX - 4.5).toFixed(1)},${pillY.toFixed(1)} L ${px.toFixed(1)},${py.toFixed(1)}`}
                    fill="none"
                    stroke={st.hex}
                    strokeWidth={focus ? 0.45 : 0.24}
                    strokeDasharray={focus ? undefined : "1.1 0.9"}
                    opacity={focus ? 0.95 : isDark ? 0.55 : 0.48}
                  />
                )}
              </g>
            );
          })}
        </svg>

        {/* Interactive Numbered Hotspot Pins (`01`..`06`) */}
        {anchoredParts.map(({ part, hx, hy }) => {
          const st = computePartHeatStyle(part, colorMode, colorScheme, isDark);
          const isSel = selectedPartId === part.part_id;
          const isHov = hoverPartId === part.part_id;
          return (
            <button
              key={`pin_${part.part_id}`}
              type="button"
              style={{
                left: `${hx}%`,
                top: `${hy}%`,
                backgroundColor: st.hex,
                opacity: isSel || isHov ? 1 : Math.max(0.45, st.opacityDim),
              }}
              onMouseEnter={() => onHoverPart(part.part_id)}
              onMouseLeave={() => onHoverPart(null)}
              onClick={() => onSelectPart(part.part_id)}
              aria-pressed={isSel}
              aria-label={`选择 ${part.code} ${part.name}`}
              className={`atlas-pin font-mono-num absolute z-20 flex h-7 w-7 -translate-x-1/2 -translate-y-1/2 items-center justify-center rounded-full border-2 border-white text-[11px] font-extrabold text-white shadow-lg transition-transform duration-150 ${
                isSel || isHov ? "scale-125 ring-4 ring-white/45" : "hover:scale-110"
              }`}
            >
              {isSel && (
                <span
                  style={{ borderColor: st.hex }}
                  className="absolute -inset-1.5 rounded-full border-2 opacity-60"
                />
              )}
              <span className="relative z-10">{part.code}</span>
            </button>
          );
        })}

        {/* Floating Depth-Elevated Frosted Callout Pills (Hidden during Close-Up Zoom) */}
        {!zoomFocus && (
          <motion.div
            style={{
              x: parallaxOn ? pillShiftX : 0,
              y: parallaxOn ? pillShiftY : 0,
            }}
            className="pointer-events-none absolute inset-0 z-20"
          >
            {anchoredParts.map(({ part, side, cy }, idx) => {
              const st = computePartHeatStyle(part, colorMode, colorScheme, isDark);
              const isSel = selectedPartId === part.part_id;
              const isHov = hoverPartId === part.part_id;
              const isLeft = side === "left";

              return (
                <motion.button
                  key={`pill_${part.part_id}`}
                  type="button"
                  aria-pressed={isSel}
                  initial={reduceMotion ? false : { opacity: 0, x: isLeft ? -14 : 14 }}
                  animate={{ opacity: isSel || isHov ? 1 : st.opacityDim, x: 0 }}
                  transition={{ delay: idx * 0.035, type: "spring", stiffness: 260, damping: 24 }}
                  style={{
                    top: `calc(${cy}% + ${cy - 50} * var(--atlas-offset, 0px))`,
                    ...(isLeft ? { right: "68.5%" } : { left: "68.5%" }),
                    borderColor: isSel || isHov ? st.hex : undefined,
                    boxShadow: isSel || isHov ? `0 8px 24px -8px ${st.hex}66` : undefined,
                  }}
                  onMouseEnter={() => onHoverPart(part.part_id)}
                  onMouseLeave={() => onHoverPart(null)}
                  onClick={() => onSelectPart(part.part_id)}
                  className={`atlas-part pointer-events-auto absolute flex max-w-[30%] -translate-y-1/2 items-center gap-1.5 rounded-full border px-3 py-1.5 backdrop-blur-md transition-shadow ${
                    isDark
                      ? isSel || isHov
                        ? "bg-[#101B30]/95 text-white"
                        : "border-slate-700/80 bg-[#0B1424]/86 text-slate-100 hover:bg-[#13213A]"
                      : isSel || isHov
                        ? "bg-white text-slate-900"
                        : "border-white/95 bg-white/92 text-slate-800 shadow-md shadow-slate-300/60 hover:bg-white"
                  }`}
                >
                  <span
                    className={`truncate text-[11.5px] font-extrabold ${
                      isSel ? (isDark ? "text-sky-300" : "text-blue-700") : ""
                    }`}
                  >
                    {part.name}
                  </span>
                  <span
                    style={{ color: st.hex, backgroundColor: `${st.hex}1A` }}
                    className="font-mono-num shrink-0 rounded-full px-1.5 py-0.5 text-[10.5px] font-extrabold"
                  >
                    {colorMode === "today_pct" ? fmtPct(part.pct_chg) : st.metricTag}
                  </span>
                  <span
                    className={`font-mono-num hidden shrink-0 text-[9.5px] font-semibold 2xl:inline ${
                      isDark ? "text-slate-400" : "text-slate-500"
                    }`}
                  >
                    {part.cost_share_pct}%
                  </span>
                </motion.button>
              );
            })}
          </motion.div>
        )}
      </motion.div>

      {/* Bottom-Right Subtle Studio Hint */}
      <div
        className={`atlas-hint pointer-events-none absolute bottom-2.5 right-3 z-20 rounded-md px-2 py-0.5 text-[10px] backdrop-blur-sm ${
          isDark ? "bg-black/45 text-slate-400" : "bg-white/75 text-slate-500"
        }`}
      >
        {zoomFocus
          ? "特写锁定中 · 点击「还原全景」恢复全局"
          : `${track.unit_cost_ref} · 点击部位查看相关股票`}
      </div>
    </div>
  );
}
