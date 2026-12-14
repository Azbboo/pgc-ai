"use client";

import { useRef, useState, useEffect, type ReactNode } from "react";
import {
  Calculator,
  ChartNoAxesCombined,
  Check,
  ChevronDown,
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
  type LucideIcon,
} from "lucide-react";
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
function ToolPopover({
  icon: Icon,
  label,
  children,
  above = false,
}: {
  icon: LucideIcon;
  label: string;
  children: (close: () => void) => ReactNode;
  above?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (!open) return;
    const closeOutside = (e: PointerEvent) => {
      if (!box.current?.contains(e.target as Node)) setOpen(false);
    };
    document.addEventListener("pointerdown", closeOutside);
    return () => document.removeEventListener("pointerdown", closeOutside);
  }, [open]);

  const close = () => {
    setOpen(false);
    trigger.current?.focus();
  };
  return (
    <div
      ref={box}
      className={`relative ${styles.popover}`}
      onBlur={(e) => {
        if (e.relatedTarget && !e.currentTarget.contains(e.relatedTarget)) setOpen(false);
      }}
      onKeyDown={(e) => {
        if (open && e.key === "Escape") {
          e.stopPropagation();
          close();
        }
      }}
    >
      <button
        ref={trigger}
        type="button"
        className="desk-button"
        title={label}
        aria-label={label}
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        <Icon size={16} />
        <span className={styles.medium}>{label}</span>
        <ChevronDown size={12} className={styles.medium} />
      </button>
      {open && (
        <div
          className={`glass-surface pgc-pop-in absolute z-30 w-40 rounded-xl border border-line-strong p-1.5 text-xs ${above ? "bottom-full right-0 mb-2" : "left-1/2 top-full mt-2 -translate-x-1/2"}`}
        >
          {children(close)}
        </div>
      )}
    </div>
  );
}

function Indicators({ adjusted }: { adjusted?: boolean }) {
  const ma = useTerminalStore((s) => s.showMA);
  const boll = useTerminalStore((s) => s.showBoll);
  const chip = useTerminalStore((s) => s.showChip);
  const toggleMA = useTerminalStore((s) => s.toggleMA);
  const toggleBoll = useTerminalStore((s) => s.toggleBoll);
  const toggleChip = useTerminalStore((s) => s.toggleChip);
  const single = useTerminalStore((s) => s.chartLayoutMode === "single");
  const adjust = useTerminalStore((s) => s.klineAdjustMode);
  const setAdjust = useTerminalStore((s) => s.setKlineAdjustMode);
  const options = [
    ["均线", ma, toggleMA],
    ["布林带", boll, toggleBoll],
    ["筹码分布", chip, toggleChip],
    ["前复权", adjust === "qfq", () => setAdjust(adjust === "qfq" ? "none" : "qfq")],
  ] as const;
  return (
    <ToolPopover icon={ChartNoAxesCombined} label="指标">
      {() =>
        options.map(([label, checked, toggle]) =>
          !single && label === "筹码分布" ? null : (
            <button
              key={label}
              type="button"
              aria-pressed={checked}
              onClick={toggle}
              className="flex h-9 w-full items-center justify-between rounded-md px-2.5 hover:bg-subtle"
            >
              {label}
              {label === "前复权" && checked && adjusted === false ? (
                <span className="text-[11px] text-gold">暂用原价</span>
              ) : (
                checked && <Check size={15} className="text-optic" />
              )}
            </button>
          )
        )
      }
    </ToolPopover>
  );
}

export function ChartToolbar({
  busy,
  refresh,
  adjusted,
}: {
  busy: boolean;
  refresh: () => void;
  adjusted?: boolean;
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
          <label className="relative">
            <select
              aria-label="历史区间"
              value={range}
              onChange={(e) => setRange(e.target.value as KlineRange)}
            >
              {RANGES.map(([value, text]) => (
                <option key={value} value={value}>
                  {text}
                </option>
              ))}
            </select>
            <ChevronDown
              size={12}
              className="pointer-events-none absolute right-1.5 top-1/2 -translate-y-1/2 text-ink2"
            />
          </label>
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
}: {
  ruler: boolean;
  toggleRuler: () => void;
  selecting?: boolean;
  toggleSelection?: () => void;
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
    (s) => s.chartPlan !== null && s.klineAdjustMode === "none" && s.klinePeriod === "day"
  );
  const gate = useGuestAuthGate();
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  function toggleJournal() {
    const desk = useTerminalStore.getState();
    if (!useAuthStore.getState().authUser?.user_id) return gate("登录后可在图上管理计划、提醒和成交记录");
    if (hidden) return desk.pushToast({ title: "请先关闭交易隐私遮挡", tone: "info" });
    if (opened) return desk.setChartPlan(null);
    desk.setKlinePeriod("day");
    desk.setKlineAdjustMode("none");
    desk.setChartPlan("recent");
  }
  const pick = useTerminalStore((s) => s.pickMode);
  const setPick = useTerminalStore((s) => s.setPickMode);
  const layers = (
    <>
      {daily && (
        <button
          type="button"
          className="desk-button"
          title="游资足迹与涨停标注"
          aria-label="游资足迹"
          aria-pressed={markers}
          onClick={toggleMarkers}
        >
          <Dna size={15} />
          <span className={styles.medium}>游资足迹</span>
        </button>
      )}
      <button
        type="button"
        className="desk-button"
        title="价位标尺"
        aria-label="价位标尺"
        aria-pressed={ruler}
        onClick={toggleRuler}
        disabled={hidden}
      >
        <Ruler size={15} />
        <span className={styles.medium}>价位标尺</span>
      </button>
    </>
  );
  const studies = (
    <>
      <button
        type="button"
        className="desk-button"
        title="盈亏沙盘"
        aria-label="盈亏沙盘"
        aria-pressed={risk}
        onClick={() => {
          if (!risk && hidden)
            return useTerminalStore.getState().pushToast({ title: "请先关闭交易隐私遮挡", tone: "info" });
          if (!risk) useTerminalStore.getState().setKlineAdjustMode("none");
          toggleRisk();
        }}
      >
        <Calculator size={15} />
        <span className={styles.riskLabel}>盈亏沙盘</span>
      </button>
      <button
        type="button"
        className="desk-button"
        title="用历史行情练盘"
        aria-label="时光机练盘"
        disabled={hidden}
        onClick={() => drill({ symbol, mode: "target" })}
      >
        <History size={15} />
        <span className={styles.narrow}>练盘</span>
      </button>
    </>
  );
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
          {daily && toggleSelection && !hidden && (
            <button
              title="选区研究"
              aria-label="选区研究"
              aria-pressed={selecting}
              className="desk-button"
              onClick={toggleSelection}
            >
              <ScanLine size={15} />
              <span className={styles.medium}>选区</span>
            </button>
          )}
          <div className={styles.extended}>{layers}</div>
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
                        } else setPick(mode);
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
            {studies}
          </div>
        </div>
      )}
      <ChartToolSheet>
        {single && (
          <>
            {layers}
            {studies}
          </>
        )}
      </ChartToolSheet>
    </div>
  );
}
