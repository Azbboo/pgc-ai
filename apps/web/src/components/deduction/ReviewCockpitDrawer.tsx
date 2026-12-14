"use client";

import * as Dialog from "@/components/shared/ControlledDialog";
import { ClipboardList, ClipboardPaste, Compass, Radio, Scale, X } from "lucide-react";
import { UnderlineTabs, type UnderlineTabItem } from "@/components/shared/UnderlineTabs";
import type { PlayScriptData } from "@/types/terminal";
import { AuctionJudgePanel } from "./AuctionJudgePanel";
import { ForumClipWorkspace } from "./ForumClipWorkspace";
import { PositionSlotTracker } from "./PositionSlotTracker";
import { SOPWizard } from "./SOPWizard";
import { TradeMirrorLedger } from "./TradeMirrorLedger";

export type ReviewCockpitTab = "plan" | "auction" | "slots" | "ledger" | "clip";

interface ReviewCockpitDrawerProps {
  open: boolean;
  activeTab: ReviewCockpitTab;
  tradeDate: string;
  playScript: PlayScriptData | null;
  sopCount: number;
  activeSlotCount: number;
  tradeLogCount: number;
  onOpenChange: (open: boolean) => void;
  onChangeTab: (tab: ReviewCockpitTab) => void;
  onAddToPlan: (symbol: string, name: string) => void;
}

export function ReviewCockpitDrawer({
  open,
  activeTab,
  tradeDate,
  playScript,
  sopCount,
  activeSlotCount,
  tradeLogCount,
  onOpenChange,
  onChangeTab,
  onAddToPlan,
}: ReviewCockpitDrawerProps) {
  const tabs: UnderlineTabItem<ReviewCockpitTab>[] = [
    {
      key: "plan",
      label: "明日计划",
      icon: <ClipboardList className="h-3.5 w-3.5" />,
      badge: sopCount > 0 ? sopCount : null,
      tone: "optic",
    },
    {
      key: "auction",
      label: "竞价推演",
      icon: <Compass className="h-3.5 w-3.5" />,
      tone: "gold",
    },
    {
      key: "slots",
      label: "盯盘仓位",
      icon: <Radio className="h-3.5 w-3.5" />,
      badge: activeSlotCount > 0 ? activeSlotCount : null,
      tone: "optic",
    },
    {
      key: "ledger",
      label: "交割账本",
      icon: <Scale className="h-3.5 w-3.5" />,
      badge: tradeLogCount > 0 ? tradeLogCount : null,
      tone: "up",
    },
    {
      key: "clip",
      label: "复盘剪藏",
      icon: <ClipboardPaste className="h-3.5 w-3.5" />,
      tone: "purple",
    },
  ];

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/55 backdrop-blur-sm" />
        <Dialog.Content
          aria-describedby={undefined}
          className="glass-surface pgc-pop-in fixed right-0 top-0 z-50 flex h-full w-[min(560px,96vw)] flex-col overflow-hidden border-l border-line-strong shadow-2xl outline-none"
        >
          <div className="flex shrink-0 items-center justify-between gap-2 border-b border-hairline bg-panel px-4 py-2.5">
            <div>
              <Dialog.Title className="text-sm font-extrabold text-ink1">
                盘后操盘计划与复盘工具箱
              </Dialog.Title>
              <p className="font-mono-num text-[10.5px] text-ink2">
                基准交易日 {tradeDate} · 与看盘作战池实时同步
              </p>
            </div>
            <Dialog.Close
              aria-label="关闭复盘操盘抽屉"
              className="rounded-md border border-hairline p-1.5 text-ink2 hover:bg-subtle hover:text-ink1"
            >
              <X className="h-4 w-4" />
            </Dialog.Close>
          </div>

          <UnderlineTabs
            size="sm"
            ariaLabel="复盘操盘抽屉页签"
            items={tabs}
            activeKey={activeTab}
            onChange={onChangeTab}
            className="shrink-0 bg-panel/70 px-3"
          />

          <div className="min-h-0 flex-1 overflow-y-auto p-4">
            {activeTab === "plan" && <SOPWizard tradeDate={tradeDate} playScript={playScript} />}
            {activeTab === "auction" && (
              <AuctionJudgePanel day={tradeDate} anchors={playScript?.anchors ?? []} />
            )}
            {activeTab === "slots" && <PositionSlotTracker />}
            {activeTab === "ledger" && <TradeMirrorLedger />}
            {activeTab === "clip" && (
              <ForumClipWorkspace tradeDate={tradeDate} onAddToPlan={onAddToPlan} />
            )}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
