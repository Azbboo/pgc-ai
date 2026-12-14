"use client";

import { useSymbolSwipe } from "@/hooks/useSymbolSwipe";
import * as Dialog from "@radix-ui/react-dialog";
import { useRef, type KeyboardEvent, type ReactNode } from "react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import styles from "./StockPreview.module.css";

export function PreviewHeading({ children, className }: { children: ReactNode; className: string }) {
  const symbol = useTerminalStore((s) => s.quickViewSymbol);
  const step = useTerminalStore((s) => s.stepQuickView);
  const canMove = useTerminalStore((s) => s.quickViewQueue.length > 1 && s.quickViewIndex >= 0);
  const swipe = useSymbolSwipe(symbol ?? "", step, canMove);
  return (
    <header className={className} {...swipe}>
      {children}
    </header>
  );
}

export function PreviewFrame({
  children,
  onKeyDown,
}: {
  children: ReactNode;
  onKeyDown: (e: KeyboardEvent<HTMLDivElement>) => void;
}) {
  const close = useTerminalStore((s) => s.closeQuickView);
  const ref = useRef<HTMLDivElement>(null);
  const trigger = useRef<HTMLElement | null>(null);
  const returning = useRef(false);
  return (
    <Dialog.Root
      open
      onOpenChange={(value) => {
        if (!value) {
          returning.current = true;
          close();
        }
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className={styles.backdrop} />
        <Dialog.Content
          ref={ref}
          className={styles.preview}
          tabIndex={-1}
          onKeyDown={onKeyDown}
          onOpenAutoFocus={(e) => {
            e.preventDefault();
            const el = document.activeElement;
            trigger.current = el instanceof HTMLElement && el !== document.body ? el : null;
            ref.current?.focus({ preventScroll: true });
          }}
          onCloseAutoFocus={(e) => {
            e.preventDefault();
            if (
              returning.current &&
              trigger.current?.isConnected &&
              !useTerminalStore.getState().quickViewSymbol
            )
              trigger.current.focus({ preventScroll: true });
          }}
        >
          <Dialog.Description className="sr-only">
            按左右方向键切换股票，按退出键返回原位置
          </Dialog.Description>
          {children}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
