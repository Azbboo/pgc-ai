"use client";

import { useRef, useState } from "react";
import * as Tooltip from "@radix-ui/react-tooltip";
import { CircleHelp } from "lucide-react";

export function InfoTip({ content, label = "查看说明" }: { content: string; label?: string }) {
  const trigger = useRef<HTMLButtonElement>(null);
  const [state, setState] = useState<"closed" | "preview" | "clicked">("closed");
  return (
    <Tooltip.Provider delayDuration={120}>
      <Tooltip.Root open={state !== "closed"} onOpenChange={(open) => {
        setState((current) => open ? current === "clicked" ? current : "preview" : "closed");
      }}>
        <Tooltip.Trigger
          ref={trigger}
          type="button"
          aria-label={label}
          aria-expanded={state !== "closed"}
          className="inline-flex size-6 shrink-0 items-center justify-center rounded-subtle text-ink1 hover:bg-subtle"
          onPointerDown={(event) => event.preventDefault()}
          onClick={(event) => {
            // Radix normally dismisses a tooltip on press. Allow touch and keyboard toggling.
            event.preventDefault();
            event.stopPropagation();
            setState((current) => current === "clicked" ? "closed" : "clicked");
          }}
        >
          <CircleHelp aria-hidden size={14} />
        </Tooltip.Trigger>
        <Tooltip.Portal>
          <Tooltip.Content
            onPointerDownOutside={(event) => {
              if (event.target instanceof Node && trigger.current?.contains(event.target)) event.preventDefault();
            }}
            sideOffset={4}
            collisionPadding={12}
            className="pgc-overlay-tooltip font-mono-num z-[150] max-h-[var(--radix-tooltip-content-available-height)] max-w-[min(20rem,calc(100vw-24px))] overflow-y-auto whitespace-pre-line break-words rounded-subtle border border-line-strong bg-panel px-3 py-2 text-xs leading-5 text-ink1 shadow-lg"
          >
            {content}
          </Tooltip.Content>
        </Tooltip.Portal>
      </Tooltip.Root>
    </Tooltip.Provider>
  );
}
