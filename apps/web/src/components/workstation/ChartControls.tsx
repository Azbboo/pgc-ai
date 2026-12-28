"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { useChanOverlayStore } from "@/stores/chanOverlayStore";
import chan from "./ChanOverlay.module.css";
import { Indicators, ToolPopover } from "./ChartToolPopover";
import {
  ArrowLeftRight,
  Calculator,
  Check,
  Wrench,
  Crosshair,
  Dna,
  History,
  Maximize2,
  Minimize2,
  PanelLeftClose,
  PanelLeftOpen,
  PanelRightClose,
  PanelRightOpen,
  RefreshCw,
  ScanLine,
  Ruler,
  Target,
} from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { dismissTactical, toggleTactical } from "./useTacticalChart";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { KlineRange } from "@/types/terminal";
import { ChartLayouts, ChartToolSheet } from "./ChartToolSheet";
import styles from "./ChartDesk.module.css";

const RANGES = [
  ["6m", "近半年"],
  ["1y", "近1年"],
  ["3y", "近3年"],
  ["all", "全部"],
] as const;
const PERIODS = [
  ["intraday", "分时"],
  ["day", "日K"],
  ["week", "周K"],
  ["month", "月K"],
] as const;

export function ChartToolbar({
  busy,
  refresh,
  adjusted,
  trailing,
}: {
  busy: boolean;
  refresh: () => void;
  adjusted?: boolean;
  trailing?: React.ReactNode;
}) {
  const period = useTerminalStore((s) => s.klinePeriod);
  const setPeriod = useTerminalStore((s) => s.setKlinePeriod);
  const range = useTerminalStore((s) => s.klineRange);
  const setRange = useTerminalStore((s) => s.setKlineRange);
  const layout = useTerminalStore((s) => s.chartLayoutMode);
  const left = useTerminalStore((s) => s.leftPaneCollapsed);
  const right = useTerminalStore((s) => s.rightPaneCollapsed);
  const focus = useTerminalStore((s) => s.focusMode);
  const toggleLeft = useTerminalStore((s) => s.toggleLeftPane);
  const toggleRight = useTerminalStore((s) => s.toggleRightPane);
  const toggleFocus = useTerminalStore((s) => s.toggleFocusMode);
  const adjust = useTerminalStore((s) => s.klineAdjustMode);
  const setAdjust = useTerminalStore((s) => s.setKlineAdjustMode);
  const showChan = useTerminalStore(s => s.showChan);
  const ma = useTerminalStore((s) => s.showMA);
  const toggleMA = useTerminalStore((s) => s.toggleMA);
  const qfq = adjust === "qfq";
  const minute = layout === "single" && period === "intraday";
  return (
    <div className={styles.toolbar} data-minute={minute}>
      <div className="hidden lg:flex">
        <button
          type="button"
          title={left ? "展开左栏" : "收起左栏"}
          onClick={toggleLeft}
          className="desk-button"
        >
          {left ? <PanelLeftOpen size={16} /> : <PanelLeftClose size={16} />}
        </button>
      </div>
      <div role="group" aria-label="K线周期" className={styles.periods}>
        {PERIODS.filter(([key]) => key !== "intraday" || layout === "single").map(([key, label]) => (
          <button
            key={key}
            type="button"
            className="desk-button"
            aria-pressed={period === key || (layout !== "single" && period === "intraday" && key === "day")}
            onClick={() => setPeriod(key)}
          >
            {label}
          </button>
        ))}
      </div>
      {minute ? (
        <div className="flex-1" />
      ) : (
        <>
          <span className={`desk-separator ${styles.medium}`} />
          <PrecisionSelect<KlineRange>
            aria-label="历史区间"
            value={range}
            options={RANGES}
            onChange={setRange}
          />
          <div className={styles.medium}>
            <button
              type="button"
              onClick={() => setAdjust(qfq ? "none" : "qfq")}
              title={qfq ? "切换至不复权" : "切换至前复权"}
              className="desk-button"
            >
              {qfq ? (adjusted === false ? "未复权" : "前复权") : "不复权"}
            </button>
          </div>
          <Indicators adjusted={adjusted} />
          {showChan && <button type="button" className={chan.pill} title="关闭缠论结构"
            onClick={() => useChanOverlayStore.getState().toggleChanManual(false)}>缠论</button>}
          <div className="flex-1" />
          <button type="button" className={styles.maToggle} aria-pressed={ma} onClick={toggleMA}>
            <span aria-hidden />
            均线
          </button>
        </>
      )}
      <span className={`desk-separator ${styles.wide}`} />
      <button
        type="button"
        className="desk-button"
        aria-label="刷新行情"
        title="刷新行情"
        disabled={busy}
        onClick={refresh}
      >
        <RefreshCw size={15} className={busy ? "animate-spin" : ""} />
      </button>
      {trailing}
      <ChartLayouts />
      <div className="hidden lg:flex">
        <button
          type="button"
          onClick={toggleFocus}
          className="desk-button"
          title={focus ? "退出专注看图 (Esc)" : "专注看图 (F)"}
        >
          {focus ? <Minimize2 size={16} /> : <Maximize2 size={16} />}
        </button>
        <button
          type="button"
          title={right ? "展开右栏" : "收起右栏"}
          onClick={toggleRight}
          className="desk-button"
        >
          {right ? <PanelRightOpen size={16} /> : <PanelRightClose size={16} />}
        </button>
      </div>
    </div>
  );
}

export function ChartTools({
  ruler,
  toggleRuler,
  selecting,
  toggleSelection,
  measuring,
  toggleMeasure,
  tacticalActive,
}: {
  tacticalActive: boolean;
  ruler: boolean;
  toggleRuler: () => void;
  selecting?: boolean;
  toggleSelection?: () => void;
  measuring?: boolean;
  toggleMeasure?: () => void;
}) {
  const single = useTerminalStore((s) => s.chartLayoutMode === "single");
  const daily = useTerminalStore((s) => s.klinePeriod === "day");
  const sub = useTerminalStore((s) => s.subIndicator);
  const setSub = useTerminalStore((s) => s.setSubIndicator);
  const markers = useTerminalStore((s) => s.showKlineMarkers);
  const toggleMarkers = useTerminalStore((s) => s.toggleKlineMarkers);
  const risk = useTerminalStore((s) => s.showRiskSandbox);
  const toggleRisk = useTerminalStore((s) => s.toggleRiskSandbox);
  const drill = useTerminalStore((s) => s.openDrillModal);
  const symbol = useTerminalStore((s) => s.activeSymbol);
  const opened = useTerminalStore(
    (s) => s.chartPlan !== null && s.chartPlan !== "draft" && s.klineAdjustMode === "none" && s.klinePeriod === "day"
  );
  const gate = useGuestAuthGate();
  const client = useQueryClient();
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  function toggleJournal() {
    const desk = useTerminalStore.getState();
    const { authUser, accessToken } = useAuthStore.getState();
    if (!authUser?.user_id || !accessToken) return gate("登录后可在图上管理计划、提醒和成交记录");
    if (hidden) return desk.pushToast({ title: "请先关闭交易隐私遮挡", tone: "info" });
    if (opened) return dismissTactical();
    desk.setTacticalMutedSymbol(null);
    desk.setKlinePeriod("day");
    desk.setKlineAdjustMode("none");
    desk.setChartPlan("recent");
  }
  const pick = useTerminalStore((s) => s.pickMode);
  const setPick = useTerminalStore((s) => s.setPickMode);
  const extras = [
    {
      label: "测距", icon: ArrowLeftRight, pressed: measuring, run: toggleMeasure,
      visible: !!toggleMeasure,
    },
    {
      label: "选区研究", icon: ScanLine, pressed: selecting, run: toggleSelection,
      visible: daily && !hidden && !!toggleSelection,
    },
    { label: "游资足迹", icon: Dna, pressed: markers, run: toggleMarkers, visible: daily },
    { label: "价位标尺", icon: Ruler, pressed: ruler, run: toggleRuler, disabled: hidden },
    {
      label: "盈亏沙盘", icon: Calculator, pressed: risk,
      run: () => {
        const desk = useTerminalStore.getState();
        if (!risk && hidden) return desk.pushToast({ title: "请先关闭交易隐私遮挡", tone: "info" });
        if (!risk) desk.setKlineAdjustMode("none");
        toggleRisk();
      },
    },
    { label: "时光机练盘", icon: History, disabled: hidden, run: () => drill({ symbol, mode: "target" }) },
  ].filter((action) => action.visible !== false);
  function extraButtons(close?: () => void) {
    return extras.map(({ label, icon: Icon, pressed, disabled, run }) => (
      <button
        key={label}
        type="button"
        className={close ? styles.toolItem : "desk-button"}
        aria-label={label}
        title={label}
        aria-pressed={pressed}
        disabled={disabled}
        onClick={() => {
          close?.();
          run?.();
        }}
      >
        <Icon size={15} />
        {label}
        {close && pressed && <Check size={14} className="ml-auto text-optic" />}
      </button>
    ));
  }
  return (
    <div className={styles.tools}>
      <div role="group" aria-label="副图" className={styles.group}>
        <button
          type="button"
          className="desk-button"
          aria-pressed={sub === "vol"}
          onClick={() => setSub("vol")}
        >
          成交额
        </button>
        <button
          type="button"
          className="desk-button"
          title="指数平滑异同移动平均线"
          aria-pressed={sub === "macd"}
          onClick={() => setSub("macd")}
        >
          <span>异同均线</span>
        </button>
      </div>
      {single && (
        <div className={styles.group}>
          <button
            type="button"
            className="desk-button !text-optic"
            data-tour="tactical-chart"
            title={tacticalActive ? "切回纯裸K (T)" : "在不复权日线上落子推演 (T)"}
            aria-label={tacticalActive ? "纯裸K" : "落子推演"}
            aria-pressed={tacticalActive}
            disabled={hidden || selecting}
            onClick={() => toggleTactical(client)}
          >
            <Target size={15} />
            <span className={styles.medium}>{tacticalActive ? "纯裸K" : "落子推演"}</span>
          </button>
          {pick ? (
            <button
              type="button"
              className="desk-button"
              title="取消画线"
              aria-label="取消画线"
              aria-pressed="true"
              onClick={() => setPick(null)}
            >
              <Crosshair size={15} />
              <span className={styles.medium}>取消画线</span>
            </button>
          ) : (
            <ToolPopover icon={Crosshair} label="画线" above>
              {(close) => (
                <>
                  {(["trig", "stop"] as const).map((mode) => (
                    <button
                      key={mode}
                      type="button"
                      className="flex h-9 w-full items-center gap-2 rounded-md px-2 hover:bg-subtle"
                      disabled={hidden}
                      onClick={() => {
                        const st = useTerminalStore.getState();
                        if (st.klineAdjustMode !== "none") {
                          st.pushToast({ title: "请先切到不复权图，再标记实际价格", tone: "info" });
                        } else {
                          if (measuring) toggleMeasure?.();
                          setPick(mode);
                        }
                        close();
                      }}
                    >
                      <span
                        className={`w-5 border-b border-dashed ${mode === "trig" ? "border-gold" : "border-down"}`}
                      />
                      {mode === "trig" ? "低吸线" : "止损线"}
                    </button>
                  ))}
                  <button
                    type="button"
                    className="flex min-h-9 w-full items-center gap-2 rounded-md px-2 text-optic hover:bg-subtle"
                    onClick={() => {
                      toggleJournal();
                      close();
                    }}
                    aria-pressed={opened && !hidden}
                    title="不复权日线 · 预案、提醒和真实成交"
                  >
                    <History size={16} />
                    {opened && !hidden ? "隐藏交易标记" : "显示交易标记"}
                  </button>
                </>
              )}
            </ToolPopover>
          )}
          <div className={styles.extended}>
            <span className="desk-separator" />
            {extraButtons()}
          </div>
          <div className={styles.grouped}>
            <ToolPopover icon={Wrench} label="工具" above>
              {extraButtons}
            </ToolPopover>
          </div>
        </div>
      )}
      <ChartToolSheet>{single && extraButtons()}</ChartToolSheet>
    </div>
  );
}
