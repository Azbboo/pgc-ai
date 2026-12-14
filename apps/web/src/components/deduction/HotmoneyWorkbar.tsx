import type { ReactNode } from "react";
import Link from "next/link";

export type HotmoneyNav = {
  hotmoneySub: "lhb" | "holdings";
  onChangeSub: (tab: HotmoneyNav["hotmoneySub"]) => void;
};

export function HotmoneyWorkbar({ hotmoneySub, onChangeSub, children }: HotmoneyNav & { children?: ReactNode }) {
  return (
    <nav aria-label="游资龙虎榜视图"
      className="flex h-9 shrink-0 items-center gap-2 overflow-x-auto whitespace-nowrap border-b border-hairline bg-panel px-3 text-[11px] text-ink2">
      {(["lhb", "holdings"] as const).map((tab) => (
        <button type="button" key={tab} aria-pressed={hotmoneySub === tab} onClick={() => onChangeSub(tab)}
          className={`h-full shrink-0 border-b-2 px-1 text-xs font-semibold ${hotmoneySub === tab
            ? "border-optic text-ink1" : "border-transparent hover:text-ink1"}`}>
          {tab === "lhb" ? "当日龙虎榜" : "游资持仓榜"}
        </button>
      ))}
      <span className="h-4 w-px shrink-0 bg-[var(--line-strong)]" />
      {children}
      <Link href="/agent?mode=kol" className="ml-auto shrink-0 px-1 font-semibold text-optic hover:underline">游资胜率榜 ↗</Link>
    </nav>
  );
}
