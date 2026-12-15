import type { AuctionCandidateItem } from "@/types/callAuction";
import { tailPatternBadge } from "./auctionTableHelpers";

export function AuctionTailBadge({ item }: { item: AuctionCandidateItem }) {
  const tail = tailPatternBadge(item);
  if (!tail) return null;

  return (
    <span
      data-tail-pattern={item.tail_pattern}
      title={tail.title}
      className={`inline-flex shrink-0 items-center gap-1 whitespace-nowrap rounded border px-1 py-0.5 font-sans text-[10px] ${tail.chipCls}`}
    >
      <span aria-hidden="true" className={`h-1.5 w-1.5 rounded-full ${tail.dotCls}`} />
      {tail.label}
    </span>
  );
}
