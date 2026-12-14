"use client";

import { useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import {
  Archive,
  BookCopy,
  ChartCandlestick,
  Check,
  Download,
  FileText,
  ListPlus,
  Plus,
  Search,
} from "lucide-react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { CandlePlot } from "@/components/replay/graphics/CandlePlot";
import { dailyRows } from "@/components/replay/graphics/series";
import { fail } from "@/components/screener/studyModel";
import { checkTime } from "../notebookModel";
import { ImportMaterial } from "./ImportMaterial";
import { MethodEditor } from "./MethodEditor";
import { download, library, useWrite, kinds, type Draft, type Material, type Kind, type Ref } from "./client";
import s from "./Library.module.css";

function Chart({ material: m }: { material: Material }) {
  const [index, setIndex] = useState<number>();
  const rows = useMemo(
    () =>
      m.chart
        ? dailyRows(
            {
              name: m.title,
              symbol: m.symbol ?? "",
              bars: m.chart.bars.map((b) => (b?.close ? { ...b, close: b.close, pct_chg: null } : null)),
            },
            m.chart.dates,
            m.chart.dates.length - 1
          )
        : [],
    [m]
  );
  if (!rows.length) return null;
  const row = index == null ? null : rows[index];
  return (
    <>
      <div className="mt-4 h-72">
        <CandlePlot rows={rows} name={m.title} onSeek={setIndex} />
      </div>
      {row && (
        <Link
          className="desk-button !text-optic"
          href={"/research?" + new URLSearchParams({ day: row.time, cutoff: "1", symbol: m.symbol! })}
        >
          按 {row.time} 复核
        </Link>
      )}
    </>
  );
}

export function useMaterials(owner: string, term: string, archived = false, kind?: Kind, symbol?: string) {
  return useInfiniteQuery({
    queryKey: ["user", owner, "library", "find", term, archived, kind, symbol],
    initialPageParam: 0,
    gcTime: 0,
    retry: 1,
    enabled: !!owner,
    queryFn: ({ pageParam, signal }) =>
      library.find({ term, archived, kind, symbol, offset: pageParam }, signal),
    getNextPageParam: (page, _, offset) => (page.length === 30 ? offset + 30 : undefined),
  });
}

function Document({ owner, item, onPick }: { owner: string; item: Material; onPick: (i: Ref) => void }) {
  const [versions, setVersions] = useState(false);
  const history = useInfiniteQuery({
    queryKey: ["user", owner, "library", "versions", item.key],
    initialPageParam: undefined as number | undefined,
    gcTime: 0,
    enabled: versions,
    queryFn: ({ signal, pageParam }) => library.history(item.key, signal, pageParam),
    getNextPageParam: (rows) => ((rows.at(-1)?.revision ?? 0) > 1 ? rows.at(-1)?.revision : undefined),
  });
  return (
    <article className="min-w-0" data-research-symbols={item.symbol ?? ""}>
      <div className={s.head}>
        <b className="text-optic">{kinds[item.kind]}</b>
        {item.symbol && (
          <Link className="font-mono-num" href={"/research?symbol=" + item.symbol}>
            {item.symbol.slice(0, 6)} ↗
          </Link>
        )}
        <time className="font-mono-num text-ink2">{checkTime(item.recorded_at)}</time>
        <button className="desk-button" aria-expanded={versions} onClick={() => setVersions(!versions)}>
          第 {item.revision} 版 · 沿革
        </button>
      </div>
      {versions && (
        <div className="my-2 flex flex-wrap gap-1">
          {history.data?.pages.flat().map((v) => (
            <button
              key={v.revision}
              className="desk-button"
              aria-pressed={item.revision === v.revision}
              title={checkTime(v.recorded_at)}
              onClick={() => onPick(v)}
            >
              第 {v.revision} 版{v.archived ? " · 归档" : ""}
            </button>
          ))}
          {history.isError && (
            <button className="desk-button" onClick={() => void history.refetch()}>
              重新读取
            </button>
          )}
          {history.hasNextPage && (
            <button className="desk-button" onClick={() => void history.fetchNextPage()}>
              更早的版本
            </button>
          )}
        </div>
      )}
      <h2 className="mb-1 mt-4 text-xl font-semibold leading-normal">{item.title}</h2>
      <p className="leading-6 text-ink2">{item.source}</p>
      {item.chart && <Chart material={item} />}
      <div className={s.paper}>{item.body}</div>
    </article>
  );
}

function useRead(owner: string, ref?: Ref) {
  return useQuery({
    queryKey: ["user", owner, "library", "read", ref?.key, ref?.revision],
    gcTime: 0,
    retry: 0,
    enabled: !!ref,
    queryFn: ({ signal }) => library.open(ref!, signal),
  });
}

export function Materials({
  owner,
  initial,
  onUse,
  onMethods,
}: {
  owner: string;
  initial?: Draft;
  onUse: (m: Material) => void;
  onMethods: () => void;
}) {
  const [mode, setMode] = useState<"read" | "edit" | "add" | "method">(initial ? "add" : "read");
  const [typed, setTyped] = useState(""),
    [term, setTerm] = useState("");
  const [kind, setKind] = useState<Kind>();
  const [archived, setArchived] = useState(false);
  const [stock, setStock] = useState(false);
  const active = useTerminalStore((state) => state.activeSymbol);
  const [selection, setSelection] = useState<Ref>();
  const [pair, setPair] = useState<Ref>();
  const [comparing, setComparing] = useState(false);
  const pane = useRef<HTMLDivElement>(null);
  const query = useMaterials(owner, term, archived, kind, stock ? active : undefined);
  const found = query.data?.pages.flat() ?? [];
  const current = selection ?? found[0];
  const reader = useRead(owner, current);
  const other = useRead(owner, pair);
  const item = reader.data;
  const latest = found.find((i) => i.key === current?.key);
  const old = item && latest && latest.revision !== item.revision;
  const queued = useWrite(library.archive, (next) => {
    setSelection(undefined);
    setPair(undefined);
    setComparing(false);
    useTerminalStore
      .getState()
      .pushToast({ title: next.archived ? "已归档，可在归档中恢复" : "资料已恢复", tone: "success" });
  });
  const reset = () => {
    setSelection(undefined);
    setPair(undefined);
    setComparing(false);
    setMode("read");
  };
  const show = () => {
    if (window.matchMedia("(max-width:1023px)").matches) pane.current?.scrollIntoView({ block: "start" });
    else if (pane.current) pane.current.scrollTop = 0;
  };
  const view = (v: Ref) => {
    if (comparing && current && (v.key !== current.key || v.revision !== current.revision)) {
      setPair(v);
      setComparing(false);
    } else {
      setSelection(v);
      setPair(undefined);
      setComparing(false);
    }
    setMode("read");
    show();
  };
  const done = (m: Material) => {
    setArchived(false);
    setKind(undefined);
    setStock(false);
    setTyped("");
    setTerm("");
    reset();
    setSelection(m);
    show();
  };
  const busy = mode !== "read";
  return (
    <div className={s.space}>
      <aside className={s.index}>
        <div className={s.head}>
          <button
            className={s.primary + " flex-1"}
            disabled={busy}
            onClick={() => {
              setMode("add");
              show();
            }}
          >
            <Plus size={15} />
            收录资料
          </button>
          <button
            className="desk-button"
            disabled={busy}
            aria-pressed={archived}
            onClick={() => {
              reset();
              setArchived(!archived);
            }}
          >
            <Archive size={14} />
            归档
          </button>
        </div>
        <form
          className="flex items-center gap-1"
          onSubmit={(e) => {
            e.preventDefault();
            if (!busy) {
              setTerm(typed.trim());
              reset();
            }
          }}
        >
          <input
            aria-label="检索私人资料"
            value={typed}
            disabled={busy}
            maxLength={120}
            placeholder="标题、正文、来源或股票代码"
            onChange={(e) => {
              setTyped(e.target.value);
              if (!e.target.value) {
                setTerm("");
                reset();
              }
            }}
          />
          <button className="desk-button" disabled={busy} title="搜索资料" aria-label="搜索资料">
            <Search size={15} />
          </button>
        </form>
        <div className="grid grid-cols-2 gap-1">
          <select
            value={kind ?? ""}
            disabled={busy}
            aria-label="按资料类型筛选"
            onChange={(e) => {
              reset();
              setKind((e.target.value as Kind) || undefined);
            }}
          >
            <option value="">全部类型</option>
            {Object.entries(kinds).map(([k, v]) => (
              <option value={k} key={k}>
                {v}
              </option>
            ))}
          </select>
          <button
            className="desk-button"
            disabled={busy || !active}
            aria-pressed={stock}
            onClick={() => {
              reset();
              setStock(!stock);
            }}
          >
            只看 {active?.slice(0, 6)}
          </button>
        </div>
        <div className={s.scroll}>
          {query.isError ? (
            <button className="desk-button" onClick={() => void query.refetch()}>
              查询失败，重新获取
            </button>
          ) : (
            !found.length && (
              <p className="px-2 py-3 text-ink2">{query.isFetching ? "正在检索…" : "本次没有匹配资料"}</p>
            )
          )}
          {found.map((m) => (
            <button
              className={s.line}
              disabled={busy}
              key={m.key}
              aria-pressed={current?.key === m.key || pair?.key === m.key}
              onClick={() => view(m)}
            >
              <span className="flex items-center gap-2">
                {kinds[m.kind]}
                {m.symbol && <span className="font-mono-num">{m.symbol.slice(0, 6)}</span>}
                <time className="font-mono-num ml-auto text-[11px]">
                  {checkTime(m.recorded_at).slice(0, 10)}
                </time>
              </span>
              <b>{m.title}</b>
              <span className="line-clamp-2">{m.preview}</span>
            </button>
          ))}
          {query.hasNextPage && (
            <button
              className="desk-button w-full"
              disabled={query.isFetchingNextPage}
              onClick={() => void query.fetchNextPage()}
            >
              加载更多
            </button>
          )}
        </div>
      </aside>
      <div className={s.page + " scroll-mt-16"} ref={pane}>
        {mode === "add" || mode === "edit" ? (
          <ImportMaterial
            owner={owner}
            initial={mode === "add" ? initial : undefined}
            previous={mode === "edit" ? item : undefined}
            cancel={() => setMode("read")}
            done={done}
          />
        ) : mode === "method" && item ? (
          <MethodEditor owner={owner} source={item} done={onMethods} cancel={() => setMode("read")} />
        ) : !item ? (
          current ? (
            <p>{reader.isError ? "这份资料暂不可用，请重新选择" : "正在读取原文…"}</p>
          ) : (
            <div className={s.blank}>
              <div className={s.ill}>
                <FileText size={64} />
                <ChartCandlestick size={64} />
              </div>
              <h2 className="text-xl font-semibold">
                {archived ? "归档中没有符合条件的记录" : "把行情、笔记和原文放在一起读"}
              </h2>
              <p className="text-sm leading-7 text-ink2">
                可以保存带日期的日线，或留下一份笔记和剪报的副本。选择两份资料或同一份资料的不同版本，就能对照阅读。
              </p>
              <button
                className={s.primary + " w-fit"}
                onClick={() => {
                  setMode("add");
                  show();
                }}
              >
                <ListPlus size={16} />
                选择要收录的资料
              </button>
            </div>
          )
        ) : (
          <>
            <div className={s.head + " mb-4"}>
              {!item.archived && !old && !pair && (
                <>
                  <button className={s.primary} onClick={() => onUse(item)}>
                    引用到研究
                  </button>
                  <button className="desk-button" onClick={() => setMode("method")}>
                    提炼方法
                  </button>
                  {item.kind === "text" && (
                    <button className="desk-button" onClick={() => setMode("edit")}>
                      修订
                    </button>
                  )}
                </>
              )}
              <button
                className="desk-button"
                aria-pressed={comparing || !!pair}
                onClick={() => {
                  if (pair) setPair(undefined);
                  else setComparing(!comparing);
                }}
              >
                <BookCopy size={14} />
                {pair ? "结束对读" : comparing ? "取消选择" : "对读"}
              </button>
              <button
                className="desk-button"
                disabled={!!pair && !other.data}
                onClick={() => download(other.data ? [item, other.data] : [item])}
              >
                <Download size={14} />
                导出
              </button>
              {!old && !pair && (
                <button
                  className="desk-button ml-auto"
                  disabled={queued.isPending}
                  onClick={() => queued.mutate(item)}
                >
                  {item.archived ? "恢复资料" : "移入归档"}
                </button>
              )}
            </div>
            {comparing && (
              <p className="mb-2 flex items-center gap-2 text-optic">
                <Check size={13} />
                从目录选择另一份，或在沿革里选择其他版本
              </p>
            )}
            {old && <p className="text-gold">正在看历史版本。请选择当前版本后再用于研究。</p>}
            {queued.isError && <p className="text-gold">{fail(queued.error)}</p>}
            <div className={s.docs} data-pair={!!pair}>
              <Document owner={owner} key={item.key + item.revision} item={item} onPick={view} />
              {pair &&
                (other.data ? (
                  <Document
                    owner={owner}
                    key={"pair" + other.data.key + other.data.revision}
                    item={other.data}
                    onPick={setPair}
                  />
                ) : (
                  <p>{other.isError ? "对读资料不可用" : "正在加载…"}</p>
                ))}
            </div>
          </>
        )}
      </div>
    </div>
  );
}
