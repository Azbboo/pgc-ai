"use client";

import { IntentLink } from "./IntentLink";
import { Check, ChevronRight, ChevronsUp, ReceiptText, Undo2 } from "lucide-react";
import { Fragment, useId } from "react";
import { LayoutGroup, m } from "motion/react";
import { MOTION_TRANSITIONS } from "@/lib/motionPresets";
import { useMotionGuard } from "@/lib/useMotionGuard";
import { useQuoteClock } from "@/hooks/useQuoteClock";
import type { useMarketDate } from "@/hooks/useMarketDate";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { watchScene, type WatchScene } from "@/stores/watchScenes";
import { CompactWatchTools } from "./CompactWatchTools";
import { FlightDeckTools } from "./FlightDeckTools";
import { LayoutPresets } from "./LayoutPresets";
import type { WorkspaceControls } from "./WorkspaceTabs";
import {
  CN_ACT_DESTINATIONS,
  CN_FLIGHT_ACTS,
  cnFlightPhase,
  historicalStamp,
  resolveCnAct,
  resolveCnDestination,
  type CnLocation,
} from "./flightDeckModel";
import css from "./FlightDeckBar.module.css";

type DeckProps = {
  controls: WorkspaceControls;
  date: ReturnType<typeof useMarketDate>;
  onOpenQuickFill: () => void;
};
type Snapshot = WorkspaceControls["current"];

const beijingClock = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai", hourCycle: "h23", hour: "2-digit", minute: "2-digit",
});

function CnNavigation({ act, date }: Pick<CnLocation, "act"> & Pick<DeckProps, "date">) {
  const stamp = historicalStamp(date.day);
  const now = useQuoteClock();
  const phase = stamp ? null : cnFlightPhase(now);
  const railId = useId();
  const { hydrated, reducedMotion, themeSwitching } = useMotionGuard();
  const railActive = hydrated && !reducedMotion;
  const railTransition = themeSwitching ? MOTION_TRANSITIONS.instant : MOTION_TRANSITIONS.rail;
  const nav = (
    <nav
      aria-label="交易日作战导航"
      className={css.track}
      data-motion-rail={railActive ? "true" : undefined}
    >
      {CN_FLIGHT_ACTS.map(({ id, time, label, shortLabel, href }, index) => {
        const currentAct = act === id;
        return (
          <Fragment key={id}>
            {index > 0 && <ChevronRight aria-hidden size={11} strokeWidth={1.5} />}
            <IntentLink
              href={href}
              aria-label={label}
              aria-current={currentAct ? "page" : undefined}
              title={phase?.liveAct === id ? label + " · " + phase.phaseLabel : label}
            >
              {phase?.liveAct === id && (
                <i className={css.dot} data-pulse={phase.pulseAuction && act !== "auction"} aria-hidden />
              )}
              {id !== "research" && <time className="font-mono-num tabular-nums">{time}</time>}
              <span className={css.full}>{label}</span>
              <span className={css.short}>{shortLabel}</span>
              {currentAct && railActive && (
                <m.span
                  aria-hidden="true"
                  layoutId={`flight-act-line-${railId}`}
                  transition={railTransition}
                  className={css.trackIndicator}
                />
              )}
            </IntentLink>
          </Fragment>
        );
      })}
      {phase?.progressPct != null && (
        <span className={css.beam} aria-hidden style={{ width: phase.progressPct + "%" }} />
      )}
    </nav>
  );
  return (
    <>
      {railActive ? <LayoutGroup id={`flight-acts-${railId}`}>{nav}</LayoutGroup> : nav}
      {stamp ? (
        <div className={css.history}>
          <span className="font-mono-num tabular-nums">回溯校准 · {stamp}</span>
          <button onClick={date.endReview} aria-label="返回今日" title="返回今日">
            <Undo2 size={13} /><span>返回今日</span>
          </button>
        </div>
      ) : phase && (
        <span className={css.phase} title={"北京时间 · " + phase.phaseLabel}>
          {Number.isFinite(now.getTime()) && <time className="font-mono-num tabular-nums">{beijingClock.format(now)}</time>}
          {phase.phaseLabel === "盘后复盘" ? "已收盘" : phase.phaseLabel}
        </span>
      )}
    </>
  );
}

function WatchScenes({ current, mobile }: { current: Snapshot; mobile?: boolean }) {
  const scene = current.activeView === "watch" ? watchScene(current) : null;
  const dual = scene === "compare" && current.chartLayoutMode === "dual";
  const fallback = useAuthStore((s) => (s.authUser ? "watchlist" : "strong"));
  const railId = useId();
  const { hydrated, reducedMotion, themeSwitching } = useMotionGuard();
  const railActive = hydrated && !reducedMotion;
  const railTransition = themeSwitching ? MOTION_TRANSITIONS.instant : MOTION_TRANSITIONS.rail;
  const surface = mobile ? "mobile" : "desktop";
  function choose(next: WatchScene) {
    const store = useTerminalStore.getState();
    if (current.activeView !== "watch") store.setActiveView("watch");
    const cycle = next === "compare" && scene === next;
    store.selectWatchScene(cycle ? (dual ? "quad" : "dual") : next, fallback);
  }
  function pill() {
    return (
      <m.span
        aria-hidden="true"
        layoutId={`watch-scene-pill-${surface}-${railId}`}
        transition={railTransition}
        className={css.scenePill}
      />
    );
  }
  function button(id: WatchScene, name: string, short: string, title = name) {
    const pressed = scene === id;
    return (
      <button aria-pressed={pressed} aria-label={name} title={title} onClick={() => choose(id)}>
        {!mobile && <span className={css.full}>{name}</span>}
        <span className={mobile ? undefined : css.short}>{short}</span>
        {pressed && railActive && pill()}
      </button>
    );
  }
  const themeActive = current.activeView === "theme";
  const group = (
    <div
      className={css.scenes}
      role="group"
      aria-label="看盘视图"
      data-motion-rail={railActive ? "true" : undefined}
    >
      {button("single", "实盘看盘", "看盘")}
      {button("overview", "今日总览", "总览")}
      {mobile ? (
        button("auction", "竞价", "竞价")
      ) : (
        <IntentLink
          href="/theme"
          aria-current={themeActive ? "page" : undefined}
          aria-label="市场全景"
        >
          <span className={css.full}>市场全景</span>
          <span className={css.short}>全景</span>
          {themeActive && railActive && pill()}
        </IntentLink>
      )}
      {button(
        "compare",
        dual ? "四股同看" : "多股对比",
        "对比",
        scene === "compare" ? (dual ? "改为四股同看" : "改为双股对比") : "恢复上次多股对比"
      )}
    </div>
  );
  return railActive ? <LayoutGroup id={`watch-scenes-${surface}-${railId}`}>{group}</LayoutGroup> : group;
}

export function FlightDeckBar({ date, onOpenQuickFill, controls }: DeckProps) {
  const { current, search } = controls;
  const view = current.activeView;
  const { act } = resolveCnAct(view, search);
  const destination = resolveCnDestination(view, act, search);
  const hidden = useTerminalStore((s) => s.hideSymbols || s.hideResearch || s.privacyMode);
  const canFill = !hidden;
  const focus = useTerminalStore((s) => s.toggleFocusMode);
  const historical = !!date.day;
  const actRailId = useId();
  const { hydrated, reducedMotion, themeSwitching } = useMotionGuard();
  const railActive = hydrated && !reducedMotion;
  const railTransition = themeSwitching ? MOTION_TRANSITIONS.instant : MOTION_TRANSITIONS.rail;

  return (
    <>
      <div
        data-tour="nav-rail"
        data-tour-surface="desktop"
        className={`pgc-flight-deck pgc-workbar hidden md:flex ${css.deck}`}
        data-historical={historical}
      >
        <CnNavigation act={act} date={date} />
        <span className="desk-separator" />
        {act === "watch" ? (
          <WatchScenes current={current} />
        ) : (
          (() => {
            const actGroup = (
              <div
                role="group"
                aria-label="本幕视图"
                className={css.scenes}
                data-act={act}
                data-motion-rail={railActive ? "true" : undefined}
              >
                {CN_ACT_DESTINATIONS[act].map(([id, label, href]) => {
                  const isCurrent = id === destination;
                  return (
                    <IntentLink
                      key={id}
                      href={href}
                      aria-current={isCurrent ? "page" : undefined}
                      className={act === "auction" && id === "auction" ? "font-mono-num tabular-nums" : ""}
                    >
                      {label}
                      {isCurrent && railActive && (
                        <m.span
                          aria-hidden="true"
                          layoutId={`act-scene-pill-${act}-${actRailId}`}
                          transition={railTransition}
                          className={css.scenePill}
                        />
                      )}
                    </IntentLink>
                  );
                })}
              </div>
            );
            return railActive ? <LayoutGroup id={`act-scenes-${act}-${actRailId}`}>{actGroup}</LayoutGroup> : actGroup;
          })()
        )}
        <div className="flex-1" />
        {act === "watch" && canFill && (
          <button
            className={`${css.quick} border border-optic/40 bg-optic/10 text-optic hover:bg-optic hover:text-[var(--control-ink)]`}
            data-tour="quick-fill"
            onClick={onOpenQuickFill}
            aria-keyshortcuts="B"
            title="盘中速记成交 (B)"
          >
            <ReceiptText size={14} />速记成交
          </button>
        )}
        {view === "watch" && (
          <div className={css.layout}>
            <LayoutPresets />
            <button className="desk-button" aria-pressed={current.focusMode} onClick={focus} title="专注 (F)">
              {current.focusMode ? <Check size={14} /> : <ChevronsUp size={14} />}专注
            </button>
          </div>
        )}
        <span className="desk-separator" />
        <FlightDeckTools key={view} {...controls} onOpenQuickFill={canFill ? onOpenQuickFill : undefined} />
      </div>
      {view === "watch" && (
        <div
          className={`pgc-watch-scenes pgc-workbar flex md:hidden ${css.mobile}`}
          data-historical={historical}
        >
          <WatchScenes current={current} mobile />
          {canFill && (
            <button
              data-tour="quick-fill"
              data-tour-surface="mobile"
              onClick={onOpenQuickFill}
              aria-label="速记成交"
              className="text-optic"
            >
              速记
            </button>
          )}
          <CompactWatchTools />
        </div>
      )}
    </>
  );
}
