"use client";

import * as Dialog from "@radix-ui/react-dialog";
import { Ellipsis, X, type LucideIcon } from "lucide-react";
import { IntentLink } from "./IntentLink";
import { useTerminalStore } from "@/stores/useTerminalStore";

type MobileTab = { id: string; Icon: LucideIcon; href: string; shortLabel: string };
export type MoreLink =
  | { label: string; href: string; Icon?: LucideIcon; highlight?: boolean; action?: undefined }
  | { label: string; action: () => void; Icon?: LucideIcon; highlight?: boolean; href?: undefined };

type MobileNavProps = {
  items: readonly MobileTab[];
  active: string;
  more: readonly MoreLink[];
};

export function MobileNavBar({ items, active, more }: MobileNavProps) {
  const openSettings = useTerminalStore((s) => s.setSettingsModalOpen);
  const secondaryActive = !items.some((item) => item.id === active);

  return (
    <nav
      aria-label="移动端主视图导航"
      data-tour="nav-rail"
      data-tour-surface="mobile"
      className="pgc-mobile-nav fixed inset-x-0 bottom-0 z-30 flex h-14 shrink-0 items-center justify-around bg-rail/95 px-1 backdrop-blur-md md:hidden"
    >
      {items.map(({ id, href, Icon, shortLabel }) => (
        <IntentLink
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
        </IntentLink>
      ))}
      <Dialog.Root>
        <Dialog.Trigger
          data-mobile-menu
          className={`flex min-h-[46px] min-w-10 flex-1 flex-col items-center gap-1 py-1 text-[11px] data-[state=open]:text-optic ${secondaryActive ? "font-semibold text-optic" : "text-ink2"}`}
        >
          <Ellipsis size={18} />更多
        </Dialog.Trigger>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-40 bg-black/50" />
          <Dialog.Content
            aria-describedby={undefined}
            className="pgc-pop-in fixed inset-x-0 bottom-0 z-50 max-h-[85dvh] overflow-y-auto rounded-t-card border-t border-hairline bg-panel px-5 pb-[max(env(safe-area-inset-bottom),24px)] pt-3 text-ink1"
          >
            <div className="mb-3 flex items-center justify-between">
              <Dialog.Title className="font-bold">我的工作台</Dialog.Title>
              <Dialog.Close aria-label="关闭菜单" className="grid size-10 place-items-center">
                <X size={18} />
              </Dialog.Close>
            </div>
            <div className="grid grid-cols-2 gap-2 text-sm">
              {more.map((item) => {
                const { label, Icon, highlight } = item;
                const cls = `flex items-center gap-2 rounded-lg p-3 ${
                  highlight ? "col-span-2 bg-[var(--control-selected)] text-optic" : "bg-subtle"
                }`;
                if (item.action) {
                  return (
                    <Dialog.Close key={label} onClick={item.action} className={cls}>
                      {Icon && <Icon size={16} aria-hidden />}
                      {label}
                    </Dialog.Close>
                  );
                }
                return (
                  <Dialog.Close key={item.href} asChild>
                    <IntentLink href={item.href} className={cls}>
                      {Icon && <Icon size={16} aria-hidden />}
                      {label}
                    </IntentLink>
                  </Dialog.Close>
                );
              })}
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
