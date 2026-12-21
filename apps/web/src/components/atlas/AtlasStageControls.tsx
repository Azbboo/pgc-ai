import { Moon, PanelRightClose, PanelRightOpen, Sun } from "lucide-react";
import type { AtlasColorMode } from "@/types/terminal";
import { ATLAS_COLOR_MODES } from "./atlasHeatmap";

const compactLabels: Record<AtlasColorMode, string> = {
  today_pct: "当日",
  cum_5d: "5日",
  laggard_ambush: "滞涨",
  structural: "原色",
};

interface Props {
  mode: AtlasColorMode;
  setMode: (mode: AtlasColorMode) => void;
  light: boolean;
  toggleLight?: () => void;
  collapsed: boolean;
  toggleDrawer: () => void;
}

export function AtlasStageControls({ mode, setMode, light, toggleLight, collapsed, toggleDrawer }: Props) {
  const stageLabel = light ? "深色图" : "浅色图";
  const drawerLabel = collapsed ? "展开标的" : "超宽全景";
  return (
    <>
      <div
        role="group"
        aria-label="图谱着色"
        className="ml-auto flex min-w-0 divide-x divide-hairline overflow-x-auto rounded-subtle border border-hairline bg-rail text-[11px] [scrollbar-width:none]"
      >
        {ATLAS_COLOR_MODES.map(({ key, desc, shortLabel }) => (
          <button
            key={key}
            type="button"
            title={desc}
            aria-label={shortLabel}
            aria-pressed={mode === key}
            onClick={() => setMode(key)}
            className="h-6 shrink-0 whitespace-nowrap px-1 sm:px-1.5 text-ink2 hover:text-ink1 aria-pressed:bg-optic/10 aria-pressed:font-semibold aria-pressed:text-optic xl:px-2"
          >
            <span className="sm:hidden">{compactLabels[key]}</span>
            <span className="hidden sm:inline">{shortLabel}</span>
          </button>
        ))}
      </div>
      {toggleLight && (
        <button
          type="button"
          onClick={toggleLight}
          aria-label={stageLabel}
          title={stageLabel}
          className="desk-button shrink-0"
        >
          {light ? <Moon size={14} className="text-optic" /> : <Sun size={14} className="text-gold" />}
          <span className="hidden 2xl:inline">{stageLabel}</span>
        </button>
      )}
      <button
        type="button"
        onClick={toggleDrawer}
        aria-label={drawerLabel}
        title={drawerLabel}
        aria-expanded={!collapsed}
        className="hidden h-7 shrink-0 items-center gap-1 rounded-subtle px-1.5 text-ink2 hover:bg-subtle hover:text-ink1 lg:flex"
      >
        {collapsed ? <PanelRightOpen size={14} className="text-optic" /> : <PanelRightClose size={14} />}
        <span className="hidden xl:inline">{drawerLabel}</span>
      </button>
    </>
  );
}
