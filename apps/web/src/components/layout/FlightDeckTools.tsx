"use client";

import { IntentLink } from "./IntentLink";
import { ArrowUpRight, BriefcaseBusiness, ChevronDown, CopyPlus, Keyboard, RotateCcw, Settings } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { isUsView } from "@/lib/routes";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { TOOLBOX_GROUPS, toolHref } from "./flightDeckModel";
import { ResearchShortcuts } from "./WorkspacePreferences";
import { NavModeSwitch } from "./NavModeSwitch";
import type { WorkspaceControls } from "./WorkspaceTabs";
import css from "./FlightDeckBar.module.css";

export function FlightDeckTools({ current, newWindow, duplicate, restore }: WorkspaceControls) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const domestic = !isUsView(current.activeView);
  const hidden = useTerminalStore((s) => s.hideSymbols);

  useEffect(() => {
    if (!open) return;
    const outside = (event: PointerEvent) => {
      if (!box.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", outside);
    return () => document.removeEventListener("pointerdown", outside);
  }, [open]);

  function close() {
    setOpen(false);
    trigger.current?.focus({ preventScroll: true });
  }

  return (
    <div
      className="relative shrink-0"
      ref={box}
      onBlur={(event) => {
        if (!event.currentTarget.contains(event.relatedTarget)) setOpen(false);
      }}
      onKeyDown={(event) => {
        if (open && event.key === "Escape") {
          event.preventDefault();
          event.stopPropagation();
          close();
        }
      }}
    >
      <button
        type="button"
        ref={trigger}
        className="desk-button"
        aria-label="更多工具箱"
        aria-expanded={open}
        onClick={(event) => {
          event.currentTarget.focus({ preventScroll: true });
          setOpen(!open);
        }}
      >
        <BriefcaseBusiness size={14} />
        <span className={css.toolLabel}>工具箱</span>
        <ChevronDown size={12} className={open ? "rotate-180" : ""} />
      </button>
      {open && (
        <div
          className={`glass-surface pgc-pop-in absolute right-0 top-[calc(100%+5px)] z-50 max-h-[calc(100dvh-124px)] w-[302px] overflow-y-auto rounded-lg border border-line-strong p-1.5 shadow-2xl ${css.toolbox}`}
          onClick={close}
        >
          {domestic && TOOLBOX_GROUPS.map((group) => (
            <section key={group.title}>
              <h3>{group.title}</h3>
              {group.items.map(({ href, label }) => (
                <IntentLink key={href} href={toolHref(href, hidden ? null : current.activeSymbol)}>
                  {label}
                </IntentLink>
              ))}
            </section>
          ))}
          <section>
            <h3>工作台操作</h3>
            <NavModeSwitch />
            {newWindow && (
              <>
                <button onClick={duplicate}><CopyPlus size={14} />新建工作标签</button>
                <a href={newWindow} target="_blank" rel="noopener noreferrer">
                  <ArrowUpRight size={14} />在新窗口打开
                </a>
              </>
            )}
            <button onClick={() => useTerminalStore.getState().setShortcutsHelpOpen(true)}>
              <Keyboard size={14} />快捷键指南 (?)
            </button>
            <button onClick={() => useTerminalStore.getState().setSettingsModalOpen(true)}>
              <Settings size={14} />看盘偏好设置
            </button>
            {restore && <button onClick={restore}><RotateCcw size={14} />恢复上个标签</button>}
          </section>
          {current.activeView === "watch" && !hidden && (
            <div className="flex"><ResearchShortcuts /></div>
          )}
        </div>
      )}
    </div>
  );
}
