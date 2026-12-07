"use client";

import * as Tooltip from "@radix-ui/react-tooltip";
import { getOptionTermEntry } from "@/lib/usOptionsGlossary";

interface OptionTermTooltipProps {
  term: string;
  className?: string;
}

/**
 * Renders an international option trading acronym with a Radix Chinese hover tooltip
 * while preserving the exact acronym text for accessibility & automated probes.
 */
export function OptionTermTooltip({ term, className = "" }: OptionTermTooltipProps) {
  const entry = getOptionTermEntry(term);
  if (!entry) {
    return <span className={className}>{term}</span>;
  }

  return (
    <Tooltip.Provider delayDuration={120}>
      <Tooltip.Root>
        <Tooltip.Trigger asChild>
          <span
            tabIndex={0}
            title={`${entry.cnTitle}：${entry.summary}`}
            className={`cursor-help border-b border-dotted border-ink2/50 transition-colors hover:border-optic hover:text-ink1 ${className}`}
          >
            {entry.term}
          </span>
        </Tooltip.Trigger>
        <Tooltip.Portal>
          <Tooltip.Content
            sideOffset={6}
            className="glass-surface pgc-pop-in z-50 max-w-[240px] rounded-lg border border-line-strong px-2.5 py-2 text-[11px] leading-relaxed text-ink1 shadow-xl"
          >
            <div className="flex items-center gap-1.5 font-bold text-optic">
              <span className="font-mono-num">{entry.term}</span>
              <span>·</span>
              <span>{entry.cnTitle}</span>
            </div>
            <p className="mt-1 text-[10.5px] text-ink2">{entry.summary}</p>
            <Tooltip.Arrow className="fill-panel" />
          </Tooltip.Content>
        </Tooltip.Portal>
      </Tooltip.Root>
    </Tooltip.Provider>
  );
}
