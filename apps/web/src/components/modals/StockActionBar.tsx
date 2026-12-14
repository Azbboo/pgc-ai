import { stockIntent, stockIntents, type StockIntent } from "@/lib/stockIntents";

export const stockKeys = Object.keys(stockIntents) as StockIntent[];

export function StockActionBar({ symbol, intent }: { symbol: string; intent: StockIntent | null }) {
  return (
    <div
      role="group"
      aria-label="对当前股票操作"
      className="flex shrink-0 items-center gap-1 overflow-x-auto bg-subtle/60 px-2 py-2 text-xs sm:px-4"
    >
      <span className="font-mono-num hidden text-xs text-ink2 sm:mr-auto sm:inline">
        {symbol.split(".")[0]}
      </span>
      {stockKeys.map((id, i) => (
        <button
          key={id}
          type="button"
          className="desk-button shrink-0 !px-2"
          aria-keyshortcuts={"Alt+" + (i + 1)}
          aria-pressed={intent === id}
          onClick={() => stockIntent(id, symbol)}
          title={stockIntents[id] + " · Alt + " + (i + 1)}
        >
          {stockIntents[id]} <kbd className="pgc-kbd hidden sm:inline">⌥{i + 1}</kbd>
        </button>
      ))}
    </div>
  );
}
