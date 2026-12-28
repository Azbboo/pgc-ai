"use client";

import { useState, type CSSProperties } from "react";
import { CandlestickChart, ListFilter, Sparkles } from "lucide-react";
import { SplitResizer } from "@/components/shared/SplitResizer";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { ArchiveDays, ArchiveMembers } from "./OverviewArchive";
import { TodayPanel } from "./TodayPanel";
import { CenterChartTerminal } from "./CenterChartTerminal";
import { LeftWatchlistPane } from "./LeftWatchlistPane";
import { PrivacyCover } from "@/components/layout/PrivacyControls";
import { RightCopilotPane } from "./RightCopilotPane";

const MOBILE_PANES = [
  ["list", "股票列表", ListFilter],
  ["chart", "行情图", CandlestickChart],
  ["assistant", "副驾驶", Sparkles],
] as const;

/** Default Locked 3-Pane Trading Workstation with Resizable Split Panes, Collapsible Sidebars & Focus Mode. */
export function TradingWorkstation() {
  const privateResearch = useTerminalStore((s) => s.hideResearch);
  const questionSymbol = useTerminalStore((s) => s.questionSymbol);
  const pendingAgentQuestion = useTerminalStore((s) => s.pendingAgentQuestion);
  const questionContextDay = useTerminalStore((s) => s.questionContextDay);
  const consumePendingAgentQuestion = useTerminalStore((s) => s.consumePendingAgentQuestion);
  const leftPaneCollapsed = useTerminalStore((s) => s.leftPaneCollapsed);
  const rightPaneCollapsed = useTerminalStore((s) => s.rightPaneCollapsed);
  const leftPaneWidth = useTerminalStore((s) => s.leftPaneWidth);
  const rightPaneWidth = useTerminalStore((s) => s.rightPaneWidth);
  const setLeftPaneWidth = useTerminalStore((s) => s.setLeftPaneWidth);
  const setRightPaneWidth = useTerminalStore((s) => s.setRightPaneWidth);
  const resetPaneWidths = useTerminalStore((s) => s.resetPaneWidths);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [wide, setWide] = useState(true);
  const single = useTerminalStore((s) => s.chartLayoutMode === "single");
  const overview = useTerminalStore((s) => s.watchPanel === "overview");
  const archive = useTerminalStore((s) => (s.watchPanel === "overview" ? s.overviewDay : null));
  const pane = useTerminalStore((s) => s.mobileWatchPane);
  const setPane = useTerminalStore((s) => s.setMobileWatchPane);

  return (
    <div
      data-wide-chart={pane === "chart" && !overview && single && wide}
      className="pgc-watch flex h-full min-h-0 w-full flex-col overflow-hidden lg:flex-row"
    >
      <div
        role="group"
        aria-label="看盘分区"
        className="flex h-10 shrink-0 items-center gap-1 pb-1 lg:hidden"
      >
        {MOBILE_PANES.map(([key, label, Icon]) => (
          <button
            key={key}
            type="button"
            data-tour={key === "assistant" ? "copilot-pane" : undefined}
            data-tour-surface={key === "assistant" ? "mobile" : undefined}
            aria-pressed={pane === key}
            onClick={() => setPane(key)}
            className="desk-button flex-1"
          >
            <Icon size={16} />
            {overview && key === "chart"
              ? "总览"
              : archive
                ? key === "list"
                  ? "历史交易日"
                  : "当日成分"
                : label}
          </button>
        ))}
        {pane === "chart" && !overview && single && (
          <button
            type="button"
            className="desk-button pgc-turn-chart"
            onClick={() => setWide(!wide)}
            aria-pressed={wide}
          >
            {wide ? "显示导航" : "横屏看图"}
          </button>
        )}
      </div>
      {(!leftPaneCollapsed || pane === "list") && (
        <>
          <div
            style={{ "--pane-w": `${leftPaneWidth}px` } as CSSProperties}
            className={`pgc-surface min-h-0 flex-1 overflow-hidden lg:h-full lg:min-w-[220px] lg:flex-[0_1_var(--pane-w)] ${pane === "list" ? "block" : "hidden"} ${leftPaneCollapsed ? "lg:hidden" : "lg:block"}`}
          >
            {archive ? <ArchiveDays day={archive} /> : <LeftWatchlistPane />}
          </div>
          {!leftPaneCollapsed && (
            <SplitResizer
              ariaLabel="拖拽调节左侧自选栏宽度，双击还原默认"
              onDragDelta={(dx) => setLeftPaneWidth(useTerminalStore.getState().leftPaneWidth + dx)}
              onReset={() => {
                resetPaneWidths("left");
                pushToast({ title: "左侧自选栏宽已还原默认", tone: "info" });
              }}
            />
          )}
        </>
      )}

      <div
        className={`pgc-surface min-h-0 min-w-0 flex-1 lg:flex lg:min-w-[min(380px,calc(100%-536px))] ${pane === "chart" ? "flex" : "hidden"}`}
      >
        {overview ? (
          <TodayPanel />
        ) : (
          <CenterChartTerminal
            onAskAgent={(question) => {
              useTerminalStore.setState((s) => ({
                questionSymbol: s.activeSymbol,
                pendingAgentQuestion: question,
                questionContextDay: archive ?? null,
                rightTab: "copilot",
                rightPaneCollapsed: false,
                mobileWatchPane: "assistant",
              }));
            }}
          />
        )}
      </div>

      {(!rightPaneCollapsed || pane === "assistant") && (
        <>
          {!rightPaneCollapsed && (
            <SplitResizer
              ariaLabel="拖拽调节右侧副驾驶栏宽度，双击还原默认"
              onDragDelta={(dx) => setRightPaneWidth(useTerminalStore.getState().rightPaneWidth - dx)}
              onReset={() => {
                resetPaneWidths("right");
                pushToast({ title: "右侧副驾驶栏宽已还原默认", tone: "info" });
              }}
            />
          )}
          <div
            style={{ "--pane-w": `${rightPaneWidth}px` } as CSSProperties}
            className={`pgc-surface min-h-0 flex-1 overflow-hidden lg:h-full lg:min-w-[296px] lg:flex-[0_1_var(--pane-w)] ${pane === "assistant" ? "block" : "hidden"} ${rightPaneCollapsed ? "lg:hidden" : "lg:block"}`}
          >
            {privateResearch ? (
              <PrivacyCover field="hideResearch" />
            ) : archive ? (
              <ArchiveMembers day={archive} />
            ) : (
              <RightCopilotPane
                externalQuestion={pendingAgentQuestion}
                target={questionSymbol}
                externalQuestionDay={questionContextDay}
                asOfDay={archive ?? null}
                onConsumedQuestion={consumePendingAgentQuestion}
              />
            )}
          </div>
        </>
      )}
    </div>
  );
}
