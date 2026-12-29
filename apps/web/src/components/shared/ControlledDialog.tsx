"use client";

import { composing } from "@/lib/composition";
import * as Radix from "@radix-ui/react-dialog";
import { useRef, type ComponentPropsWithRef } from "react";

export { Root, Portal, Title, Description, Close } from "@radix-ui/react-dialog";

type OverlayProps = ComponentPropsWithRef<typeof Radix.Overlay>;
type ContentProps = ComponentPropsWithRef<typeof Radix.Content> & { returnTo?: string };

function mergeOverlayClass(className: string | undefined, fallback: string): string {
  if (!className) return fallback;
  if (/\bpgc-overlay-(?:backdrop|dialog|drawer|popover|tooltip)\b/.test(className)) return className;
  return `${fallback} ${className}`;
}

export function Overlay({ className, ...props }: OverlayProps) {
  return <Radix.Overlay {...props} className={mergeOverlayClass(className, "pgc-overlay-backdrop")} />;
}

/**
 * Controlled dialogs can be opened by a shortcut, a menu or several buttons.
 * With no Radix Trigger there is no default element to restore on close.
 */
export function Content({
  className,
  onEscapeKeyDown,
  onOpenAutoFocus,
  onCloseAutoFocus,
  returnTo,
  ...props
}: ContentProps) {
  const origin = useRef<{ el: HTMLElement | null; page: string } | null>(null);
  return (
    <Radix.Content
      {...props}
      className={mergeOverlayClass(className, "pgc-overlay-dialog")}
      onEscapeKeyDown={(event) => {
        if (composing(event)) event.preventDefault();
        else onEscapeKeyDown?.(event);
      }}
      onOpenAutoFocus={(event) => {
        const el = document.activeElement;
        origin.current = {
          el: el instanceof HTMLElement && el !== document.body ? el : null,
          page: location.pathname,
        };
        onOpenAutoFocus?.(event);
        const initial = (event.target as HTMLElement).querySelector<HTMLElement>("[data-initial-focus]");
        if (!event.defaultPrevented && initial) {
          event.preventDefault();
          initial.focus({ preventScroll: true });
        }
      }}
      onCloseAutoFocus={(event) => {
        const saved = origin.current;
        origin.current = null;
        onCloseAutoFocus?.(event);
        if (!saved || event.defaultPrevented || location.pathname !== saved.page) return;
        // A replacement dialog or a navigation may have already claimed focus.
        if (document.activeElement && document.activeElement !== document.body) return;
        const el = saved.el?.isConnected
          ? saved.el
          : returnTo
            ? document.querySelector<HTMLElement>(returnTo)
            : null;
        if (
          !el ||
          !el.getClientRects().length ||
          el.closest('[inert],[aria-hidden="true"]') ||
          el.matches(":disabled")
        )
          return;
        const other = document.querySelectorAll(
          '[role="dialog"][data-state="open"],[role="alertdialog"][data-state="open"]'
        );
        if (Array.from(other).some((dialog) => !dialog.contains(el))) return;
        event.preventDefault();
        el.focus({ preventScroll: true });
      }}
    />
  );
}
