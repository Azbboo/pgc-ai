"use client";

import { useState } from "react";
import { Columns3, Unlink, Link2 } from "lucide-react";
import { canFollow, followPending, groupNames, readGroupValue } from "@/hooks/useWindowGroup";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

export function WorkspacePreferences() {
  const navMode = useTerminalStore((s) => s.navMode);
  const professional = useTerminalStore((s) => s.professional);
  const group = useTerminalStore((s) => s.windowGroup);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const hidden = useTerminalStore((s) => s.hideSymbols);
  const [supported] = useState(() => typeof BroadcastChannel !== "undefined");
  return (
    <fieldset className="space-y-2 text-xs">
      <legend className="mb-0.5 text-[13px] font-semibold">工作模式</legend>
      <div className="grid grid-cols-2 gap-1 rounded-xl bg-subtle p-1">
        {[false, true].map((enabled) => (
          <button
            key={String(enabled)}
            type="button"
            className="desk-button"
            aria-pressed={professional === enabled}
            onClick={() => useTerminalStore.setState({ professional: enabled })}
          >
            {enabled && <Columns3 size={13} />}
            {enabled ? "专业模式" : "标准模式"}
          </button>
        ))}
      </div>
      <p className="leading-5 text-ink2">
        {professional
          ? "看盘时可直接切换窗口组，快速定位计划、事件和盯盘规则。"
          : navMode === "flight"
            ? "专业模式可在看盘时联动窗口，并从工具箱直达计划、事件与规则。"
            : "专业模式可在看盘时联动窗口，并从工具条直达计划、事件与规则。"}
      </p>
      <div className="flex flex-wrap items-center gap-2 pt-1">
        <span className="font-medium">窗口联动</span>
        {supported && owner ? (
          <div className="ml-auto flex gap-1">
            {Object.entries(groupNames).map(([key, name]) => (
              <button
                key={key}
                className="desk-button"
                type="button"
                disabled={hidden}
                aria-pressed={group === key}
                onClick={() =>
                  useTerminalStore.setState({ windowGroup: readGroupValue(key), waitingSymbol: null })
                }
              >
                {key === "off" ? <Unlink size={12} /> : <Link2 size={12} />}
                {name}
              </button>
            ))}
          </div>
        ) : (
          <span className="text-ink2">{owner ? "浏览器暂不支持联动" : "登录后可联动多个窗口"}</span>
        )}
      </div>
      {owner && supported && (
        <p className="leading-5 text-ink2">
          {hidden
            ? "股票与合约已遮挡，窗口联动暂停。"
            : "在同一浏览器的两个看盘窗口选择同组，即可联动同一市场的标的。输入、回看和弹窗操作期间暂停。"}
        </p>
      )}
    </fieldset>
  );
}

export function WindowGroupControl() {
  const group = useTerminalStore((s) => s.windowGroup);
  const professional = useTerminalStore((s) => s.professional);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const waiting = useTerminalStore((s) => s.waitingSymbol);
  const enabled = useTerminalStore(canFollow);
  const hidden = useTerminalStore((s) => s.hideSymbols);
  if (!owner || hidden || (group === "off" && !professional)) return null;
  return (
    <div className="hidden shrink-0 items-center gap-1 text-xs lg:flex">
      <select
        className="h-7 rounded-md bg-subtle px-1.5 text-ink1"
        value={group}
        aria-label="切换窗口联动组"
        onChange={(e) =>
          useTerminalStore.setState({ windowGroup: readGroupValue(e.target.value), waitingSymbol: null })
        }
      >
        {Object.entries(groupNames).map(([key, name]) => (
          <option value={key} key={key}>
            {name}
          </option>
        ))}
      </select>
      {waiting && (
        <button
          className="desk-button !text-optic"
          onClick={followPending}
          disabled={!enabled}
          title={enabled ? "跟随同组窗口" : "返回最新行情并退出输入或弹窗后可跟随"}
        >
          跟随 {waiting.split(".")[0]}
        </button>
      )}
    </div>
  );
}

export function ResearchShortcuts({ onSelect }: { onSelect?: () => void }) {
  const professional = useTerminalStore((s) => s.professional);
  const privacy = useTerminalStore((s) => s.hideResearch);
  if (!professional || privacy) return null;
  return (
    <>
      <button
        className="desk-button"
        onClick={() => {
          onSelect?.();
          useTerminalStore.setState({
            leftTab: "plan",
            leftPaneCollapsed: false,
            focusMode: false,
            mobileWatchPane: "list",
            watchPanel: "chart",
          });
        }}
      >
        计划
      </button>
      {(["intel", "rules"] as const).map((tab) => (
        <button
          type="button"
          key={tab}
          className="desk-button"
          onClick={() => {
            onSelect?.();
            useTerminalStore.setState({
              rightTab: tab,
              rightPaneCollapsed: false,
              focusMode: false,
              mobileWatchPane: "assistant",
              watchPanel: "chart",
            });
          }}
        >
          {tab === "intel" ? "事件" : "规则"}
        </button>
      ))}
    </>
  );
}
