import { useEffect, useId, useState } from "react";
import Link from "next/link";
import { ArrowUpRight, Plus, RefreshCw, Search } from "lucide-react";
import { useQuery, type QueryKey } from "@tanstack/react-query";
import type { ApiTodayPlanDeskPayload } from "@pgc-ai/api-contract";
import { ClosePreparation } from "@/components/trade/ClosePreparation";
import { usePlans } from "@/components/trade/usePlans";
import { composing } from "@/lib/composition";
import { api } from "@/lib/api";
import { TodayPlanAuctionImportModal } from "./TodayPlanAuctionImportModal";
import { number, pastedCodes, type Save } from "./model";
import css from "./Plan.module.css";

function QuickSearch({ save, busy }: { save: Save; busy: boolean }) {
  const [text, setText] = useState("");
  const [term, setTerm] = useState("");
  const [open, setOpen] = useState(false);
  const [index, setIndex] = useState(0);
  const id = useId();
  const codes = pastedCodes(text);
  const query = text.trim();
  useEffect(() => {
    const timer = window.setTimeout(() => setTerm(query), 120);
    return () => window.clearTimeout(timer);
  }, [query]);
  const search = useQuery({
    queryKey: ["plan-search", term],
    queryFn: () => api.marketSearch(term, 8),
    enabled: !!term && term === query && open && codes.length <= 1,
    retry: false,
    staleTime: 60_000,
  });
  const hits = term === query && codes.length <= 1 ? search.data ?? [] : [];
  const choose = async (symbol?: string) => {
    const symbols = symbol ? [symbol] : codes.length ? codes : hits[index] ? [hits[index].symbol] : [];
    if (!symbols.length || symbols.length > 20 || busy) return;
    if (await save({ kind: "add", body: { symbols, origin_tag: "手动秒加" } })) {
      setText("");
      setOpen(false);
    }
  };
  const change = (input: string) => {
    setText(input);
    setOpen(true);
    setIndex(0);
  };
  return (
    <div className={css.search} onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setOpen(false); }}>
      <Search size={16} />
      <input aria-label="搜索股票加入今日预案" role="combobox" aria-expanded={open && !!query}
        aria-controls={id} aria-autocomplete="list" autoComplete="off" readOnly={busy}
        aria-activedescendant={open && hits[index] ? id + index : undefined}
        value={text} placeholder="代码、简称、首字母或批量粘贴"
        onChange={(e) => change(e.target.value)} onFocus={() => setOpen(true)}
        onPaste={(e) => {
          const pasted = e.clipboardData.getData("text");
          if (/[\r\n]/.test(pasted)) {
            e.preventDefault();
            change(pasted.replace(/\s+/g, " "));
          }
        }}
        onKeyDown={(e) => {
          if (composing(e.nativeEvent)) return;
          if (e.key === "Escape") setOpen(false);
          if (e.key === "Enter") { e.preventDefault(); void choose(); }
          if (hits.length && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
            e.preventDefault();
            setIndex((index + (e.key === "ArrowDown" ? 1 : -1) + hits.length) % hits.length);
            setOpen(true);
          }
        }} />
      <button disabled={busy || (!codes.length && !hits.length) || codes.length > 20}
        onClick={() => choose()}><Plus size={14}/>加入{codes.length > 1 ? " " + codes.length : ""}</button>
      {open && query && <div role="listbox" id={id} className={css.hits}>
        {hits.map((hit, i) => (
          <button role="option" id={id + i} aria-selected={i === index} key={hit.symbol}
            onMouseDown={(e) => e.preventDefault()} onClick={() => choose(hit.symbol)}>
            <strong>{hit.name}</strong><span>{hit.code}</span><span>{hit.industry}</span>
            <b>{number(hit.price)}</b><Plus size={14} />
          </button>
        ))}
        {!hits.length && <p>{codes.length > 20 ? "一次最多加入 20 只" : codes.length
          ? "按回车加入 " + codes.length + " 只股票" : term !== query || search.isFetching
            ? "正在查找…" : search.isError ? "搜索暂不可用，可输入六位代码加入" : "未找到股票，请核对代码或简称"}</p>}
      </div>}
    </div>
  );
}

export function TodayPlanToolbar({ data, deskQueryKey, save, busy, refresh, refreshing }: {
  data: ApiTodayPlanDeskPayload; deskQueryKey?: QueryKey; save: Save; busy: boolean; refresh: () => void; refreshing: boolean;
}) {
  const plans = usePlans(false, true, true);
  return (
    <header className={"pgc-workspace-bar " + css.toolbar}>
      <div className={css.heading}>
        <h1>今日预案</h1>
        <span><time className="font-mono-num">{data.trade_date}</time> · {data.auction_phase_label}</span>
      </div>
      <QuickSearch save={save} busy={busy} />
      <div className={css.tools}>
        <TodayPlanAuctionImportModal day={data.trade_date} deskQueryKey={deskQueryKey} busy={busy} save={save}/>
        <ClosePreparation plans={plans.data ?? []} />
        <Link href="/trade?tab=plan&past=1">历史归档 <ArrowUpRight size={13}/></Link>
        <button onClick={refresh} aria-label="刷新预案" title="刷新预案" disabled={refreshing}>
          <RefreshCw size={14} className={refreshing ? "animate-spin" : ""}/>
        </button>
      </div>
    </header>
  );
}
