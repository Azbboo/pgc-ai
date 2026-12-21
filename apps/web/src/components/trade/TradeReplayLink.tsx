import Link from "next/link";
import { History } from "lucide-react";
import { tradeReplayHref, type Fill } from "./journal";

export function TradeReplayLink({ fill, showName = false }: { fill: Fill; showName?: boolean }) {
  const href = tradeReplayHref(fill);
  if (!href) return null;
  const label = "回放" + fill.name + "截至 " + fill.at.slice(0, 10) + " 的收盘走势";
  return (
    <Link
      href={href}
      prefetch={false}
      title={label}
      aria-label={label}
      className="inline-flex min-h-8 items-center gap-1.5 whitespace-nowrap rounded-subtle bg-optic/10 px-2 text-optic hover:bg-optic/20 focus-visible:outline focus-visible:outline-optic"
    >
      <History size={14} />
      {showName ? fill.name : "回放成交日"}
    </Link>
  );
}
