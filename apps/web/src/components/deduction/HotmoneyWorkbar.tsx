import type { ReactNode } from "react";

export const hotmoneyViews = ["lhb", "holdings", "seats"] as const;
const labels = { lhb: "当日龙虎榜", holdings: "游资持仓榜", seats: "席位胜率榜" };

export type HotmoneyNav = {
  hotmoneySub: (typeof hotmoneyViews)[number];
  onChangeSub: (tab: HotmoneyNav["hotmoneySub"]) => void;
};

export function HotmoneyWorkbar({ hotmoneySub, onChangeSub, children }: HotmoneyNav & { children?: ReactNode }) {
  return (
    <nav aria-label="游资龙虎榜视图"
      className="flex h-9 shrink-0 items-center gap-2 overflow-x-auto whitespace-nowrap border-b border-hairline bg-panel px-3 text-[11px] text-ink2">
      {hotmoneyViews.map((tab) => (
        <button type="button" key={tab} aria-pressed={hotmoneySub === tab} onClick={() => onChangeSub(tab)}
          className={`h-full shrink-0 border-b-2 px-1 text-xs font-semibold ${hotmoneySub === tab
            ? "border-optic text-ink1" : "border-transparent hover:text-ink1"}`}>
          {labels[tab]}
        </button>
      ))}
      {children && <span className="h-4 w-px shrink-0 bg-[var(--line-strong)]" />}
      {children}
    </nav>
  );
}
