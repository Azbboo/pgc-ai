"use client";

import Link from "next/link";
import { EyeOff } from "lucide-react";
import { useTerminalStore, type TerminalStore } from "@/stores/useTerminalStore";
import type { WorkstationView } from "@/types/terminal";

const fields = {
  privacyMode: "交易金额",
  hideIdentity: "账户身份",
  hideSymbols: "股票与合约",
  hideResearch: "研究与笔记",
} as const;
type Key = keyof typeof fields;
const keys = Object.keys(fields) as Key[];

export function privacyCover(view: WorkstationView, symbols: boolean, research: boolean): Key | null {
  if (symbols) return "hideSymbols";
  if (research && ["screener", "plan", "trade", "review", "agent", "intel", "research", "us_review", "us_lab"].includes(view))
    return "hideResearch";
  return null;
}

function setPrivacy(patch: Partial<Pick<TerminalStore, Key>>) {
  useTerminalStore.setState({
    ...patch,
    toasts: [],
    planDraft: null,
    ...(patch.hideSymbols || patch.hideResearch
      ? {
          commandPaletteOpen: false,
          stockContextMenu: null,
          quickViewSymbol: null,
          waitingSymbol: null,
          drillModalOpen: false,
          seatDossierTrader: null,
          notificationDrawerOpen: false,
          pickMode: null,
        }
      : {}),
  });
}

function PrivacySwitch({ field }: { field: Key }) {
  const active = useTerminalStore((s) => s[field]);
  return (
    <button
      role="switch"
      type="button"
      aria-label={"隐藏" + fields[field]}
      aria-checked={active}
      onClick={() => setPrivacy({ [field]: !active })}
      className="flex min-h-10 items-center justify-between gap-2 rounded-lg bg-subtle px-3 py-1.5 text-xs text-ink1"
    >
      {fields[field]}
      <span
        className={
          "flex h-5 w-9 shrink-0 items-center rounded-full p-[3px] transition-colors " +
          (active ? "bg-optic" : "bg-ink2/50")
        }
      >
        <i
          className={
            "h-3.5 w-3.5 rounded-full bg-white shadow transition-transform " + (active ? "translate-x-4" : "")
          }
        />
      </span>
    </button>
  );
}

export function PrivacyControls() {
  const all = useTerminalStore((s) => keys.every((k) => s[k]));
  return (
    <fieldset className="space-y-2">
      <div className="flex items-center justify-between text-[13px] font-semibold">
        <span>隐私遮挡</span>
        <button
          type="button"
          className="text-xs font-medium text-optic"
          onClick={() =>
            setPrivacy({ privacyMode: !all, hideIdentity: !all, hideSymbols: !all, hideResearch: !all })
          }
        >
          {all ? "全部显示" : "全部隐藏"}
        </button>
      </div>
      <div className="grid grid-cols-2 gap-2">
        {keys.map((field) => (
          <PrivacySwitch field={field} key={field} />
        ))}
      </div>
      <p className="text-xs leading-5 text-ink2">
        遮挡会收起含相关内容的列表、图表和弹窗。先保存正在编辑的内容。金额开关也可从顶栏快速切换。
      </p>
    </fieldset>
  );
}

export function PrivacyCover({ field, standalone = false }: { field: Key; standalone?: boolean }) {
  const route = useTerminalStore((s) => (s.marketMode === "US" ? "/us/options" : "/"));
  return (
    <section
      className={
        "flex h-full min-h-36 flex-col items-center justify-center gap-3 bg-app px-3 py-5 text-center text-sm text-ink1" +
        (standalone ? " min-h-dvh" : "")
      }
    >
      <EyeOff size={24} className="text-ink2" />
      <p>{fields[field]}已隐藏</p>
      <div className="flex flex-wrap justify-center gap-2 text-xs">
        <button className="desk-button !text-optic" onClick={() => setPrivacy({ [field]: false })}>
          显示{fields[field]}
        </button>
        {standalone ? (
          <Link className="desk-button" href={route}>
            返回看盘
          </Link>
        ) : (
          <button
            className="desk-button"
            onClick={() => useTerminalStore.getState().setSettingsModalOpen(true)}
          >
            调整遮挡范围
          </button>
        )}
      </div>
    </section>
  );
}
