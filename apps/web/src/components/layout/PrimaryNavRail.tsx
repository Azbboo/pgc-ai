"use client";

import * as Dialog from "@radix-ui/react-dialog";
import { Activity, BookOpenText, CandlestickChart, Ellipsis, History, Radar, ScanSearch, Sliders, X } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import type { Ref } from "react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { CN_FLIGHT_ACTS, US_FLIGHT_ACTS, TOOLBOX_GROUPS, resolveCnAct, toolHref } from "./flightDeckModel";

// Older imports may still reference the desktop entry point.
export function PrimaryNavRail(_props: { tabToolsRef?: Ref<HTMLDivElement> }) {
  return null;
}

const domesticTabs = CN_FLIGHT_ACTS.map((item, index) => ({
  ...item, Icon: [ScanSearch, CandlestickChart, BookOpenText, History][index],
}));
const usTabs = US_FLIGHT_ACTS.slice(0, 4).map((item, index) => ({
  ...item, Icon: [Activity, Radar, Sliders, CandlestickChart][index],
}));
const domesticLinks = [
  { label: "我的交易", href: "/trade" },
  { label: "市场主线", href: "/theme" },
  { label: "选股进化", href: "/screener?mode=radar" },
  { label: "情报简报", href: "/agent" },
  ...TOOLBOX_GROUPS.flatMap((group) => group.items),
];

export function MobileBottomNav() {
  const domestic = useTerminalStore((s) => s.marketMode === "CN_A");
  const view = useTerminalStore((s) => s.activeView);
  const symbol = useTerminalStore((s) => s.hideSymbols ? null : s.activeSymbol);
  const openSettings = useTerminalStore((s) => s.setSettingsModalOpen);
  const search = useSearchParams();
  const active = domestic ? resolveCnAct(view, search.toString()).act : view;
  const items = domestic ? domesticTabs : usTabs;
  const more = domestic ? domesticLinks : US_FLIGHT_ACTS.slice(4);

  return (
    <nav
      aria-label="移动端主视图导航"
      className="pgc-mobile-nav fixed inset-x-0 bottom-0 z-30 flex h-14 shrink-0 items-center justify-around bg-rail/95 px-1 backdrop-blur-md md:hidden"
    >
      {items.map(({ id, href, Icon, shortLabel }) => (
        <Link
          key={id}
          href={href}
          aria-current={active === id ? "page" : undefined}
          className={`relative flex min-h-[46px] min-w-10 flex-1 flex-col items-center gap-1 py-1 text-[11px] ${active === id ? "font-semibold text-optic" : "text-ink2"}`}
        >
          <Icon aria-hidden size={18} strokeWidth={1.8} />
          {shortLabel}
          {active === id && (
            <span aria-hidden className="absolute inset-x-[30%] -top-[5px] h-0.5 rounded-full bg-optic" />
          )}
        </Link>
      ))}
      <Dialog.Root>
        <Dialog.Trigger
          data-mobile-menu
          className={`flex min-h-[46px] min-w-10 flex-1 flex-col items-center gap-1 py-1 text-[11px] data-[state=open]:text-optic ${active === "us_review" ? "font-semibold text-optic" : "text-ink2"}`}
        >
          <Ellipsis size={18} />更多
        </Dialog.Trigger>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-40 bg-black/50" />
          <Dialog.Content
            aria-describedby={undefined}
            className="pgc-pop-in fixed inset-x-0 bottom-0 z-50 max-h-[85dvh] overflow-y-auto rounded-t-2xl border-t border-hairline bg-panel px-5 pb-[max(env(safe-area-inset-bottom),24px)] pt-3 text-ink1"
          >
            <div className="mb-3 flex items-center justify-between">
              <Dialog.Title className="font-bold">我的工作台</Dialog.Title>
              <Dialog.Close aria-label="关闭菜单" className="grid size-10 place-items-center">
                <X size={18} />
              </Dialog.Close>
            </div>
            <div className="grid grid-cols-2 gap-2 text-sm">
              {[...more, { label: "个人中心", href: "/account" }].map(({ label, href }) => (
                <Dialog.Close key={href} asChild>
                  <Link href={toolHref(href, symbol)} prefetch={false} className="rounded-lg bg-subtle p-3">
                    {label}
                  </Link>
                </Dialog.Close>
              ))}
              <Dialog.Close onClick={() => openSettings(true)} className="rounded-lg bg-subtle p-3 text-left">
                偏好设置
              </Dialog.Close>
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </nav>
  );
}
