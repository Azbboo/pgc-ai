"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowUpRight, Box, ChevronDown, Moon, Radar, Search, Sun } from "lucide-react";
import { ATLAS_CATEGORY_GROUPS, TRACK_ICON_MAP } from "@/components/atlas/AtlasSidebarMenu";
import { AtlasStudio25DStage } from "@/components/atlas/AtlasStudio25DStage";
import { ATLAS_COLOR_MODES, computePartHeatStyle } from "@/components/atlas/atlasHeatmap";
import { api } from "@/lib/api";
import { fmtPct } from "@/lib/formatters";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { AnatomyTrackKey, AtlasColorMode, HardwareAnatomyPayload } from "@/types/terminal";
import { AnatomyStockDrawer } from "./AnatomyStockDrawer";
import { safeNum } from "./DiffusionCards";

const AtlasGeoMapCanvas = dynamic(
  () => import("@/components/atlas/AtlasGeoMapCanvas").then((m) => m.AtlasGeoMapCanvas),
  { ssr: false }
);
const AtlasMacroFlowCanvas = dynamic(
  () => import("@/components/atlas/AtlasMacroFlowCanvas").then((m) => m.AtlasMacroFlowCanvas),
  { ssr: false }
);

interface HardwareAnatomyViewProps {
  tradeDate: string;
  initialThemeHint?: string | null;
  sopPicks: string[];
  onSelectStock: (symbol: string, queueItems?: { symbol: string; name: string; tag?: string }[]) => void;
  onAddToPlan: (symbol: string, name: string) => void;
  onTrackTitleChange?: (title: string) => void;
}

/**
 * Embedded Panoramic Structure & Theme View inside `/review` 「发酵扩散图」.
 * Uses a sleek grouped dropdown menu for all 20 tracks (11 hardware cutaways + 4 geo maps + 5 macro/concept flows)
 * so switching never crowds the workspace toolbar.
 */
export function HardwareAnatomyView({
  tradeDate,
  initialThemeHint,
  sopPicks,
  onSelectStock,
  onAddToPlan,
  onTrackTitleChange,
}: HardwareAnatomyViewProps) {
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const accessToken = useAuthStore((s) => s.accessToken);
  const [selectedTrack, setSelectedTrack] = useState<AnatomyTrackKey | null>(null);
  const [payload, setPayload] = useState<HardwareAnatomyPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [selectedPartId, setSelectedPartId] = useState<string | null>(null);
  const [hoverPartId, setHoverPartId] = useState<string | null>(null);
  const [colorMode, setColorMode] = useState<AtlasColorMode>("today_pct");
  const [forceLightStage, setForceLightStage] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [menuSearch, setMenuSearch] = useState("");
  const menuRef = useRef<HTMLDivElement>(null);

  const isDarkStage = opticTheme === "midnight" && !forceLightStage;

  useEffect(() => {
    if (!menuOpen) return;
    const onOutside = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) {
        setMenuOpen(false);
      }
    };
    document.addEventListener("mousedown", onOutside);
    return () => document.removeEventListener("mousedown", onOutside);
  }, [menuOpen]);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    api
      .hardwareAnatomy({
        track: selectedTrack,
        theme: selectedTrack ? null : initialThemeHint,
        tradeDate,
        token: accessToken,
      })
      .then((res) => {
        if (!alive) return;
        setPayload(res);
        onTrackTitleChange?.(res.active_track.name);
        setSelectedPartId((cur) => {
          if (cur && res.active_track.parts.some((p) => p.part_id === cur)) return cur;
          return res.active_track.parts[0]?.part_id ?? null;
        });
      })
      .catch(() => {})
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [selectedTrack, initialThemeHint, tradeDate, accessToken, onTrackTitleChange]);

  const activeTrack = payload?.active_track ?? null;
  const activePart = useMemo(() => {
    if (!activeTrack) return null;
    return activeTrack.parts.find((p) => p.part_id === selectedPartId) ?? activeTrack.parts[0] ?? null;
  }, [activeTrack, selectedPartId]);

  const totalCostWeight = useMemo(
    () => (activeTrack ? activeTrack.parts.reduce((acc, p) => acc + Math.max(1, p.cost_share_pct), 0) : 100),
    [activeTrack]
  );

  const allTracks = useMemo(() => payload?.tracks_index ?? [], [payload?.tracks_index]);
  const groupedMenuTracks = useMemo(() => {
    const q = menuSearch.trim().toLowerCase();
    return ATLAS_CATEGORY_GROUPS.map((g) => ({
      ...g,
      items: allTracks.filter((t) => {
        if ((t.kind ?? "hardware_3d") !== g.kind) return false;
        if (!q) return true;
        return t.name.toLowerCase().includes(q) || t.short_name.toLowerCase().includes(q);
      }),
    })).filter((g) => g.items.length > 0);
  }, [allTracks, menuSearch]);

  const ActiveIcon = activeTrack ? TRACK_ICON_MAP[activeTrack.track_key] ?? Box : Box;
  const trackKind = activeTrack?.kind ?? "hardware_3d";

  return (
    <div className="flex min-h-0 flex-1 flex-col overflow-hidden bg-app text-xs">
      {/* Compact Single Toolbar: Grouped 20-Track Dropdown Menu + 4-Mode Heatmap + /atlas Jump */}
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-hairline bg-panel/80 px-3.5 py-1.5">
        <div className="flex flex-wrap items-center gap-2">
          {/* Grouped Track Selector Dropdown */}
          <div ref={menuRef} className="relative">
            <button
              type="button"
              onClick={() => setMenuOpen((v) => !v)}
              className="flex items-center gap-1.5 rounded-lg border border-optic/55 bg-optic/10 px-2.5 py-1 text-[11px] font-bold text-ink1 transition-colors hover:bg-optic/15"
            >
              <ActiveIcon className="h-3.5 w-3.5 text-optic" />
              <span>{activeTrack ? activeTrack.short_name : "选择产业图谱"}</span>
              {activeTrack && (
                <span
                  className={`font-mono-num text-[10.5px] font-extrabold ${
                    safeNum(activeTrack.pct_chg) >= 0 ? "text-up" : "text-down"
                  }`}
                >
                  {fmtPct(activeTrack.pct_chg)}
                </span>
              )}
              <span className="rounded bg-subtle px-1 text-[9.5px] font-semibold text-ink3">
                {allTracks.length || 21}图谱
              </span>
              <ChevronDown className={`h-3.5 w-3.5 text-ink2 transition-transform ${menuOpen ? "rotate-180" : ""}`} />
            </button>

            {menuOpen && (
              <div className="absolute left-0 top-full z-50 mt-1.5 w-[340px] max-w-[90vw] rounded-xl border border-hairline bg-panel p-2 shadow-2xl">
                <div className="relative mb-2">
                  <Search className="pointer-events-none absolute left-2.5 top-1/2 h-3 w-3 -translate-y-1/2 text-ink3" />
                  <input
                    type="text"
                    value={menuSearch}
                    onChange={(e) => setMenuSearch(e.target.value)}
                    placeholder="快速筛选 20 条赛道 / 题材…"
                    className="w-full rounded-md border border-hairline bg-subtle/70 py-1 pl-7 pr-2.5 text-[11px] text-ink1 placeholder:text-ink3 focus:border-optic focus:outline-none"
                  />
                </div>
                <div className="max-h-[340px] space-y-2.5 overflow-y-auto pr-0.5">
                  {groupedMenuTracks.map((g) => (
                    <div key={g.kind}>
                      <div className="mb-1 flex items-center justify-between px-1 text-[10px] font-bold text-ink3">
                        <span>{g.label}</span>
                        <span className="font-mono-num">{g.items.length}</span>
                      </div>
                      <div className="grid grid-cols-2 gap-1">
                        {g.items.map((t) => {
                          const Icon = TRACK_ICON_MAP[t.track_key] ?? Box;
                          const active = activeTrack?.track_key === t.track_key;
                          const up = safeNum(t.pct_chg) >= 0;
                          return (
                            <button
                              key={t.track_key}
                              type="button"
                              onClick={() => {
                                setSelectedTrack(t.track_key);
                                setSelectedPartId(null);
                                setMenuOpen(false);
                                setMenuSearch("");
                              }}
                              className={`flex items-center justify-between gap-1 rounded-md border px-2 py-1.5 text-left text-[10.5px] transition-colors ${
                                active
                                  ? "border-optic/75 bg-optic/15 font-bold text-optic"
                                  : "border-hairline/70 bg-subtle/40 text-ink2 hover:border-optic/45 hover:text-ink1"
                              }`}
                            >
                              <span className="flex min-w-0 items-center gap-1">
                                <Icon className="h-3 w-3 shrink-0" />
                                <span className="truncate">{t.short_name}</span>
                              </span>
                              <span className={`font-mono-num shrink-0 text-[10px] font-bold ${up ? "text-up" : "text-down"}`}>
                                {fmtPct(t.pct_chg)}
                              </span>
                            </button>
                          );
                        })}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>

          {activeTrack && (
            <span className="hidden text-[10.5px] text-ink3 md:inline">
              {activeTrack.category_label || "写实实物拆解"} · 点击图中部位看 5 日高低位成分股
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-1.5">
          <div className="hidden items-center gap-0.5 rounded-md border border-hairline bg-subtle/70 p-0.5 text-[10px] md:flex">
            {ATLAS_COLOR_MODES.map((m) => (
              <button
                key={m.key}
                type="button"
                onClick={() => setColorMode(m.key)}
                className={`rounded px-1.5 py-0.5 font-semibold transition-colors ${
                  colorMode === m.key ? "bg-panel text-ink1 shadow-sm" : "text-ink2 hover:text-ink1"
                }`}
              >
                {m.shortLabel}
              </button>
            ))}
          </div>

          <Link
            href={`/atlas?track=${activeTrack?.track_key ?? "humanoid_robot"}`}
            className="flex items-center gap-1 rounded-md border border-gold/55 bg-gold/15 px-2.5 py-1 text-[10.5px] font-bold text-gold transition-colors hover:bg-gold hover:text-slate-950"
          >
            全景大屏
            <ArrowUpRight className="h-3 w-3" />
          </Link>

          {opticTheme === "midnight" && (
            <button
              type="button"
              onClick={() => setForceLightStage((v) => !v)}
              className="flex items-center gap-1 rounded-md border border-hairline bg-subtle/70 px-2 py-1 text-[10px] font-medium text-ink2 hover:border-optic/50 hover:text-ink1"
            >
              {forceLightStage ? <Moon className="h-3 w-3 text-optic" /> : <Sun className="h-3 w-3 text-gold" />}
              {forceLightStage ? "暗房钛金" : "亮色白模"}
            </button>
          )}
        </div>
      </div>

      {/* Main Split: Panoramic Visual Stage + Right 5-Day Verified Stock Drawer */}
      {!activeTrack ? (
        <div className="flex flex-1 items-center justify-center text-xs text-ink2">
          {loading ? "正在聚合 20 条产业全景实时结构与热力数据…" : "暂未加载到拆解数据"}
        </div>
      ) : (
        <div className="grid min-h-0 flex-1 grid-cols-1 gap-3 overflow-y-auto p-3 xl:grid-cols-[minmax(500px,1.5fr)_minmax(320px,1fr)] xl:overflow-hidden">
          <div className="flex min-h-0 flex-col gap-2">
            <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-hairline bg-panel px-3 py-1.5 text-[10.5px]">
              <div className="flex flex-wrap items-center gap-2.5">
                <span className="font-extrabold text-ink1">{activeTrack.name}</span>
                <span className="font-mono-num text-ink2">
                  今 <b className={activeTrack.pct_chg >= 0 ? "text-up" : "text-down"}>{fmtPct(activeTrack.pct_chg)}</b>
                </span>
                <span className="font-mono-num text-ink2">
                  5日 <b className={activeTrack.cum_5d_pct >= 0 ? "text-up" : "text-down"}>{fmtPct(activeTrack.cum_5d_pct)}</b>
                </span>
                <span className="font-mono-num hidden text-ink2 sm:inline">
                  20日 <b className={activeTrack.cum_20d_pct >= 0 ? "text-up" : "text-down"}>{fmtPct(activeTrack.cum_20d_pct)}</b>
                </span>
              </div>

              {activeTrack.laggard_part_name && activeTrack.laggard_part_lag_5d > 0 && (
                <button
                  type="button"
                  onClick={() => {
                    const found = activeTrack.parts.find((p) => p.code === activeTrack.laggard_part_code);
                    if (found) setSelectedPartId(found.part_id);
                  }}
                  className="flex items-center gap-1 rounded-full border border-optic/45 bg-optic/10 px-2 py-0.5 text-[10px] font-semibold text-optic hover:bg-optic/20"
                >
                  <Radar className="h-3 w-3" />
                  最滞涨：{activeTrack.laggard_part_code} {activeTrack.laggard_part_name}（-{activeTrack.laggard_part_lag_5d.toFixed(1)}%）
                </button>
              )}
            </div>

            <div className="min-h-[340px] flex-1">
              {trackKind === "geo_map" ? (
                <AtlasGeoMapCanvas
                  track={activeTrack}
                  selectedPartId={activePart?.part_id ?? null}
                  hoverPartId={hoverPartId}
                  colorMode={colorMode}
                  colorScheme={colorScheme}
                  isDark={isDarkStage}
                  onSelectPart={setSelectedPartId}
                  onHoverPart={setHoverPartId}
                />
              ) : trackKind === "macro_flow" ? (
                <AtlasMacroFlowCanvas
                  track={activeTrack}
                  selectedPartId={activePart?.part_id ?? null}
                  hoverPartId={hoverPartId}
                  colorMode={colorMode}
                  colorScheme={colorScheme}
                  isDark={isDarkStage}
                  onSelectPart={setSelectedPartId}
                  onHoverPart={setHoverPartId}
                />
              ) : (
                <AtlasStudio25DStage
                  track={activeTrack}
                  selectedPartId={activePart?.part_id ?? null}
                  hoverPartId={hoverPartId}
                  colorMode={colorMode}
                  colorScheme={colorScheme}
                  isDark={isDarkStage}
                  onSelectPart={setSelectedPartId}
                  onHoverPart={setHoverPartId}
                />
              )}
            </div>

            <div className="rounded-xl border border-hairline bg-panel px-3 py-2">
              <div className="mb-1 flex items-center justify-between text-[10px] text-ink2">
                <span className="font-semibold text-ink1">
                  {activeTrack.weight_label || "单机价值量 / 成本占比参考"}（点击色块切换部位）
                </span>
                <span className="font-mono-num">
                  {activePart ? `当前：${activePart.code} ${activePart.name}（${activePart.cost_range_label}）` : ""}
                </span>
              </div>
              <div className="flex h-3 w-full overflow-hidden rounded-full bg-subtle">
                {activeTrack.parts.map((part) => {
                  const pctW = (Math.max(1, part.cost_share_pct) / totalCostWeight) * 100;
                  const st = computePartHeatStyle(part, colorMode, colorScheme, isDarkStage);
                  const isSel = activePart?.part_id === part.part_id;
                  return (
                    <button
                      key={`bar_${part.part_id}`}
                      type="button"
                      style={{ width: `${pctW}%`, backgroundColor: st.hex, opacity: isSel ? 1 : st.opacityDim * 0.85 }}
                      title={`${part.code} ${part.name}：约 ${part.cost_range_label} · 今日 ${fmtPct(part.pct_chg)}`}
                      onClick={() => setSelectedPartId(part.part_id)}
                      onMouseEnter={() => setHoverPartId(part.part_id)}
                      onMouseLeave={() => setHoverPartId(null)}
                      className={`h-full border-r border-panel/60 transition-all last:border-r-0 ${
                        isSel ? "ring-2 ring-inset ring-white" : "hover:opacity-100"
                      }`}
                    />
                  );
                })}
              </div>
            </div>
          </div>

          <AnatomyStockDrawer
            part={activePart}
            trackName={activeTrack.name}
            disclaimer={payload?.cost_disclaimer ?? ""}
            sopPicks={sopPicks}
            onSelectStock={onSelectStock}
            onAddToPlan={onAddToPlan}
          />
        </div>
      )}
    </div>
  );
}
