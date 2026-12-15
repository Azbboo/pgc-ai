"use client";

import { IntentLink } from "./IntentLink";
import { Check, ChevronRight, ChevronsUp, ReceiptText, Undo2 } from "lucide-react";
import { Fragment } from "react";
import { useQuoteClock } from "@/hooks/useQuoteClock";
import type { useMarketDate } from "@/hooks/useMarketDate";
import { extractEtClockHHMM } from "@/lib/klineHelpers";
import { isUsView } from "@/lib/routes";
import { useAuthStore, useRealtimeTickStore, useTerminalStore } from "@/stores/useTerminalStore";
import { watchScene, type WatchScene } from "@/stores/watchScenes";
import { CompactWatchTools } from "./CompactWatchTools";
import { FlightDeckTools } from "./FlightDeckTools";
import { LayoutPresets } from "./LayoutPresets";
import type { WorkspaceControls } from "./WorkspaceTabs";
import {
  CN_FLIGHT_ACTS, US_FLIGHT_ACTS, cnFlightPhase, historicalStamp, resolveCnAct, type CnLocation,
} from "./flightDeckModel";
import css from "./FlightDeckBar.module.css";

type DeckProps = {
  controls: WorkspaceControls;
  date: ReturnType<typeof useMarketDate>;
  onOpenQuickFill: () => void;
};
type Snapshot = WorkspaceControls["current"];

function UsNavigation({ view }: { view: Snapshot["activeView"] }) {
  const session = useRealtimeTickStore((s) => s.usSession);
  const time = session && extractEtClockHHMM(session.et_time_str);
  return (
    <>
      <nav aria-label="交易日作战导航" className={css.track}>
        {US_FLIGHT_ACTS.map(({ href, id, label, keyHint }) => (
          <IntentLink key={id} href={href} aria-keyshortcuts={keyHint} aria-current={id === view ? "page" : undefined}>
            {label}
          </IntentLink>
        ))}
      </nav>
      <span className="desk-separator" />
      <span className="flex items-center gap-1.5">
        美东 {time && <time className="font-mono-num tabular-nums">{time}</time>}
        {session?.session_label_cn || "时段同步中"}
      </span>
    </>
  );
}

const beijingClock = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai", hourCycle: "h23", hour: "2-digit", minute: "2-digit",
});

function CnNavigation({ act, date }: Pick<CnLocation, "act"> & Pick<DeckProps, "date">) {
  const stamp = historicalStamp(date.day);
  const now = useQuoteClock();
  const phase = stamp ? null : cnFlightPhase(now);
  return (
    <>
      <nav aria-label="交易日作战导航" className={css.track}>
        {CN_FLIGHT_ACTS.map(({ id, time, label, shortLabel, href }, index) => (
          <Fragment key={id}>
            {index > 0 && <ChevronRight aria-hidden size={11} strokeWidth={1.5} />}
            <IntentLink
              href={href}
              aria-label={label}
              aria-current={act === id ? "page" : undefined}
              title={phase?.liveAct === id ? label + " · " + phase.phaseLabel : label}
            >
              {phase?.liveAct === id && (
                <i className={css.dot} data-pulse={phase.pulseAuction && act !== "auction"} aria-hidden />
              )}
              {id !== "research" && <time className="font-mono-num tabular-nums">{time}</time>}
              <span className={css.full}>{label}</span>
              <span className={css.short}>{shortLabel}</span>
            </IntentLink>
          </Fragment>
        ))}
        {phase?.progressPct != null && (
          <span className={css.beam} aria-hidden style={{ width: phase.progressPct + "%" }} />
        )}
      </nav>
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

const destinations = {
  auction: [
    ["screener", "09:25 竞价矩阵", "/screener?mode=auction"],
    ["trade", "今日预案", "/trade?tab=plans"],
    ["briefs", "每日简报", "/agent?tab=briefs"],
  ],
  research: [
    ["radar", "选股雷达", "/screener?mode=radar"],
    ["agent", "AI 精选", "/agent"],
    ["intel", "市场情报", "/intel"],
    ["evolution", "策略进化", "/screener?mode=evolution"],
  ],
  review: [
    ["review", "大盘龙虎复盘", "/review"],
    ["trade", "我的交易账本", "/trade"],
  ],
} as const;

function WatchScenes({ current, mobile }: { current: Snapshot; mobile?: boolean }) {
  const scene = current.activeView === "watch" ? watchScene(current) : null;
  const dual = scene === "compare" && current.chartLayoutMode === "dual";
  const fallback = useAuthStore((s) => s.authUser ? "watchlist" : "strong");
  function choose(next: WatchScene) {
    const store = useTerminalStore.getState();
    if (current.activeView !== "watch") store.setActiveView("watch");
    const cycle = next === "compare" && scene === next;
    store.selectWatchScene(cycle ? (dual ? "quad" : "dual") : next, fallback);
  }
  function button(id: WatchScene, name: string, short: string, title = name) {
    return (
      <button aria-pressed={scene === id} aria-label={name} title={title} onClick={() => choose(id)}>
        {!mobile && <span className={css.full}>{name}</span>}
        <span className={mobile ? undefined : css.short}>{short}</span>
      </button>
    );
  }
  return (
    <div className={css.scenes} role="group" aria-label="看盘视图">
      {button("overview", "今日总览", "总览")}
      {button("single", "实盘看盘", "看盘")}
      {mobile ? button("auction", "竞价", "竞价") : (
        <>
          <IntentLink href="/theme" aria-current={current.activeView === "theme" ? "page" : undefined} aria-label="市场主线">
            <span className={css.full}>市场主线</span><span className={css.short}>主线</span>
          </IntentLink>
          <IntentLink href="/echelon" aria-current={current.activeView === "echelon" ? "page" : undefined} aria-label="连板梯队">
            <span className={css.full}>连板梯队</span><span className={css.short}>连板</span>
          </IntentLink>
        </>
      )}
      {button("compare", dual ? "四股同看" : "多股对比", "对比",
        scene === "compare" ? (dual ? "改为四股同看" : "改为双股对比") : "恢复上次多股对比")}
    </div>
  );
}

export function FlightDeckBar({ date, onOpenQuickFill, controls }: DeckProps) {
  const { current, search } = controls;
  const view = current.activeView;
  const domestic = !isUsView(view);
  const { act, specialistLabel } = resolveCnAct(view, search);
  const destination = view === "screener" && act === "research"
    ? new URLSearchParams(search).get("mode") === "evolution" ? "evolution" : "radar"
    : view;
  const hidden = useTerminalStore((s) => s.hideSymbols || s.hideResearch || s.privacyMode);
  const canFill = domestic && act === "watch" && !hidden;
  const focus = useTerminalStore((s) => s.toggleFocusMode);
  const historical = domestic && !!date.day;

  return (
    <>
      <div
        data-tour="nav-rail"
        className={`pgc-flight-deck pgc-workbar hidden md:flex ${css.deck}`}
        data-historical={historical}
      >
        {domestic ? <CnNavigation act={act} date={date} /> : <UsNavigation view={view} />}
        {domestic && (
          <>
            <span className="desk-separator" />
            {specialistLabel && (
              <span className={css.specialist}>
                <span>{act === "watch" ? "盘面切片" : "个人投研库"} · </span>{specialistLabel}
              </span>
            )}
            {act === "watch" ? <WatchScenes current={current} /> : (
              <div role="group" aria-label="本幕视图" className={css.scenes} data-act={act}>
                {destinations[act].map(([id, label, href]) => (
                  <IntentLink
                    key={id}
                    href={href}
                    aria-current={id === destination && !specialistLabel ? "page" : undefined}
                    className={act === "auction" && id === "screener" ? "font-mono-num tabular-nums" : ""}
                  >
                    {label}
                  </IntentLink>
                ))}
              </div>
            )}
          </>
        )}
        <div className="flex-1" />
        {canFill && (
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
        <FlightDeckTools key={view} {...controls} />
      </div>
      {view === "watch" && (
        <div
          className={`pgc-watch-scenes pgc-workbar flex md:hidden ${css.mobile}`}
          data-historical={historical}
        >
          <WatchScenes current={current} mobile />
          {canFill && (
            <button data-tour="quick-fill" onClick={onOpenQuickFill} aria-label="速记成交" className="text-optic">速记</button>
          )}
          <CompactWatchTools />
        </div>
      )}
    </>
  );
}
