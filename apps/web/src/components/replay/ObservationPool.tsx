"use client";

import { isPersonalObservation } from "@/lib/researchPoolLevels";

import * as Dialog from "@/components/shared/ControlledDialog";
import { useQuery } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { ArrowDown, ArrowUp, Check, Plus, Search, X } from "lucide-react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { api } from "@/lib/api";
import { Spark } from "./journal/Spark";
import { breadth, ranked, type ReplayStock } from "./model";
import type { ReplayControls } from "./useReplay";

type PoolProps = { stocks: ReplayStock[]; c: ReplayControls };
type Item = Pick<ReplayStock, "name" | "symbol">;

export function ObservationPool({ stocks, c }: PoolProps) {
  const [ascending, setAscending] = useState(false);
  const rows = ranked(stocks, c.index, c.period);
  if (ascending)
    rows.sort((a, b) =>
      a.change === null || b.change === null
        ? Number(a.change === null) - Number(b.change === null)
        : a.change - b.change
    );
  const counts = breadth(stocks, c.index);

  return (
    <aside className="rp-pool" aria-label="观察池">
      <div className="rp-pool-head">
        <h2>观察池</h2>
        <b>{stocks.length}</b>
        <button
          className="rp-icon"
          disabled={c.practice}
          title="调整观察池（/）"
          aria-label="调整观察池"
          onClick={() => {
            c.pause();
            c.setEdit(true);
          }}
        >
          <Search size={17} />
        </button>
      </div>
      <div className="rp-columns">
        <span>名称</span>
        <span>近10日</span>
        <button onClick={() => setAscending(!ascending)}>
          {c.period === 1 ? "涨跌幅" : c.period + "日涨幅"}
          {ascending ? <ArrowUp size={13} /> : <ArrowDown size={13} />}
        </button>
      </div>
      <div className="rp-stocks">
        {rows.map(({ stock, change }) => (
          <button
            className="rp-row"
            key={stock.symbol}
            disabled={c.practice}
            aria-pressed={stock.symbol === c.selected}
            title={stock.name + " · 按住 Shift 选择对照股"}
            onClick={(e) => (e.shiftKey ? c.compare(stock.symbol) : c.choose(stock.symbol))}
          >
            <span>
              {stock.name}
              <small>{stock.symbol.split(".")[0]}</small>
            </span>
            <Spark stock={stock} index={c.index} className="rp-spark" />
            <span className="rp-num">
              {stock.bars[c.index]?.close.toFixed(2) ?? "—"}
              <small
                style={{
                  color:
                    change === null || change === 0
                      ? "var(--replay-muted)"
                      : change > 0
                        ? "var(--up)"
                        : "var(--down)",
                }}
              >
                {change === null ? "—" : (change > 0 ? "+" : "") + change.toFixed(2) + "%"}
              </small>
            </span>
          </button>
        ))}
      </div>
      <div className="rp-breadth">
        <div>
          <span>当日涨跌</span>
          <b className="text-up">{counts.up} 涨</b>
          {counts.flat} 平<b className="text-down">{counts.down} 跌</b>
          {!!counts.missing && <span>{counts.missing} 缺</span>}
        </div>
        <div aria-hidden>
          {(["up", "flat", "down", "missing"] as const).map(
            (key) =>
              counts[key] > 0 && (
                <i
                  key={key}
                  style={{
                    flex: counts[key],
                    background:
                      key === "flat"
                        ? "var(--replay-muted)"
                        : key === "missing"
                          ? "var(--replay-line)"
                          : "var(--" + key + ")",
                  }}
                />
              )
          )}
        </div>
      </div>
    </aside>
  );
}

export function PoolEditor({ stocks, c, apply }: PoolProps & { apply: (symbols: string[]) => void }) {
  const [chosen, setChosen] = useState<Item[]>(stocks);
  const [query, setQuery] = useState("");
  const [term, setTerm] = useState("");
  const watch = useTerminalStore((s) => s.watchlistItems);
  const research = useTerminalStore((s) => s.researchPool);
  const [source, setSource] = useState<"watch" | "research">("watch");
  useEffect(() => {
    const timer = window.setTimeout(() => setTerm(query.trim()), 180);
    return () => window.clearTimeout(timer);
  }, [query]);
  const search = useQuery({
    queryKey: ["replay", "stock-search", term],
    queryFn: () => api.marketSearch(term, 25),
    enabled: Boolean(term),
    staleTime: 30000,
    retry: false,
  });
  const typing = term !== query.trim();
  const rows = typing
    ? []
    : term
      ? (search.data ?? [])
      : source === "watch"
        ? watch
        : research.filter(isPersonalObservation);
  const options = [...new Map(rows.map((s) => [s.symbol, s])).values()];
  const remove = (s: Item) => setChosen(chosen.filter((x) => x.symbol !== s.symbol));
  const done = (symbols: string[]) => {
    c.setEdit(false);
    apply(symbols);
  };
  return (
    <Dialog.Root
      open
      onOpenChange={(open) => {
        if (!open) c.setEdit(false);
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="rp-overlay" />
        <Dialog.Content className="rp-modal">
          <div className="rp-modal-title">
            <Dialog.Title>调整观察池</Dialog.Title>
            <Dialog.Close aria-label="关闭观察池" className="rp-icon">
              <X size={17} />
            </Dialog.Close>
          </div>
          <Dialog.Description>选 2 至 9 只股票一起回看。更改仅用于本次回放。</Dialog.Description>
          <label className="rp-find">
            <Search size={16} />
            <input
              type="search"
              placeholder="搜索股票、代码或拼音首字母"
              aria-label="搜索观察池股票"
              maxLength={40}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
            />
          </label>
          <div className="rp-picks">
            {chosen.map((s) => (
              <button key={s.symbol} onClick={() => remove(s)} aria-label={"移除" + s.name}>
                {s.name}
                <X size={12} />
              </button>
            ))}
            {chosen.length > 0 && <button onClick={() => setChosen([])}>清空</button>}
          </div>
          <div className="rp-sources">
            {query.trim() ? (
              <span>搜索结果</span>
            ) : (
              <>
                <button aria-pressed={source === "watch"} onClick={() => setSource("watch")}>
                  我的自选
                </button>
                <button aria-pressed={source === "research"} onClick={() => setSource("research")}>
                  研究池
                </button>
              </>
            )}
            {!query.trim() && options.length > 0 && (
              <button onClick={() => setChosen(options.slice(0, 9))}>
                换成{options.length > 9 ? "前 9 只" : "全部"}
              </button>
            )}
          </div>
          <div className="rp-results">
            {!options.length && (
              <p role="status">
                {typing || search.isFetching
                  ? "正在搜索…"
                  : term
                    ? search.isError
                      ? "暂时无法搜索，请稍后再试"
                      : "未找到匹配股票"
                    : "暂无股票，可按代码或名称搜索"}
              </p>
            )}
            {options.map((s) => {
              const present = chosen.some((item) => item.symbol === s.symbol);
              return (
                <button
                  key={s.symbol}
                  disabled={!present && chosen.length >= 9}
                  onClick={() => (present ? remove(s) : setChosen([...chosen, s]))}
                  aria-pressed={present}
                >
                  {s.name}
                  <span className="rp-num">{s.symbol.split(".")[0]}</span>
                  {present ? <Check size={15} /> : <Plus size={15} />}
                </button>
              );
            })}
          </div>
          <div className="rp-actions">
            <button onClick={() => done([])}>恢复首日成交额排序</button>
            <button
              disabled={chosen.length < 2}
              className="rp-primary"
              onClick={() => done(chosen.map((s) => s.symbol))}
            >
              回放所选 · {chosen.length}/9
            </button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
