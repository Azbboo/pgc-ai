import { safeNum } from "@/lib/formatters";
import type { AgentPickItem } from "@/types/tradingAgent";
import { filterSetups, setups, type SetupFilter, type pickSetup } from "./pickSetup";

export function SetupPills({ picks, value, onChange }: {
  picks: AgentPickItem[];
  value: SetupFilter;
  onChange: (key: SetupFilter) => void;
}) {
  const options = [{ key: "ALL", label: "全部", badgeClass: "border-optic/50 bg-optic/10 text-optic" }, ...setups] as const;
  return (
    <div role="group" aria-label="按选股思路筛选" className="flex flex-wrap gap-1 text-[11px]">
      {options.map(({ key, label, badgeClass }) => {
        const count = filterSetups(picks, key).length;
        const active = value === key;
        return (
          <button
            key={key}
            type="button"
            aria-pressed={active}
            disabled={key !== "ALL" && !count}
            onClick={() => onChange(key)}
            className={`inline-flex min-h-7 items-center gap-1 whitespace-nowrap rounded-subtle border px-1.5 font-medium sm:px-2
              focus-visible:outline-optic enabled:hover:border-optic/60 disabled:border-dashed
              ${active ? badgeClass + " font-semibold" : "border-hairline bg-panel text-ink2"}`}
          >
            {label} <span className="font-mono-num tabular-nums">{count}</span>
          </button>
        );
      })}
    </div>
  );
}

export function SetupBadge({ setup }: { setup: ReturnType<typeof pickSetup> }) {
  return (
    <span title={setup.reason} className={`shrink-0 rounded-subtle border px-1.5 py-px text-[11px] font-semibold ${setup.badgeClass}`}>
      {setup.label}
    </span>
  );
}

export function BoardBadge({ boards }: { boards: unknown }) {
  const count = safeNum(boards);
  if (!Number.isInteger(count) || count <= 0) return null;
  return <span className="font-mono-num shrink-0 rounded-subtle border border-up/35 bg-up/10 px-1 py-px text-[11px] font-semibold text-up">{count}板</span>;
}
