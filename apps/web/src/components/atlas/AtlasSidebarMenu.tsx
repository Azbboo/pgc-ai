"use client";

import { useMemo, useState } from "react";
import {
  Atom,
  Bot,
  Box,
  Brain,
  Building2,
  Cable,
  Car,
  ChevronDown,
  ChevronRight,
  CloudRain,
  Coins,
  Compass,
  Cpu,
  Flame,
  FlaskConical,
  FolderHeart,
  Gem,
  Glasses,
  Globe2,
  Landmark,
  PanelLeftClose,
  PanelLeftOpen,
  Plane,
  Plus,
  Radar,
  Rocket,
  Scale,
  Search,
  ShieldCheck,
  Ship,
  Sparkles,
  X,
  Zap,
} from "lucide-react";
import { safeNum } from "@/components/deduction/DiffusionCards";
import { fmtPct } from "@/lib/formatters";
import type {
  AnatomyTrackKey,
  AnatomyTrackKind,
  AnatomyTrackSummary,
  EmergingRadarItem,
} from "@/types/terminal";

export const TRACK_ICON_MAP: Record<string, typeof Cpu> = {
  humanoid_robot: Box,
  ai_compute_rack: Cpu,
  commercial_aerospace: Rocket,
  semiconductor_fab: Zap,
  solid_state_battery: Flame,
  low_altitude_evtol: Plane,
  autonomous_driving: Car,
  nuclear_fusion: Atom,
  ai_edge_devices: Glasses,
  bci_med_robot: Brain,
  uhv_smart_grid: Cable,
  el_nino_climate: CloudRain,
  red_sea_geopolitics: Ship,
  global_minerals_map: Gem,
  tariff_substitution_map: Scale,
  fed_rate_cut_cycle: Landmark,
  ai_agent_apps: Bot,
  ma_debt_soe_reform: Building2,
  chemical_price_cycle: FlaskConical,
  stablecoin_crossborder_pay: Coins,
  post_quantum_crypto: ShieldCheck,
};

export const ATLAS_CATEGORY_GROUPS: {
  kind: AnatomyTrackKind;
  label: string;
  icon: typeof Cpu;
  accentClass: string;
}[] = [
  { kind: "hardware_3d", label: "写实实物拆解", icon: Box, accentClass: "text-optic" },
  { kind: "geo_map", label: "地理与地缘地图", icon: Globe2, accentClass: "text-gold" },
  { kind: "macro_flow", label: "宏观与热门题材", icon: Compass, accentClass: "text-purple-400" },
];

interface AtlasSidebarMenuProps {
  tracks: AnatomyTrackSummary[];
  emergingRadar?: EmergingRadarItem[];
  activeTrackKey: AnatomyTrackKey;
  collapsed: boolean;
  onToggleCollapse: () => void;
  onSelectTrack: (key: AnatomyTrackKey) => void;
  onOpenFactory: (preset?: { concept?: string; catalyst?: string }) => void;
}

/**
 * Collapsible Left Grouped Directory Menu for `/atlas`「产业全景」:
 * - Instant search + prominent 「+ AI 拆解新题材」 entry
 * - Auto-surfaced 「今日异动领涨」 Top-3 live spotlight
 * - Live 「未收录异动雷达」 surfacing hot A-share themes not yet in the catalog (1-click AI build)
 * - Private 「我的自建题材」 group + 3 collapsible curated groups (Hardware · Geo Maps · Macro/Themes)
 */
export function AtlasSidebarMenu({
  tracks,
  emergingRadar = [],
  activeTrackKey,
  collapsed,
  onToggleCollapse,
  onSelectTrack,
  onOpenFactory,
}: AtlasSidebarMenuProps) {
  const [query, setQuery] = useState("");
  const [openGroups, setOpenGroups] = useState<Record<string, boolean>>({
    user: true,
    hardware_3d: true,
    geo_map: true,
    macro_flow: true,
  });

  const normalizedQuery = query.trim().toLowerCase();

  const topMovers = useMemo(() => {
    return [...tracks]
      .sort((a, b) => {
        const scoreB = safeNum(b.pct_chg) + safeNum(b.zt_count) * 1.35;
        const scoreA = safeNum(a.pct_chg) + safeNum(a.zt_count) * 1.35;
        return scoreB - scoreA;
      })
      .slice(0, 3);
  }, [tracks]);

  const filteredTracks = useMemo(() => {
    if (!normalizedQuery) return tracks;
    return tracks.filter(
      (t) =>
        t.name.toLowerCase().includes(normalizedQuery) ||
        t.short_name.toLowerCase().includes(normalizedQuery) ||
        (t.category_label ?? "").toLowerCase().includes(normalizedQuery)
    );
  }, [tracks, normalizedQuery]);

  const userTracks = useMemo(() => tracks.filter((t) => t.source === "user"), [tracks]);
  const sharedTracks = useMemo(() => tracks.filter((t) => t.source !== "user"), [tracks]);

  const groupedTracks = useMemo(() => {
    return ATLAS_CATEGORY_GROUPS.map((g) => ({
      ...g,
      items: sharedTracks.filter((t) => (t.kind ?? "hardware_3d") === g.kind),
    }));
  }, [sharedTracks]);

  const toggleGroup = (key: string) => {
    setOpenGroups((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  if (collapsed) {
    return (
      <aside className="hidden w-[48px] shrink-0 flex-col items-center border-r border-hairline bg-rail py-2 lg:flex">
        <button
          type="button"
          onClick={onToggleCollapse}
          title="展开赛道目录"
          className="mb-1.5 flex h-7 w-7 items-center justify-center rounded-md border border-hairline bg-panel text-ink2 transition-colors hover:border-optic/60 hover:text-optic"
        >
          <PanelLeftOpen className="h-3.5 w-3.5" />
        </button>

        <button
          type="button"
          onClick={() => onOpenFactory()}
          title="AI 拆解新题材"
          className="mb-2 flex h-7 w-7 items-center justify-center rounded-md border border-gold/50 bg-gold/15 text-gold transition-colors hover:bg-gold hover:text-slate-950"
        >
          <Plus className="h-3.5 w-3.5" />
        </button>

        <div className="flex w-full flex-1 flex-col items-center gap-1 overflow-y-auto px-1">
          {tracks.map((t) => {
            const Icon = TRACK_ICON_MAP[t.track_key] ?? (t.kind === "geo_map" ? Globe2 : Compass);
            const active = activeTrackKey === t.track_key;
            return (
              <button
                key={t.track_key}
                type="button"
                title={`${t.name} · 今日 ${fmtPct(t.pct_chg)}${t.zt_count > 0 ? ` · ${t.zt_count}板` : ""}`}
                onClick={() => onSelectTrack(t.track_key)}
                className={`relative flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border transition-all ${
                  active
                    ? "border-optic/75 bg-optic/15 text-optic shadow-sm"
                    : "border-transparent text-ink2 hover:border-hairline hover:bg-panel hover:text-ink1"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {t.zt_count > 0 && (
                  <span className="absolute right-1 top-1 h-1.5 w-1.5 rounded-full bg-up" />
                )}
              </button>
            );
          })}
        </div>
      </aside>
    );
  }

  return (
    <aside className="flex w-[244px] shrink-0 flex-col border-r border-hairline bg-panel text-xs">
      {/* Top Search Bar + Collapse + AI New Track Factory Trigger */}
      <div className="shrink-0 space-y-1.5 border-b border-hairline px-2.5 py-2">
        <div className="flex items-center gap-1.5">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-2 top-1/2 h-3 w-3 -translate-y-1/2 text-ink3" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder={`搜赛道/题材（共${tracks.length}条）`}
              className="w-full rounded-md border border-hairline bg-subtle/70 py-1 pl-6 pr-6 text-[11px] text-ink1 placeholder:text-ink3 focus:border-optic focus:outline-none"
            />
            {query && (
              <button
                type="button"
                onClick={() => setQuery("")}
                className="absolute right-1.5 top-1/2 -translate-y-1/2 text-ink3 hover:text-ink1"
              >
                <X className="h-3 w-3" />
              </button>
            )}
          </div>
          <button
            type="button"
            onClick={onToggleCollapse}
            title="收起赛道目录（超宽视角）"
            className="hidden h-7 w-7 shrink-0 items-center justify-center rounded-md border border-hairline bg-subtle/60 text-ink2 transition-colors hover:border-optic/60 hover:text-ink1 lg:flex"
          >
            <PanelLeftClose className="h-3.5 w-3.5" />
          </button>
        </div>

        <button
          type="button"
          onClick={() => onOpenFactory()}
          className="flex w-full items-center justify-center gap-1.5 rounded-lg border border-gold/55 bg-gold/12 px-2.5 py-1.5 text-[11px] font-bold text-gold transition-colors hover:bg-gold hover:text-slate-950"
        >
          <Sparkles className="h-3.5 w-3.5" />
          AI 拆解新题材 / 自建图谱
        </button>
      </div>

      {/* Scrollable Directory Tree */}
      <div className="min-h-0 flex-1 space-y-2.5 overflow-y-auto px-2 py-2">
        {normalizedQuery ? (
          <div className="space-y-1">
            <div className="px-1.5 text-[10px] font-semibold text-ink3">
              搜索命中（{filteredTracks.length}）
            </div>
            {filteredTracks.length === 0 ? (
              <div className="space-y-2 rounded-lg border border-dashed border-hairline px-3 py-5 text-center text-[11px] text-ink3">
                <div>未收录「{query}」相关图谱</div>
                <button
                  type="button"
                  onClick={() => onOpenFactory({ concept: query.trim() })}
                  className="inline-flex items-center gap-1 rounded-md bg-gold/15 px-2.5 py-1 text-[10.5px] font-bold text-gold hover:bg-gold hover:text-slate-950"
                >
                  <Sparkles className="h-3 w-3" />
                  立即 AI 拆解「{query.trim().slice(0, 8)}」
                </button>
              </div>
            ) : (
              filteredTracks.map((t) => (
                <TrackMenuRow
                  key={`q_${t.track_key}`}
                  track={t}
                  active={activeTrackKey === t.track_key}
                  onClick={() => onSelectTrack(t.track_key)}
                />
              ))
            )}
          </div>
        ) : (
          <>
            {/* Today's Top-3 Movers Spotlight */}
            {topMovers.length > 0 && (
              <div className="rounded-lg border border-up/25 bg-up/[0.04] p-1.5">
                <div className="mb-1 flex items-center justify-between px-1 text-[10px] font-bold text-up">
                  <span className="flex items-center gap-1">
                    <Sparkles className="h-3 w-3" />
                    今日异动领涨
                  </span>
                  <span className="font-mono-num text-[9px] text-ink3">涨幅+涨停</span>
                </div>
                <div className="space-y-0.5">
                  {topMovers.map((t, idx) => (
                    <TrackMenuRow
                      key={`hot_${t.track_key}`}
                      track={t}
                      active={activeTrackKey === t.track_key}
                      rankBadge={`#${idx + 1}`}
                      onClick={() => onSelectTrack(t.track_key)}
                    />
                  ))}
                </div>
              </div>
            )}

            {/* Unmapped Emerging Theme Radar */}
            {emergingRadar.length > 0 && (
              <div className="rounded-lg border border-gold/30 bg-gold/[0.05] p-1.5">
                <div className="mb-1 flex items-center justify-between px-1 text-[10px] font-bold text-gold">
                  <span className="flex items-center gap-1">
                    <Radar className="h-3 w-3" />
                    未收录异动新题材
                  </span>
                  <span className="text-[9px] text-ink3">点按AI建图</span>
                </div>
                <div className="flex flex-wrap gap-1">
                  {emergingRadar.slice(0, 4).map((item) => (
                    <button
                      key={item.theme_name}
                      type="button"
                      title={item.catalyst_note || `点击用 AI 一键拆解「${item.theme_name}」`}
                      onClick={() =>
                        onOpenFactory({
                          concept: item.theme_name,
                          catalyst: item.catalyst_note,
                        })
                      }
                      className="flex items-center gap-1 rounded-md border border-gold/35 bg-panel px-1.5 py-0.5 text-[10px] font-semibold text-ink1 transition-colors hover:border-gold hover:text-gold"
                    >
                      <Plus className="h-2.5 w-2.5 text-gold" />
                      <span>{item.theme_name}</span>
                      <span
                        className={`font-mono-num text-[9.5px] font-bold ${
                          safeNum(item.pct_chg) >= 0 ? "text-up" : "text-down"
                        }`}
                      >
                        {fmtPct(item.pct_chg)}
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            )}

            {/* Private User Tracks Group (only visible when user has saved tracks) */}
            {userTracks.length > 0 && (
              <div className="space-y-0.5">
                <button
                  type="button"
                  onClick={() => toggleGroup("user")}
                  className="flex w-full items-center justify-between rounded-md px-1.5 py-1 text-[10.5px] font-bold text-ink2 transition-colors hover:bg-subtle/70 hover:text-ink1"
                >
                  <span className="flex items-center gap-1.5">
                    {openGroups.user ? (
                      <ChevronDown className="h-3 w-3 text-ink3" />
                    ) : (
                      <ChevronRight className="h-3 w-3 text-ink3" />
                    )}
                    <FolderHeart className="h-3 w-3 text-emerald-400" />
                    <span>我的自建题材</span>
                  </span>
                  <span className="font-mono-num rounded bg-subtle px-1.5 py-0.5 text-[9.5px] font-semibold text-ink3">
                    {userTracks.length}
                  </span>
                </button>
                {openGroups.user && (
                  <div className="space-y-0.5 pl-1">
                    {userTracks.map((t) => (
                      <TrackMenuRow
                        key={t.track_key}
                        track={t}
                        active={activeTrackKey === t.track_key}
                        onClick={() => onSelectTrack(t.track_key)}
                      />
                    ))}
                  </div>
                )}
              </div>
            )}

            {/* 3 Collapsible Category Groups */}
            {groupedTracks.map((group) => {
              const GroupIcon = group.icon;
              const isOpen = openGroups[group.kind];
              return (
                <div key={group.kind} className="space-y-0.5">
                  <button
                    type="button"
                    onClick={() => toggleGroup(group.kind)}
                    className="flex w-full items-center justify-between rounded-md px-1.5 py-1 text-[10.5px] font-bold text-ink2 transition-colors hover:bg-subtle/70 hover:text-ink1"
                  >
                    <span className="flex items-center gap-1.5">
                      {isOpen ? (
                        <ChevronDown className="h-3 w-3 text-ink3" />
                      ) : (
                        <ChevronRight className="h-3 w-3 text-ink3" />
                      )}
                      <GroupIcon className={`h-3 w-3 ${group.accentClass}`} />
                      <span>{group.label}</span>
                    </span>
                    <span className="font-mono-num rounded bg-subtle px-1.5 py-0.5 text-[9.5px] font-semibold text-ink3">
                      {group.items.length}
                    </span>
                  </button>

                  {isOpen && (
                    <div className="space-y-0.5 pl-1">
                      {group.items.map((t) => (
                        <TrackMenuRow
                          key={t.track_key}
                          track={t}
                          active={activeTrackKey === t.track_key}
                          onClick={() => onSelectTrack(t.track_key)}
                        />
                      ))}
                    </div>
                  )}
                </div>
              );
            })}
          </>
        )}
      </div>

      {/* Footer Status */}
      <div className="flex shrink-0 items-center justify-between border-t border-hairline bg-rail/60 px-3 py-1.5 text-[10px] text-ink3">
        <span>共 {tracks.length} 条全景图谱</span>
        <span>实时热力联动</span>
      </div>
    </aside>
  );
}

function TrackMenuRow({
  track,
  active,
  rankBadge,
  onClick,
}: {
  track: AnatomyTrackSummary;
  active: boolean;
  rankBadge?: string;
  onClick: () => void;
}) {
  const Icon = TRACK_ICON_MAP[track.track_key] ?? (track.kind === "geo_map" ? Globe2 : Compass);
  const up = safeNum(track.pct_chg) >= 0;
  return (
    <button
      type="button"
      onClick={onClick}
      className={`group flex w-full items-center justify-between gap-1.5 rounded-md border-l-2 px-2 py-1.5 text-left transition-all ${
        active
          ? "border-l-optic bg-optic/12 text-optic font-bold"
          : "border-l-transparent text-ink2 hover:bg-subtle/80 hover:text-ink1"
      }`}
    >
      <div className="flex min-w-0 items-center gap-1.5">
        {rankBadge ? (
          <span className="font-mono-num w-4 shrink-0 text-[9.5px] font-extrabold text-up">
            {rankBadge}
          </span>
        ) : (
          <Icon className={`h-3.5 w-3.5 shrink-0 ${active ? "text-optic" : "text-ink3 group-hover:text-ink2"}`} />
        )}
        <span className="truncate text-[11px]">{track.short_name}</span>
        {track.source === "public" && (
          <span className="shrink-0 rounded bg-gold/15 px-1 text-[8.5px] font-bold text-gold">新</span>
        )}
      </div>

      <div className="flex shrink-0 items-center gap-1">
        {track.zt_count > 0 && (
          <span className="font-mono-num rounded bg-up/15 px-1 text-[9px] font-bold text-up">
            {track.zt_count}板
          </span>
        )}
        <span
          className={`font-mono-num w-[44px] text-right text-[10.5px] font-bold ${
            up ? "text-up" : "text-down"
          }`}
        >
          {fmtPct(track.pct_chg)}
        </span>
      </div>
    </button>
  );
}
