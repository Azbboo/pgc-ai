"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import {
  Layers,
  ListTree,
  Moon,
  PanelRightClose,
  PanelRightOpen,
  Pencil,
  Radar,
  Sun,
  X,
} from "lucide-react";
import { TradingCalendarPicker } from "@/components/shared/TradingCalendarPicker";
import { AnatomyStockDrawer } from "@/components/deduction/AnatomyStockDrawer";
import { safeNum } from "@/components/deduction/DiffusionCards";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { api } from "@/lib/api";
import { fmtPct } from "@/lib/formatters";
import { persistSopPicks } from "@/lib/sopSync";
import { tradingAgentApi } from "@/lib/tradingAgentApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type {
  AnatomyTrackKey,
  AtlasColorMode,
  AtlasOverlaysPayload,
  HardwareAnatomyPayload,
} from "@/types/terminal";
import { AtlasGeoMapCanvas } from "./AtlasGeoMapCanvas";
import { AtlasMacroFlowCanvas } from "./AtlasMacroFlowCanvas";
import { AtlasSidebarMenu } from "./AtlasSidebarMenu";
import { AtlasStudio25DStage } from "./AtlasStudio25DStage";
import { AtlasTrackFactoryModal } from "./AtlasTrackFactoryModal";
import { ATLAS_COLOR_MODES, computePartHeatStyle, getAtlasLegend } from "./atlasHeatmap";

/**
 * Standalone Full-Screen Panoramic Command Center (`/atlas`「产业全景」):
 * - Collapsible Left Grouped Directory Tree (20 curated tracks: 11 Photorealistic Cutaways · 4 Geo-Event Maps · 5 Macro/Concept Flows)
 * - 3 Visual Engines: 2.5D Photorealistic Studio Renders, World Vector Geo-Event Maps, & Macro/Concept Causal Graphs
 * - 4-Mode Real-Time Heatmap Coloring (`今日热力` / `5日热力` / `滞涨高亮` / `结构原色`) respecting global red-up/green-up
 * - 5-Day Verified Constituent Stock Drawer with click-to-K-line and 1-click "+计划"
 */
export function AtlasWorkspace() {
  const searchParams = useSearchParams();
  const initialUrlTrack = searchParams?.get("track") as AnatomyTrackKey | null;
  const initialUrlPart = searchParams?.get("part");

  const rollingDays = useTerminalStore((s) => s.rollingDays);
  const dayIdx = useTerminalStore((s) => s.dayIdx);
  const opticTheme = useTerminalStore((s) => s.opticTheme);
  const colorScheme = useTerminalStore((s) => s.colorScheme);
  const sopPicks = useTerminalStore((s) => s.sopPicks);
  const setResearchPool = useTerminalStore((s) => s.setResearchPool);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const accessToken = useAuthStore((s) => s.accessToken);
  const authUser = useAuthStore((s) => s.authUser);
  const openGuestAuthGate = useGuestAuthGate();

  const curDay = rollingDays[dayIdx] ?? rollingDays[rollingDays.length - 1];
  const tradeDate = curDay?.iso || undefined;

  const [selectedTrack, setSelectedTrack] = useState<AnatomyTrackKey>(initialUrlTrack || "humanoid_robot");
  const [payload, setPayload] = useState<HardwareAnatomyPayload | null>(null);
  const [loading, setLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [selectedPartId, setSelectedPartId] = useState<string | null>(null);
  const [hoverPartId, setHoverPartId] = useState<string | null>(null);
  const [colorMode, setColorMode] = useState<AtlasColorMode>("today_pct");
  const [forceLightStage, setForceLightStage] = useState(false);
  const [sidebarCollapsed, setSidebarCollapsed] = useState(false);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [drawerCollapsed, setDrawerCollapsed] = useState(false);
  const [refreshTick, setRefreshTick] = useState(0);
  const [factoryOpen, setFactoryOpen] = useState(false);
  const [factoryPreset, setFactoryPreset] = useState<{ concept?: string; catalyst?: string }>({});
  const [editingActive, setEditingActive] = useState(false);
  const [atlasOverlays, setAtlasOverlays] = useState<AtlasOverlaysPayload | null>(null);

  const isDarkStage = opticTheme === "midnight" && !forceLightStage;

  useEffect(() => {
    if (initialUrlTrack) setSelectedTrack(initialUrlTrack);
    if (initialUrlPart) setSelectedPartId(initialUrlPart);
  }, [initialUrlTrack, initialUrlPart]);

  useEffect(() => {
    tradingAgentApi
      .getAtlasOverlays(tradeDate)
      .then(setAtlasOverlays)
      .catch(() => setAtlasOverlays(null));
  }, [tradeDate]);

  useEffect(() => {
    let alive = true;
    setLoading(true);
    setLoadError(null);
    api
      .hardwareAnatomy({ track: selectedTrack, tradeDate, token: accessToken })
      .then((res) => {
        if (!alive) return;
        setPayload(res);
        setLoadError(null);
        setSelectedPartId((cur) => {
          if (cur && res.active_track.parts.some((p) => p.part_id === cur)) return cur;
          return res.active_track.parts[0]?.part_id ?? null;
        });
      })
      .catch((err) => {
        if (!alive) return;
        setLoadError(err instanceof Error && err.message ? err.message : "产业全景数据加载失败，请点击重试");
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [selectedTrack, tradeDate, accessToken, refreshTick]);

  const activeTrack = payload?.active_track ?? null;
  const activePart = useMemo(() => {
    if (!activeTrack) return null;
    return activeTrack.parts.find((p) => p.part_id === selectedPartId) ?? activeTrack.parts[0] ?? null;
  }, [activeTrack, selectedPartId]);

  const totalCostWeight = useMemo(
    () => (activeTrack ? activeTrack.parts.reduce((acc, p) => acc + Math.max(1, p.cost_share_pct), 0) : 100),
    [activeTrack]
  );

  const legend = useMemo(() => getAtlasLegend(colorMode, colorScheme), [colorMode, colorScheme]);

  const handleSelectTrack = (key: AnatomyTrackKey) => {
    setSelectedTrack(key);
    setSelectedPartId(null);
    setMobileMenuOpen(false);
  };

  const handleAddToPlan = async (sym: string, name: string) => {
    const clean = sym.toUpperCase();
    if (!accessToken) {
      openGuestAuthGate("登录后可将产业全景标的加入明日作战池与复盘计划");
      return;
    }
    try {
      const pool = await api.addResearchPool(accessToken, [clean], "产业全景加入");
      setResearchPool(pool);
      if (sopPicks.includes(clean)) {
        pushToast({ title: `${name} 已在明日作战池与复盘计划中`, tone: "info" });
        return;
      }
      await persistSopPicks(accessToken, [...sopPicks, clean]);
      pushToast({
        title: `已加入「明日作战池」：${name}`,
        description: "已同步保存至实盘看盘「作战」页签与盘后复盘明日计划",
        tone: "success",
      });
    } catch (err) {
      pushToast({
        title: "加入作战池失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    }
  };

  const trackKind = activeTrack?.kind ?? "hardware_3d";
  const allTracks = payload?.tracks_index ?? [];
  const canEditActive =
    Boolean(activeTrack) &&
    (activeTrack?.source === "user" ||
      (activeTrack?.source === "public" && authUser?.role === "admin"));

  const openFactoryModal = (preset?: { concept?: string; catalyst?: string }) => {
    setEditingActive(false);
    setFactoryPreset(preset ?? {});
    setFactoryOpen(true);
    setMobileMenuOpen(false);
  };

  return (
    <div className="flex min-h-full min-h-0 flex-col bg-app text-xs lg:h-full lg:overflow-hidden">
      {/* ZONE 1: Single Compact Panoramic Command Bar */}
      <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-hairline bg-panel px-3.5 py-2">
        <div className="flex flex-wrap items-center gap-2">
          {/* Mobile Drawer Menu Trigger */}
          <button
            type="button"
            onClick={() => setMobileMenuOpen((v) => !v)}
            className="flex items-center gap-1 rounded-md border border-hairline bg-subtle/70 px-2 py-1 text-[11px] font-semibold text-ink1 hover:border-optic/60 lg:hidden"
          >
            <ListTree className="h-3.5 w-3.5 text-optic" />
            目录 ({allTracks.length || 20})
          </button>

          <span className="flex items-center gap-1.5 text-[13px] font-extrabold tracking-tight text-ink1">
            <Layers className="h-4 w-4 text-optic" />
            产业全景大屏
          </span>

          <TradingCalendarPicker align="left" />

          {activeTrack && (
            <div className="hidden items-center gap-1.5 rounded-md border border-hairline bg-subtle/60 px-2 py-0.5 text-[10.5px] sm:flex">
              <span className="text-ink3">{activeTrack.category_label || "写实实物拆解"}</span>
              <span className="text-ink3">/</span>
              <span className="font-bold text-ink1">{activeTrack.short_name}</span>
              <span
                className={`font-mono-num font-extrabold ${
                  safeNum(activeTrack.pct_chg) >= 0 ? "text-up" : "text-down"
                }`}
              >
                {fmtPct(activeTrack.pct_chg)}
              </span>
            </div>
          )}

          {loading && <span className="text-[10.5px] text-optic">同步行情中…</span>}
        </div>

        {/* Right Controls: 4-Mode Heatmap + Light/Dark Stage + Right Drawer Toggle */}
        <div className="flex flex-wrap items-center gap-1.5">
          <div className="flex items-center gap-0.5 rounded-lg border border-hairline bg-subtle/70 p-0.5 text-[10.5px]">
            {ATLAS_COLOR_MODES.map((m) => (
              <button
                key={m.key}
                type="button"
                title={m.desc}
                onClick={() => setColorMode(m.key)}
                className={`rounded-md px-2 py-0.5 font-semibold transition-colors ${
                  colorMode === m.key
                    ? m.key === "laggard_ambush"
                      ? "bg-optic/20 text-optic"
                      : m.key === "today_pct" || m.key === "cum_5d"
                      ? "bg-up/15 text-up"
                      : "bg-panel text-ink1 shadow-sm"
                    : "text-ink2 hover:text-ink1"
                }`}
              >
                {m.shortLabel}
              </button>
            ))}
          </div>

          {opticTheme === "midnight" && (
            <button
              type="button"
              onClick={() => setForceLightStage((v) => !v)}
              className="flex items-center gap-1 rounded-md border border-hairline bg-subtle/70 px-2 py-1 text-[10.5px] font-medium text-ink2 hover:border-optic/50 hover:text-ink1"
            >
              {forceLightStage ? <Moon className="h-3 w-3 text-optic" /> : <Sun className="h-3 w-3 text-gold" />}
              {forceLightStage ? "暗房钛金" : "亮色白模"}
            </button>
          )}

          <button
            type="button"
            onClick={() => setDrawerCollapsed((v) => !v)}
            className="hidden items-center gap-1 rounded-md border border-hairline bg-subtle/70 px-2 py-1 text-[10.5px] font-medium text-ink2 hover:border-optic/50 hover:text-ink1 lg:flex"
          >
            {drawerCollapsed ? <PanelRightOpen className="h-3.5 w-3.5 text-optic" /> : <PanelRightClose className="h-3.5 w-3.5" />}
            {drawerCollapsed ? "展开标的" : "超宽全景"}
          </button>
        </div>
      </div>

      {/* Active Track Live Catalyst Pulse Strip (linked from /agent) */}
      {activeTrack && atlasOverlays?.tracks?.[activeTrack.track_key] && (
        <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-gold/30 bg-gold/10 px-3 py-1.5 text-[11px]">
          <div className="flex min-w-0 items-center gap-2">
            <span className="shrink-0 rounded bg-gold/20 px-1.5 py-0.5 text-[10px] font-bold text-gold">
              实时催化命中 · {atlasOverlays.tracks[activeTrack.track_key].catalyst_count} 条
            </span>
            <span className="truncate font-medium text-ink1">
              {atlasOverlays.tracks[activeTrack.track_key].headline}
            </span>
          </div>
          <div className="flex shrink-0 items-center gap-1.5">
            {atlasOverlays.tracks[activeTrack.track_key].top_picks.slice(0, 2).map((pk) => (
              <button
                key={pk.pick_id}
                type="button"
                onClick={() => selectStock(pk.symbol, true)}
                className="rounded border border-optic/40 bg-panel px-1.5 py-0.5 text-[10px] font-semibold text-optic hover:bg-optic hover:text-slate-950"
              >
                [{pk.grade}] {pk.name}
              </button>
            ))}
            <Link href="/agent?mode=intel" className="text-[10.5px] font-semibold text-gold hover:underline">
              去情报作战室 ➔
            </Link>
          </div>
        </div>
      )}

      {/* MAIN SHELL: Left Collapsible Directory Tree + Panoramic Stage + Right Verified Stock Drawer */}
      <div className="relative flex min-h-0 flex-1 overflow-hidden">
        {/* Desktop Collapsible Left Directory Tree */}
        <div className="hidden min-h-0 lg:flex">
          <AtlasSidebarMenu
            tracks={allTracks}
            emergingRadar={payload?.emerging_radar ?? []}
            activeTrackKey={activeTrack?.track_key ?? selectedTrack}
            collapsed={sidebarCollapsed}
            onToggleCollapse={() => setSidebarCollapsed((v) => !v)}
            onSelectTrack={handleSelectTrack}
            onOpenFactory={openFactoryModal}
          />
        </div>

        {/* Mobile Slide-Over Directory Overlay */}
        {mobileMenuOpen && (
          <div className="absolute inset-0 z-40 flex bg-black/50 backdrop-blur-xs lg:hidden">
            <div className="flex h-full max-w-[85vw] shadow-2xl">
              <AtlasSidebarMenu
                tracks={allTracks}
                emergingRadar={payload?.emerging_radar ?? []}
                activeTrackKey={activeTrack?.track_key ?? selectedTrack}
                collapsed={false}
                onToggleCollapse={() => setMobileMenuOpen(false)}
                onSelectTrack={handleSelectTrack}
                onOpenFactory={openFactoryModal}
              />
            </div>
            <button
              type="button"
              aria-label="关闭目录"
              onClick={() => setMobileMenuOpen(false)}
              className="flex flex-1 items-start justify-end p-3 text-white"
            >
              <span className="rounded-full bg-slate-900/80 p-1.5">
                <X className="h-4 w-4" />
              </span>
            </button>
          </div>
        )}

        {/* Center Panoramic Viewport + Right Stock Drawer */}
        {!activeTrack ? (
          <div className="flex flex-1 items-center justify-center p-4 text-xs text-ink2">
            {loadError ? (
              <div className="max-w-md rounded-xl border border-statusDanger/35 bg-statusDanger/10 p-5 text-center text-statusDanger">
                <div className="font-semibold">{loadError}</div>
                <button
                  type="button"
                  onClick={() => setRefreshTick((t) => t + 1)}
                  className="mt-3 rounded-lg border border-statusDanger/50 px-3 py-1 font-semibold hover:bg-statusDanger hover:text-white"
                >
                  重新加载
                </button>
              </div>
            ) : (
              "正在载入 20 条产业全景拆解与实时热力数据…"
            )}
          </div>
        ) : (
          <div
            className={`grid min-h-0 flex-1 grid-cols-1 gap-3 overflow-y-auto p-3 lg:overflow-hidden ${
              drawerCollapsed ? "lg:grid-cols-1" : "lg:grid-cols-[minmax(520px,1.85fr)_minmax(320px,1fr)]"
            }`}
          >
            {/* CENTER: Interactive Photorealistic 2.5D / Geo Map / Macro Causal Stage */}
            <div className="flex min-h-0 flex-col gap-2">
              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-hairline bg-panel px-3.5 py-1.5 text-[11px]">
                <div className="flex flex-wrap items-center gap-2.5">
                  <span className="rounded bg-optic/15 px-1.5 py-0.5 text-[10px] font-bold text-optic">
                    {activeTrack.category_label || "写实实物拆解"}
                  </span>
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
                  <span className="font-mono-num hidden text-ink2 xl:inline">
                    成交 <b className="text-ink1">{safeNum(activeTrack.total_amount_yi).toFixed(0)}亿</b>
                  </span>
                </div>

                <div className="flex flex-wrap items-center gap-1.5">
                  {canEditActive && (
                    <button
                      type="button"
                      onClick={() => {
                        setEditingActive(true);
                        setFactoryOpen(true);
                      }}
                      className="flex items-center gap-1 rounded-full border border-gold/55 bg-gold/12 px-2.5 py-0.5 text-[10.5px] font-bold text-gold hover:bg-gold hover:text-slate-950"
                    >
                      <Pencil className="h-3 w-3" />
                      编辑图谱
                    </button>
                  )}

                  {activeTrack.laggard_part_name && activeTrack.laggard_part_lag_5d > 0 && (
                    <button
                      type="button"
                      onClick={() => {
                        const hit = activeTrack.parts.find((p) => p.code === activeTrack.laggard_part_code);
                        if (hit) setSelectedPartId(hit.part_id);
                      }}
                      className="flex items-center gap-1 rounded-full border border-optic/50 bg-optic/10 px-2.5 py-0.5 text-[10.5px] font-bold text-optic hover:bg-optic/20"
                    >
                      <Radar className="h-3 w-3" />
                      最滞涨埋伏：{activeTrack.laggard_part_code} {activeTrack.laggard_part_name}（落后{" "}
                      {activeTrack.laggard_part_lag_5d.toFixed(1)}%）
                    </button>
                  )}
                </div>
              </div>

              <div className="relative min-h-[420px] flex-1">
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

                {/* Floating Continuous Heatmap Color-Scale Legend */}
                <div
                  className={`pointer-events-none absolute bottom-3 left-3 z-20 w-52 rounded-lg border px-2.5 py-1.5 backdrop-blur-md ${
                    isDarkStage
                      ? "border-slate-700/80 bg-[#0A1324]/85 text-slate-200"
                      : "border-slate-300/80 bg-white/88 text-slate-700"
                  }`}
                >
                  <div className="text-[9.5px] font-bold">{legend.title}</div>
                  <div className="mt-1 h-2 w-full rounded-full" style={{ background: legend.gradientCss }} />
                  <div className="font-mono-num mt-0.5 flex justify-between text-[9px] opacity-85">
                    <span>{legend.labels[0]}</span>
                    <span>{legend.labels[1]}</span>
                    <span>{legend.labels[2]}</span>
                  </div>
                </div>
              </div>

              {/* Bottom Interactive Heat-Colored Weight Bar */}
              <div className="shrink-0 rounded-xl border border-hairline bg-panel px-3 py-2">
                <div className="mb-1 flex items-center justify-between text-[10px] text-ink2">
                  <span className="font-semibold text-ink1">
                    {activeTrack.weight_label || "单机价值量 / 成本占比参考"}（点击色块聚焦部位）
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
                        title={`${part.code} ${part.name} · 今日 ${fmtPct(part.pct_chg)} · 5日 ${fmtPct(part.cum_5d_pct)}`}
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

            {/* RIGHT: 5-Day Verified Constituent Stock Drawer */}
            {!drawerCollapsed && (
              <AnatomyStockDrawer
                part={activePart}
                trackName={activeTrack.name}
                disclaimer={payload?.cost_disclaimer ?? ""}
                sopPicks={sopPicks}
                onSelectStock={(sym, q) =>
                  selectStock(sym, true, {
                    title: `${activeTrack.name} · ${activePart?.name ?? "细分标的"}`,
                    items: q ?? [],
                  })
                }
                onAddToPlan={handleAddToPlan}
              />
            )}
          </div>
        )}
      </div>

      {/* Dynamic AI Emerging Concept Track Factory & Live Editor */}
      <AtlasTrackFactoryModal
        open={factoryOpen}
        onOpenChange={setFactoryOpen}
        tradeDate={tradeDate}
        initialConcept={factoryPreset.concept}
        initialCatalyst={factoryPreset.catalyst}
        editingTrack={editingActive ? activeTrack : null}
        onSaved={(newKey) => {
          setSelectedTrack(newKey);
          setSelectedPartId(null);
          setRefreshTick((t) => t + 1);
        }}
        onDeleted={() => {
          setSelectedTrack("humanoid_robot");
          setSelectedPartId(null);
          setRefreshTick((t) => t + 1);
        }}
      />
    </div>
  );
}
