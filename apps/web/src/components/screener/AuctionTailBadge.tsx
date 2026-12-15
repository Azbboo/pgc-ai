import type { AuctionCandidateItem } from "@/types/callAuction";
import { tailPatternBadge } from "./auctionTableHelpers";

export function AuctionTailBadge({ item }: { item: AuctionCandidateItem }) {
  const tail = tailPatternBadge(item);
  if (!tail) return null;

  // Match the workspace's small-text contrast on selected and tinted rows.
  const dotColor = tail.tone === "surge"
    ? "color-mix(in srgb, var(--up) var(--direction-tone), var(--ink-1))"
    : "color-mix(in srgb, var(--gold) var(--control-tone), var(--ink-1))";

  return (
    <span
      data-tail-pattern={item.tail_pattern}
      title={tail.title}
      className={`inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded border px-1 py-0.5 font-sans text-[10px] ${tail.chipCls}`}
    >
      <span aria-hidden="true" className={`h-1.5 w-1.5 rounded-full ${tail.dotCls}`} style={{ backgroundColor: dotColor }} />
      {tail.label}
    </span>
  );
}
