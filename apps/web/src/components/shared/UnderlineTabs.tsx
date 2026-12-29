"use client";

import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { LayoutGroup, m } from "motion/react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { MOTION_TRANSITIONS } from "@/lib/motionPresets";
import { useMotionGuard } from "@/lib/useMotionGuard";
import style from "./DeskTabs.module.css";

export type UnderlineTabTone = "optic" | "up" | "gold" | "purple";

export interface UnderlineTabItem<T extends string = string> {
  key: T;
  label: string;
  icon?: ReactNode;
  badge?: string | number | null;
  tone?: UnderlineTabTone;
  title?: string;
}

interface UnderlineTabsProps<T extends string = string> {
  items: UnderlineTabItem<T>[];
  activeKey: T;
  onChange: (key: T) => void;
  ariaLabel: string;
  size?: "sm" | "md" | "inline";
  leftSlot?: ReactNode;
  rightSlot?: ReactNode;
  className?: string;
}

export function UnderlineTabs<T extends string = string>({
  items,
  activeKey,
  onChange,
  ariaLabel,
  size = "md",
  leftSlot,
  rightSlot,
  className = "",
}: UnderlineTabsProps<T>) {
  const strip = useRef<HTMLDivElement>(null);
  const railId = useId();
  const { hydrated, reducedMotion, themeSwitching } = useMotionGuard();
  const railActive = hydrated && !reducedMotion;
  const [edges, setEdges] = useState(0);
  const signature = items.map((item) => item.key).join("/");
  useEffect(() => {
    const node = strip.current;
    if (!node) return;
    const measure = () => {
      const end = node.scrollWidth - node.clientWidth;
      setEdges((node.scrollLeft > 1 ? 1 : 0) | (end > node.scrollLeft + 1 ? 2 : 0));
    };
    function reveal() {
      const current = strip.current;
      const selected = current?.querySelector<HTMLElement>('[aria-selected="true"]');
      if (!current || !selected || !current.clientWidth) return;
      const delta = selected.getBoundingClientRect().left - current.getBoundingClientRect().left;
      const right = delta + selected.offsetWidth - current.clientWidth;
      if (delta < 32) current.scrollLeft += delta - 32;
      else if (right > -32) current.scrollLeft += right + 32;
      measure();
    }
    const observer = new ResizeObserver(reveal);
    observer.observe(node);
    for (const child of node.children) observer.observe(child);
    node.addEventListener("scroll", measure, { passive: true });
    reveal();
    return () => {
      observer.disconnect();
      node.removeEventListener("scroll", measure);
    };
  }, [activeKey, signature]);

  const move = (direction: number) => {
    const node = strip.current;
    if (!node) return;
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    node.scrollBy({
      left: direction * Math.max(80, node.clientWidth - 80),
      behavior: reduced ? "instant" : "smooth",
    });
  };

  return (
    <div className={style.row + " " + className} data-size={size}>
      <div className={style.group}>
        {leftSlot}
        <div className={style.window}>
          {Boolean(edges & 1) && (
            <button
              type="button"
              className={style.prev}
              tabIndex={-1}
              aria-label={ariaLabel + "，向左翻页"}
              onClick={() => move(-1)}
            >
              <ChevronLeft size={16} />
            </button>
          )}
          {(() => {
            const tablist = (
              <div
                ref={strip}
                role="tablist"
                aria-label={ariaLabel}
                className={style.strip}
                data-edges={edges}
                data-motion-rail={railActive ? "true" : undefined}
              >
                {items.map((item, index) => {
                  const active = item.key === activeKey;
                  return (
                    <button
                      key={item.key}
                      type="button"
                      role="tab"
                      aria-selected={active}
                      tabIndex={active ? 0 : -1}
                      title={item.title}
                      onKeyDown={(e) => {
                        let target: number;
                        if (e.key === "ArrowRight") target = (index + 1) % items.length;
                        else if (e.key === "ArrowLeft") target = (index + items.length - 1) % items.length;
                        else if (e.key === "Home") target = 0;
                        else if (e.key === "End") target = items.length - 1;
                        else return;
                        e.preventDefault();
                        strip.current
                          ?.querySelectorAll<HTMLButtonElement>('[role="tab"]')
                          [target].focus({ preventScroll: true });
                        onChange(items[target].key);
                      }}
                      onClick={() => onChange(item.key)}
                      className={style.tab}
                    >
                      {item.icon}
                      <span>{item.label}</span>
                      {item.badge !== undefined && item.badge !== null && item.badge !== "" && (
                        <span
                          className={`font-mono-num rounded-subtle px-1.5 py-0.5 text-[10px] font-bold leading-none ${
                            active ? "bg-optic/15 text-current" : "bg-subtle text-ink2"
                          }`}
                        >
                          {item.badge}
                        </span>
                      )}
                      {active && railActive && (
                        <m.span
                          aria-hidden="true"
                          layoutId={`underline-rail-${railId}`}
                          transition={themeSwitching ? MOTION_TRANSITIONS.instant : MOTION_TRANSITIONS.rail}
                          className={style.railIndicator}
                        />
                      )}
                    </button>
                  );
                })}
              </div>
            );
            return railActive ? <LayoutGroup id={`underline-tabs-${railId}`}>{tablist}</LayoutGroup> : tablist;
          })()}
          {Boolean(edges & 2) && (
            <button
              type="button"
              className={style.next}
              tabIndex={-1}
              aria-label={ariaLabel + "，向右翻页"}
              onClick={() => move(1)}
            >
              <ChevronRight size={16} />
            </button>
          )}
        </div>
      </div>
      {rightSlot && <div className={style.extras}>{rightSlot}</div>}
    </div>
  );
}
