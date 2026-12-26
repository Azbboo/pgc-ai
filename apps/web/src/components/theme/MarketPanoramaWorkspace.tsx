"use client";

import dynamic from "next/dynamic";
import { useEffect } from "react";
import { useSearchParams } from "next/navigation";
import { Compass, Flame, Layers, Network } from "lucide-react";
import { EchelonWorkspace } from "@/components/echelon/EchelonWorkspace";
import { UnderlineTabs, type UnderlineTabItem } from "@/components/shared/UnderlineTabs";
import { WorkspaceRouteSkeleton } from "@/components/shared/WorkspaceBootLoader";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { InvalidDay } from "./DiscoveryDay";
import { SubthemeCrossMarketView } from "./SubthemeCrossMarketView";
import { ThemeRadarWorkstation } from "./ThemeRadarWorkstation";
import { dayIsValid, readTheme, setFilters } from "./discoveryRoute";

export type PanoramaTab = "mainline" | "subtheme" | "echelon" | "atlas";

const AtlasWorkspace = dynamic(
  () => import("@/components/atlas/AtlasWorkspace").then((m) => m.AtlasWorkspace),
  {
    ssr: false,
    loading: () => <WorkspaceRouteSkeleton variant="split" label="正在载入产业全景" />,
  }
);

export const PANORAMA_TAB_DEFS = [
  { key: "mainline", label: "主线热力与榜单", tone: "up" },
  { key: "subtheme", label: "细分对标与潜伏", tone: "gold" },
  { key: "echelon", label: "连板梯队与异动", tone: "optic" },
  { key: "atlas", label: "产业全景", tone: "optic" },
] as const;

const PANORAMA_ICONS = {
  mainline: Flame,
  subtheme: Compass,
  echelon: Layers,
  atlas: Network,
} as const;

function buildPanoramaTabs(): UnderlineTabItem<PanoramaTab>[] {
  return PANORAMA_TAB_DEFS.map(({ key, label, tone }) => {
    const Icon = PANORAMA_ICONS[key];
    return { key, label, tone, icon: <Icon size={14} /> };
  });
}

export function resolvePanoramaTab(params: Pick<URLSearchParams, "get">, showSubtheme: boolean): PanoramaTab {
  const panel = params.get("panel");
  const tab = params.get("tab");
  if (panel === "echelon" || tab === "echelon") return "echelon";
  if (panel === "atlas" || tab === "atlas") return "atlas";
  if (showSubtheme || panel === "subtheme" || tab === "subtheme") return "subtheme";
  return "mainline";
}

export function MarketPanoramaWorkspace() {
  const params = useSearchParams();
  const config = readTheme(params);
  const activeTab = resolvePanoramaTab(params, config.showSubtheme);
  const targetThemeQuery = useTerminalStore((s) => s.targetThemeQuery);
  const consumeTargetThemeQuery = useTerminalStore((s) => s.consumeTargetThemeQuery);

  useEffect(() => {
    if (!targetThemeQuery) return;
    setFilters({
      level: "CONCEPT",
      track: null,
      pick: null,
      q: targetThemeQuery,
      sector: null,
      subtheme: null,
      tab: null,
      part: null,
      panel: "detail",
      day: null,
    });
    consumeTargetThemeQuery();
  }, [targetThemeQuery, consumeTargetThemeQuery]);

  function switchTab(next: PanoramaTab) {
    if (next === activeTab) return;
    if (next === "mainline") {
      setFilters({ panel: null, subtheme: null, sector: null, tab: null, track: null, part: null });
    } else if (next === "subtheme") {
      setFilters({ panel: "subtheme", subtheme: null, sector: null, tab: null, track: null, part: null });
    } else if (next === "echelon") {
      setFilters({ panel: "echelon", subtheme: null, sector: null, tab: null, track: null, part: null });
    } else {
      setFilters({ panel: "atlas", subtheme: null, sector: null, tab: null, track: null, part: null });
    }
  }

  const badDay = (activeTab === "mainline" || activeTab === "subtheme") && Boolean(config.day) && !dayIsValid(config.day);

  return (
    <div
      data-panorama-tab={activeTab}
      className="pgc-workspace-frame flex h-full min-h-0 flex-col overflow-hidden bg-app"
    >
      <UnderlineTabs<PanoramaTab>
        ariaLabel="市场全景主视图"
        items={buildPanoramaTabs()}
        activeKey={activeTab}
        onChange={switchTab}
        className="shrink-0 border-b border-hairline bg-panel"
      />
      <div className="flex min-h-0 flex-1 flex-col overflow-hidden">
        {badDay ? (
          <InvalidDay reset={() => setFilters({ day: null })} />
        ) : activeTab === "subtheme" ? (
          <SubthemeCrossMarketView {...config} embedded />
        ) : activeTab === "echelon" ? (
          <EchelonWorkspace />
        ) : activeTab === "atlas" ? (
          <AtlasWorkspace />
        ) : (
          <ThemeRadarWorkstation embedded />
        )}
      </div>
    </div>
  );
}
