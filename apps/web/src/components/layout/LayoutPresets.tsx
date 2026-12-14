"use client";

import { LayoutSync } from "@/components/layout/LayoutSync";
import { WorkspacePreferences } from "@/components/layout/WorkspacePreferences";
import * as Dialog from "@radix-ui/react-dialog";
import {
  CandlestickChart,
  Columns2,
  Gauge,
  Grid2X2,
  LayoutDashboard,
  Save,
  WalletCards,
  X,
} from "lucide-react";
import { useState } from "react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { layoutPreferences, type LayoutPreferences, type QuoteFields } from "@/stores/layoutPreferences";
import type { LeftPaneTab } from "@/types/terminal";

const classic: LayoutPreferences = {
  leftPaneCollapsed: false,
  rightPaneCollapsed: false,
  leftPaneWidth: 300,
  rightPaneWidth: 348,
  leftTab: "watchlist",
  rightTab: "copilot",
  chartLayoutMode: "single",
  klinePeriod: "day",
  subIndicator: "vol",
  klineRange: "1y",
  klineAdjustMode: "qfq",
  showBoll: false,
  showChip: false,
  showKlineMarkers: false,
  showMA: true,
  density: "standard",
  watchPanel: "chart",
  focusMode: false,
};

const presets = [
  { name: "经典看盘", desc: "自选、日线与副驾驶", Icon: CandlestickChart, patch: {} },
  {
    name: "超短盯盘",
    desc: "竞价列表与异动雷达",
    Icon: Gauge,
    patch: {
      leftTab: "auction",
      rightTab: "radar",
      density: "compact",
      klineRange: "6m",
    },
  },
  {
    name: "趋势研究",
    desc: "主线、周线与事件证据",
    Icon: Columns2,
    patch: {
      leftTab: "mainline",
      rightTab: "intel",
      klinePeriod: "week",
      klineRange: "3y",
      subIndicator: "macd",
    },
  },
  {
    name: "多股监控",
    desc: "四股同看，收起右栏",
    Icon: Grid2X2,
    patch: {
      chartLayoutMode: "quad",
      rightPaneCollapsed: true,
      density: "compact",
    },
  },
  {
    name: "个人交易",
    desc: "计划、日线与盯盘规则",
    Icon: WalletCards,
    patch: {
      leftTab: "plan",
      rightTab: "rules",
      showKlineMarkers: true,
    },
  },
] as const;

const lists: Record<LeftPaneTab, string> = {
  watchlist: "自选",
  plan: "计划",
  mainline: "主线",
  strong: "强势",
  auction: "竞价",
  hot: "人气",
};

function Preview({ index }: { index: number }) {
  const rows = index === 1 ? 6 : 4;
  const chart = index === 3 ? 2 : 1;
  return (
    <svg
      viewBox="0 0 180 42"
      aria-hidden
      className="mb-2 h-10 w-full text-optic"
      preserveAspectRatio="xMinYMid meet"
    >
      {Array.from({ length: rows }, (_, i) => (
        <rect
          key={i}
          x={1}
          y={(i * 42) / rows + 2}
          width={i % 2 ? 30 : 40}
          height={42 / rows - 4}
          fill="currentColor"
          opacity={i === 1 ? 0.75 : 0.22}
          rx={2}
        />
      ))}
      {Array.from({ length: chart ** 2 }, (_, i) => (
        <g
          key={i}
          transform={
            chart === 2
              ? "translate(" + (46 + 67 * (i % 2)) + " " + Math.floor(i / 2) * 21 + ") scale(.75 .48)"
              : "translate(46 0)"
          }
        >
          <rect x={0} y={1} width={85} height={39} rx={4} fill="currentColor" opacity=".09" />
          <path
            d="M4 31 L15 25 21 28 36 15 44 22 55 16 63 18 79 8"
            strokeWidth="1.8"
            className="transition-transform group-hover:-translate-y-0.5"
            stroke="currentColor"
            fill="none"
          />
          {index === 2 && <path d="M5 35 Q18 27 39 24 T80 18" stroke="var(--gold)" fill="none" />}
          {index === 4 && <path d="M2 17 H83 M2 26 H83" stroke="var(--gold)" strokeDasharray="3 2" />}
        </g>
      ))}
      {index !== 3 && (
        <g fill="currentColor" opacity=".35">
          <rect x="137" y="2" width="42" height={index === 1 ? 22 : 12} rx="3" />
          <rect x="137" y={index === 1 ? 28 : 19} width="31" height="4" rx="2" />
          <rect x="137" y={index === 1 ? 35 : 28} width="39" height="4" rx="2" />
        </g>
      )}
    </svg>
  );
}

function QuoteSettings() {
  const [scene, setScene] = useState(() => useTerminalStore.getState().leftTab);
  const fields = useTerminalStore((s) => s.quoteColumns?.[scene]);
  const compact =
    useTerminalStore((s) => s.density === "compact") &&
    typeof window !== "undefined" &&
    window.matchMedia("(min-width: 1024px)").matches;
  const hasTrend = scene === "watchlist" || scene === "plan" || scene === "strong";
  function update(patch?: QuoteFields) {
    useTerminalStore.setState(({ quoteColumns }) => ({
      quoteColumns: { ...quoteColumns, [scene]: patch && { ...quoteColumns[scene], ...patch } },
    }));
  }
  return (
    <fieldset className="min-w-0 text-xs">
      <legend className="mb-2 font-medium">行情列表</legend>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
        <select
          aria-label="选择行情列表"
          value={scene}
          onChange={(e) => setScene(e.target.value as LeftPaneTab)}
          className="h-8 rounded-md bg-subtle px-2 text-ink1"
        >
          {Object.entries(lists).map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>
        {hasTrend && (
          <label className="flex cursor-pointer items-center gap-1.5">
            <input
              type="checkbox"
              className="accent-optic"
              checked={fields?.trends ?? true}
              onChange={(e) => update({ trends: e.target.checked })}
            />
            近20日走势
          </label>
        )}
        <label className="flex cursor-pointer items-center gap-1.5">
          <input
            type="checkbox"
            className="accent-optic"
            checked={fields?.details ?? !compact}
            onChange={(e) => update({ details: e.target.checked })}
          />
          第二行明细
        </label>
        <button type="button" className="ml-auto text-optic" onClick={() => update()}>
          恢复默认
        </button>
      </div>
      <div className="mt-2 grid grid-cols-2 gap-1 rounded-lg bg-app p-1">
        {[false, true].map((first) => (
          <button
            type="button"
            key={String(first)}
            className="desk-button"
            aria-pressed={Boolean(fields?.changeFirst) === first}
            onClick={() => update({ changeFirst: first })}
          >
            {first ? "涨跌幅在前" : "价格在前"}
          </button>
        ))}
      </div>
      <p className="mt-1.5 leading-5 text-ink2">
        各列表单独记忆，修改立即生效。{hasTrend && "栏宽不足时自动隐藏走势。"}
      </p>
    </fieldset>
  );
}

export function LayoutPresets({ onApply }: { onApply?: () => void }) {
  const [group, setGroup] = useState(0);
  const start = useTerminalStore((s) => s.deskStart);
  const saved = useTerminalStore((s) => s.storedLayout);
  const push = useTerminalStore((s) => s.pushToast);
  function apply(patch: Partial<LayoutPreferences>) {
    const s = useTerminalStore.getState();
    const quad =
      patch.chartLayoutMode === "quad" && !s.quadSymbols.includes(s.activeSymbol)
        ? [s.activeSymbol, ...s.quadSymbols.slice(1)]
        : s.quadSymbols;
    useTerminalStore.setState({
      ...classic,
      ...patch,
      quadSymbols: quad,
      pickMode: null,
      mobileWatchPane: "chart",
      lockedCopilotSymbol: null,
    });
    onApply?.();
  }
  return (
    <Dialog.Root
      onOpenChange={(open) => {
        if (open) setGroup(0);
      }}
    >
      <Dialog.Trigger className="desk-button">
        <LayoutDashboard size={14} />
        布局
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/50" />
        <Dialog.Content className="pgc-pop-in fixed left-1/2 top-1/2 z-50 flex max-h-[90dvh] w-[min(530px,94vw)] -translate-x-1/2 -translate-y-1/2 flex-col overflow-hidden rounded-2xl bg-panel p-4 text-ink1 shadow-2xl sm:p-5">
          <header className="mb-3 flex items-center justify-between">
            <Dialog.Title className="font-bold">看盘布局</Dialog.Title>
            <Dialog.Close className="desk-button" aria-label="关闭布局">
              <X size={16} />
            </Dialog.Close>
          </header>
          <Dialog.Description className="sr-only">
            模板立即应用。本机和跨设备的布局可以分别保存。
          </Dialog.Description>
          <div
            role="group"
            aria-label="布局项目"
            className="mb-4 grid shrink-0 grid-cols-3 gap-1 rounded-xl bg-app p-1 text-xs"
          >
            {["看盘模板", "行情与首页", "联动与同步"].map((title, i) => (
              <button
                key={title}
                type="button"
                aria-pressed={group === i}
                className="desk-button !h-9"
                onClick={() => setGroup(i)}
              >
                {title}
              </button>
            ))}
          </div>
          <div className="min-h-0 overflow-auto" key={group}>
            {group === 0 && (
              <div className="grid grid-cols-2 gap-2">
                {presets.map(({ name, desc, Icon, patch }, i) => (
                  <Dialog.Close
                    key={name}
                    onClick={() => apply(patch)}
                    className="group rounded-xl bg-subtle p-3 text-left transition-colors hover:bg-optic/10"
                  >
                    <Preview index={i} />
                    <span className="flex items-center gap-2 text-[13px] font-semibold">
                      <Icon size={16} className="text-optic" />
                      {name}
                    </span>
                    <span className="mt-1 block text-xs leading-5 text-ink2">{desc}</span>
                  </Dialog.Close>
                ))}
                <Dialog.Close
                  disabled={!saved}
                  onClick={() => saved && apply(saved)}
                  className="rounded-xl bg-subtle p-3 text-left text-[13px] text-optic enabled:hover:bg-optic/10 disabled:text-ink2"
                >
                  <div className="mb-2 flex h-10 items-center">
                    <Save size={21} />
                  </div>
                  <b>我的布局</b>
                  <span className="mt-1 block text-xs leading-5 text-ink2">
                    {saved ? "恢复上次保存的设置" : "尚未保存"}
                  </span>
                </Dialog.Close>
              </div>
            )}
            {group === 1 && (
              <>
                <QuoteSettings />
                <fieldset className="mt-4">
                  <legend className="mb-2 text-xs font-medium">打开首页时</legend>
                  <div className="grid grid-cols-3 gap-1 rounded-lg bg-app p-1">
                    {(
                      [
                        ["chart", "实盘看盘"],
                        ["overview", "今日总览"],
                        ["session", "跟随时段"],
                      ] as const
                    ).map(([id, name]) => (
                      <button
                        className="desk-button"
                        key={id}
                        aria-pressed={start === id}
                        onClick={() => useTerminalStore.setState({ deskStart: id })}
                      >
                        {name}
                      </button>
                    ))}
                  </div>
                  <p className="mt-2 text-xs leading-5 text-ink2">
                    {start === "session"
                      ? "按北京时间安排首页。盘前、午间、盘后和周末打开总览，竞价时优先显示竞价列表。行情以实际日期为准。"
                      : "已固定首页。手动切换、打开股票链接或查看提醒时保留指定内容。"}
                  </p>
                </fieldset>
              </>
            )}
            {group === 2 && (
              <div className="space-y-5">
                <WorkspacePreferences />
                <LayoutSync />
              </div>
            )}
          </div>
          <Dialog.Close
            className="mt-4 flex h-10 w-full shrink-0 items-center justify-center gap-2 rounded-[5px] bg-optic text-[13px] font-semibold text-[var(--control-ink)] hover:brightness-105"
            onClick={() => {
              useTerminalStore.setState({ storedLayout: layoutPreferences(useTerminalStore.getState()) });
              push({ title: "已在本机保存当前布局", tone: "success" });
            }}
          >
            <Save size={15} />
            {saved ? "用当前布局更新我的布局" : "保存当前布局"}
          </Dialog.Close>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
