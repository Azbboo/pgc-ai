"use client";

import { useState, type CSSProperties } from "react";
import { SplitResizer } from "@/components/shared/SplitResizer";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { CenterChartTerminal } from "./CenterChartTerminal";
import { LeftWatchlistPane } from "./LeftWatchlistPane";
import { RightCopilotPane } from "./RightCopilotPane";

/** Default Locked 3-Pane Trading Workstation with Resizable Split Panes, Collapsible Sidebars & Focus Mode. */
export function TradingWorkstation() {
  const [queuedQuestion, setQueuedQuestion] = useState<string | null>(null);
  const pendingAgentQuestion = useTerminalStore((s) => s.pendingAgentQuestion);
  const consumePendingAgentQuestion = useTerminalStore((s) => s.consumePendingAgentQuestion);
  const leftPaneCollapsed = useTerminalStore((s) => s.leftPaneCollapsed);
  const rightPaneCollapsed = useTerminalStore((s) => s.rightPaneCollapsed);
  const leftPaneWidth = useTerminalStore((s) => s.leftPaneWidth);
  const rightPaneWidth = useTerminalStore((s) => s.rightPaneWidth);
  const setLeftPaneWidth = useTerminalStore((s) => s.setLeftPaneWidth);
  const setRightPaneWidth = useTerminalStore((s) => s.setRightPaneWidth);
  const resetPaneWidths = useTerminalStore((s) => s.resetPaneWidths);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const effectiveQuestion = queuedQuestion || pendingAgentQuestion;

  return (
    <div className="flex min-h-[calc(100vh-44px)] w-full flex-col lg:h-[calc(100vh-44px)] lg:flex-row lg:overflow-hidden">
      {!leftPaneCollapsed && (
        <>
          <div
            style={{ "--pane-w": `${leftPaneWidth}px` } as CSSProperties}
            className="w-full shrink-0 lg:h-full lg:w-[var(--pane-w)]"
          >
            <LeftWatchlistPane />
          </div>
          <SplitResizer
            ariaLabel="拖拽调节左侧自选栏宽度，双击还原默认"
            onDragDelta={(dx) => setLeftPaneWidth(useTerminalStore.getState().leftPaneWidth + dx)}
            onReset={() => {
              resetPaneWidths("left");
              pushToast({ title: "左侧自选栏宽已还原默认", tone: "info" });
            }}
          />
        </>
      )}

      <CenterChartTerminal onAskAgent={(q) => setQueuedQuestion(q)} />

      {!rightPaneCollapsed && (
        <>
          <SplitResizer
            ariaLabel="拖拽调节右侧副驾驶栏宽度，双击还原默认"
            onDragDelta={(dx) => setRightPaneWidth(useTerminalStore.getState().rightPaneWidth - dx)}
            onReset={() => {
              resetPaneWidths("right");
              pushToast({ title: "右侧副驾驶栏宽已还原默认", tone: "info" });
            }}
          />
          <div
            style={{ "--pane-w": `${rightPaneWidth}px` } as CSSProperties}
            className="w-full shrink-0 lg:h-full lg:w-[var(--pane-w)]"
          >
            <RightCopilotPane
              externalQuestion={effectiveQuestion}
              onConsumedQuestion={() => {
                setQueuedQuestion(null);
                if (pendingAgentQuestion) consumePendingAgentQuestion();
              }}
            />
          </div>
        </>
      )}
    </div>
  );
}
