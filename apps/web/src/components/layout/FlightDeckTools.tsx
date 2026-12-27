"use client";

import {
  ArrowUpRight,
  BriefcaseBusiness,
  ChevronDown,
  CopyPlus,
  History,
  Keyboard,
  ReceiptText,
  RotateCcw,
  Settings,
} from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { LayoutPresets } from "./LayoutPresets";
import { ResearchShortcuts } from "./WorkspacePreferences";
import type { WorkspaceControls } from "./WorkspaceTabs";
import css from "./FlightDeckBar.module.css";

export function FlightDeckTools({
  current,
  newWindow,
  duplicate,
  restore,
  onOpenQuickFill,
}: WorkspaceControls & { onOpenQuickFill?: () => void }) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const hideSymbols = useTerminalStore((s) => s.hideSymbols);
  const hidden = useTerminalStore((s) => s.hideSymbols || s.hideResearch || s.privacyMode);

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
          className={`glass-surface pgc-pop-in absolute right-0 top-[calc(100%+5px)] z-50 max-h-[calc(100dvh-124px)] w-[280px] overflow-y-auto rounded-lg border border-line-strong p-1.5 shadow-2xl ${css.toolbox}`}
          onClick={close}
        >
          <section>
            <h3>常用工具</h3>
            {onOpenQuickFill && (
              <button type="button" onClick={onOpenQuickFill}>
                <ReceiptText size={14} />
                速记成交 (B)
              </button>
            )}
            {!hideSymbols && (
              <button
                type="button"
                onClick={() => useTerminalStore.getState().openDrillModal({ mode: "random" })}
              >
                <History size={14} />
                K 线盲测练盘
              </button>
            )}
            <button type="button" onClick={() => useTerminalStore.getState().setSettingsModalOpen(true)}>
              <Settings size={14} />
              外观与偏好
            </button>
            <button type="button" onClick={() => useTerminalStore.getState().setShortcutsHelpOpen(true)}>
              <Keyboard size={14} />
              快捷键指南 (?)
            </button>
          </section>
          {current.activeView === "watch" && (
            <section onClick={(event) => event.stopPropagation()}>
              <h3>布局预设</h3>
              <div className="px-1 py-0.5">
                <LayoutPresets onApply={close} />
              </div>
            </section>
          )}
          <section>
            <h3>工作台标签</h3>
            {newWindow && (
              <>
                <button type="button" onClick={duplicate}>
                  <CopyPlus size={14} />
                  新建工作标签
                </button>
                <a href={newWindow} target="_blank" rel="noopener noreferrer">
                  <ArrowUpRight size={14} />
                  在新窗口打开
                </a>
              </>
            )}
            {restore && (
              <button type="button" onClick={restore}>
                <RotateCcw size={14} />
                恢复上个标签
              </button>
            )}
          </section>
          {current.activeView === "watch" && !hidden && (
            <div className="flex">
              <ResearchShortcuts />
            </div>
          )}
        </div>
      )}
    </div>
  );
}
