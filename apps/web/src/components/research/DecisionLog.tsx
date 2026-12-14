"use client";

import type { ApiDecisionLog, ApiDecisionMark } from "@pgc-ai/api-contract";
import { useInfiniteQuery } from "@tanstack/react-query";
import {
  BellRing,
  BookOpenCheck,
  ChevronDown,
  CircleDot,
  EyeOff,
  FilePenLine,
  ListChecks,
  RefreshCw,
  Rows3,
} from "lucide-react";
import Link from "next/link";
import { useMemo } from "react";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { useScrollPlace } from "@/hooks/useScrollPlace";
import { useSheetField } from "@/hooks/useSheetField";
import { request } from "@/lib/httpClient";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { checkTime } from "./notebookModel";
import css from "./DecisionLog.module.css";

type Kind = ApiDecisionMark["kind"];
type Scope = Kind | "all";
type Page = { offset: number; through?: string };
const filters = {
  all: "全部",
  discovery: "发现",
  thesis: "判断",
  plan: "预案",
  monitor: "跟踪",
  execution: "交易",
  review: "复盘",
} as const;
const marks = {
  discovery: CircleDot,
  thesis: FilePenLine,
  plan: ListChecks,
  monitor: BellRing,
  execution: Rows3,
  review: BookOpenCheck,
};

function Links({ item, symbol, dated }: { item: ApiDecisionMark; symbol: string; dated: boolean }) {
  const { note_id, plan_id, source_day, book_id, fill, archived, voided } = item;
  const focus = fill
    ? new URLSearchParams({ tab: "fills", book: book_id || "main", fill: String(fill) })
    : undefined;
  const plan = plan_id ? new URLSearchParams({ tab: "plans", focusPlan: plan_id }) : undefined;
  if (archived) plan?.set("past", "1");
  return (
    <div className={css.links}>
      {source_day && (
        <Link href={"/research?" + new URLSearchParams({ symbol, day: source_day, cutoff: "1" })}>
          核对当日行情
        </Link>
      )}
      {!dated && note_id && (
        <Link href={"/research?" + new URLSearchParams({ symbol, tab: "mine", note: note_id })}>
          查看个人档案
        </Link>
      )}
      {!dated && plan && <Link href={"/trade?" + plan}>{archived ? "查看归档预案" : "查看当前计划"}</Link>}
      {!dated && focus && !voided && <Link href={"/trade?" + focus}>回到这笔成交</Link>}
      {!dated && book_id && !fill && !voided && (
        <Link href={"/trade?" + new URLSearchParams({ tab: "history", book: book_id, historyStock: symbol })}>
          回到持仓档案
        </Link>
      )}
    </div>
  );
}

function RecordRow({
  item,
  symbol,
  day,
  dated,
  expanded,
  toggle,
}: {
  item: ApiDecisionMark;
  symbol: string;
  day: string;
  dated: boolean;
  expanded: boolean;
  toggle: () => void;
}) {
  const Icon = marks[item.kind];
  const when = checkTime(item.recorded_at);
  const bodyId = "decision-" + item.id;
  const hasContent =
    item.details.length ||
    item.occurred ||
    item.source_day ||
    (!dated && (item.note_id || item.plan_id || item.book_id));
  const top = (
    <>
      <span className={css.icon}>
        <Icon size={15} strokeWidth={1.75} />
      </span>
      <span className={css.copy}>
        <span className={css.meta}>
          <b>{item.label}</b>
          {item.revision != null && (
            <span>
              第 <span className="font-mono-num">{item.revision}</span> 版
            </span>
          )}
          {item.source_day && item.source_day !== day && (
            <span>
              依据 <time>{item.source_day}</time>
            </span>
          )}
          {item.voided && <span className="text-gold">已撤销</span>}
          <time dateTime={item.recorded_at} title={when + " 记录"}>
            {when.slice(11)}
          </time>
        </span>
        <span
          className={
            css.summary + " " + (item.kind === "execution" || item.kind === "monitor" ? "font-mono-num" : "")
          }
        >
          {item.summary}
        </span>
      </span>
      {hasContent ? <ChevronDown size={14} className={css.chevron} /> : null}
    </>
  );
  return (
    <li className={css.row} data-kind={item.kind} data-open={expanded}>
      {hasContent ? (
        <button
          aria-expanded={expanded}
          aria-controls={expanded ? bodyId : undefined}
          className={css.head}
          onClick={toggle}
        >
          {top}
        </button>
      ) : (
        <div className={css.head}>{top}</div>
      )}
      {expanded && (
        <div id={bodyId} className={css.detail}>
          {item.occurred && (
            <p>
              实际发生　<time>{item.occurred.replace("T", " ")}</time>
            </p>
          )}
          {item.details.map((line, i) => (
            <p key={i}>{line}</p>
          ))}
          <Links symbol={symbol} item={item} dated={dated} />
        </div>
      )}
    </li>
  );
}

type Props = { symbol: string; day?: string };
function Records({ symbol, day, token, owner }: Props & { token: string; owner: string }) {
  const scope = ["decisions", owner, symbol, day].join("/");
  const [filter, choose] = useSheetField<Scope>(scope + "/filter", "all");
  const [current, expand] = useSheetField(scope + "/" + filter + "/expanded", "");
  const { element } = useScrollPlace(scope + "/" + filter);
  const query = useInfiniteQuery({
    queryKey: ["research-events", owner, "decisions", symbol, day, filter],
    queryFn: ({ pageParam, signal }) => {
      const params = new URLSearchParams({ symbol, offset: String(pageParam.offset) });
      if (filter !== "all") params.set("kind", filter);
      if (day) params.set("day", day);
      if (pageParam.through) params.set("through", pageParam.through);
      return request<ApiDecisionLog>("/user/research-notes/decisions?" + params, { token, signal });
    },
    initialPageParam: { offset: 0 } as Page,
    getNextPageParam: (last, _pages, page) => {
      const offset = page.offset + last.items.length;
      return last.items.length && offset < last.total ? { offset, through: last.through } : undefined;
    },
    gcTime: 0,
    staleTime: 0,
    retry: 1,
  });
  const first = query.data?.pages[0];
  const items = query.data?.pages.flatMap((page) => page.items) ?? [];
  const count = (key: Scope) =>
    first
      ? key === "all"
        ? Object.values(first.counts).reduce((sum, n) => sum + n, 0)
        : (first.counts[key] ?? 0)
      : null;
  const groups = useMemo(() => {
    const result = new Map<string, ApiDecisionMark[]>();
    for (const page of query.data?.pages ?? [])
      for (const item of page.items) {
        const date = checkTime(item.recorded_at).slice(0, 10);
        const group = result.get(date) ?? [];
        group.push(item);
        result.set(date, group);
      }
    return result;
  }, [query.data]);
  return (
    <div className={css.log} role="region" aria-label="我的决策记录">
      <div className={css.tools}>
        <div role="group" aria-label="筛选决策记录" className={css.filters}>
          {(Object.keys(filters) as Scope[]).map((key) => (
            <button key={key} aria-pressed={filter === key} onClick={() => choose(key)}>
              {filters[key]}
              {count(key) != null && <span className="font-mono-num">{count(key)}</span>}
            </button>
          ))}
        </div>
        <button
          aria-label="刷新决策记录"
          title="刷新决策记录"
          disabled={query.isFetching}
          onClick={() => void query.refetch()}
        >
          <RefreshCw size={14} className={query.isFetching ? "animate-spin" : ""} />
        </button>
      </div>
      <div ref={element} className={css.body + " desk-scroll"}>
        <p className={css.note}>
          {day ? (
            <>
              截至 <time>{first ? checkTime(first.through) : day}</time>
            </>
          ) : (
            "仅自己可见"
          )}{" "}
          · 按记录时间排列 · 交易仅含真实记录
        </p>
        {query.isPending && (
          <p className={css.hint} role="status">
            正在核对记录…
          </p>
        )}
        {query.isError && (
          <p role="alert" className={css.hint}>
            {first ? "更新失败，以下为上次读取的记录。" : "暂时无法读取记录。"}
            <button
              className="desk-button !text-optic"
              onClick={() => void (query.isFetchNextPageError ? query.fetchNextPage() : query.refetch())}
            >
              重新读取
            </button>
          </p>
        )}
        {first && !items.length && (
          <div className={css.hint}>
            {filter !== "all" ? (
              <>
                这个分类还没有记录。
                <button className="desk-button !text-optic" onClick={() => choose("all")}>
                  查看全部
                </button>
              </>
            ) : day ? (
              "截至所选收盘日，还没有可核对的记录。"
            ) : (
              "记录一次判断或保存观察计划后，就能从这里回看后续变化。"
            )}
          </div>
        )}
        {Array.from(groups, ([date, rows]) => (
          <div key={date} className={css.day}>
            <time dateTime={date}>{date}</time>
            <ol>
              {rows.map((item) => (
                <RecordRow
                  key={item.id}
                  item={item}
                  day={date}
                  dated={!!day}
                  symbol={symbol}
                  expanded={item.id === current}
                  toggle={() => expand(item.id === current ? "" : item.id)}
                />
              ))}
            </ol>
          </div>
        ))}
        {first && !day && first.undated_checks > 0 && (
          <p className={css.note}>{first.undated_checks} 条旧核验缺少记录时间，未列入排序。</p>
        )}
        {query.hasNextPage && (
          <button
            className="desk-button mx-auto !flex !text-optic"
            disabled={query.isFetching}
            onClick={() => void query.fetchNextPage()}
          >
            查看更早记录 · {items.length} / {first?.total}
          </button>
        )}
      </div>
    </div>
  );
}

export function DecisionLog({ symbol, day }: Props) {
  const token = useAuthStore((s) => s.accessToken);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const hidden = useTerminalStore((s) => s.privacyMode);
  const reveal = useTerminalStore((s) => s.togglePrivacyMode);
  const gate = useGuestAuthGate();
  if (!token || !owner)
    return (
      <div className={css.hint}>
        <button className="desk-button" onClick={() => gate("登录后查看自己的决策记录")}>
          登录后查看决策记录
        </button>
      </div>
    );
  if (hidden)
    return (
      <div className={css.hint}>
        <EyeOff className="mx-auto mb-2" size={22} />
        个人决策记录已隐藏。
        <button className="desk-button !text-optic" onClick={reveal}>
          显示记录
        </button>
      </div>
    );
  return <Records key={owner + symbol + day} token={token} owner={owner} symbol={symbol} day={day} />;
}
