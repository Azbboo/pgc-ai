"use client";

import { useId } from "react";
import { LayoutGroup, m } from "motion/react";
import { MOTION_TRANSITIONS } from "@/lib/motionPresets";
import { useMotionGuard } from "@/lib/useMotionGuard";
import { useRealtimeTickStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { RightPaneTab } from "@/types/terminal";
import { CopilotSpark } from "./CopilotStart";

const TABS = [
  { id: "copilot", label: "AI 副驾驶", title: "个股解读与问答" },
  { id: "intel", label: "情报", title: "龙虎舆情" },
  { id: "radar", label: "雷达", title: "异动雷达" },
  { id: "rules", label: "盯盘", title: "盯盘规则" },
] as const;

export function CopilotTabsBar({ active, id }: { active: RightPaneTab; id: string }) {
  const setRightTab = useTerminalStore((s) => s.setRightTab);
  const count = useRealtimeTickStore((s) => s.ruleAlerts.length);
  const railId = useId();
  const { hydrated, reducedMotion, themeSwitching } = useMotionGuard();
  const railActive = hydrated && !reducedMotion;

  const tablist = (
    <div
      role="tablist"
      aria-label="个股工具"
      data-motion-rail={railActive ? "true" : undefined}
      className="grid h-9 shrink-0 grid-cols-[1.65fr_1fr_1fr_1fr] gap-0.5 border-b border-hairline px-1 text-[13px]"
    >
      {TABS.map((tab, index) => {
        const isSelected = active === tab.id;
        return (
          <button
            key={tab.id}
            type="button"
            role="tab"
            title={tab.title}
            id={id + tab.id}
            aria-controls={id + "-panel"}
            tabIndex={isSelected ? 0 : -1}
            aria-selected={isSelected}
            onClick={() => setRightTab(tab.id)}
            onKeyDown={(event) => {
              const next = {
                ArrowLeft: (index + TABS.length - 1) % TABS.length,
                ArrowRight: (index + 1) % TABS.length,
                Home: 0,
                End: TABS.length - 1,
              }[event.key];
              if (next == null) return;
              event.preventDefault();
              setRightTab(TABS[next].id);
              document.getElementById(id + TABS[next].id)?.focus();
            }}
            className={`relative flex items-center justify-center gap-1 whitespace-nowrap transition-colors ${
              isSelected ? "font-semibold text-optic" : "font-medium text-ink2 hover:text-ink1"
            }`}
          >
            {tab.id === "copilot" && <CopilotSpark size={14} />}
            {tab.label}
            {tab.id === "rules" && count > 0 && (
              <span
                aria-label={`${count}条提醒`}
                className="font-mono-num absolute -right-0.5 top-0.5 rounded-subtle bg-statusDanger/15 px-1 text-[11px] leading-4 text-ink1"
              >
                {count}
              </span>
            )}
            {isSelected && railActive && (
              <m.span
                aria-hidden="true"
                layoutId={`copilot-underline-${railId}`}
                transition={themeSwitching ? MOTION_TRANSITIONS.instant : MOTION_TRANSITIONS.rail}
                className="pointer-events-none absolute inset-x-2 bottom-0 h-[2px] rounded-t-[2px] bg-optic"
              />
            )}
          </button>
        );
      })}
    </div>
  );

  return railActive ? <LayoutGroup id={`copilot-tabs-${railId}`}>{tablist}</LayoutGroup> : tablist;
}
