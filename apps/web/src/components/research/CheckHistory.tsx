"use client";

import Link from "next/link";
import { useState } from "react";
import { useInfiniteQuery } from "@tanstack/react-query";
import { ChevronDown, History } from "lucide-react";
import { researchNotesApi, type ResearchNote } from "@/lib/researchNotesApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { fmtPrice } from "@/lib/formatters";
import { beforeDecision, checkTime, followUp } from "./notebookModel";

const labels = { waiting: "等待核验", updated: "证据已更新", due: "到期核验", stopped: "已停止" };
const issues = {
  missing_stock: "当日缺少这只股票的行情",
  invalid_close: "当日未取得有效收盘价",
  no_snapshot: "还没有可用的收盘快照",
  history_unavailable: "原有核验记录暂不可读",
};

function Observations({ note }: { note: ResearchNote }) {
  const token = useAuthStore((s) => s.accessToken);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const full = useTerminalStore((s) => s.openFullWatch);
  const query = useInfiniteQuery({
    queryKey: ["user", owner, "research-checks", note.id, note.history_count],
    initialPageParam: 0,
    queryFn: ({ pageParam, signal }) => researchNotesApi.checks(token!, note.id, pageParam, signal),
    enabled: Boolean(owner && token),
    getNextPageParam: (page, _all, offset) => {
      const next = offset + page.checks.length;
      return page.checks.length && next < page.total ? next : undefined;
    },
    retry: 1,
    staleTime: 60_000,
    gcTime: 0,
  });
  const checks = query.data?.pages.flatMap((p) => p.checks) ?? [];
  return (
    <div className="mt-3 space-y-2">
      <p className="leading-5 text-ink2">按核验时间倒序。未复权日线，涨跌幅按原记录中的前收盘价计算。</p>
      {query.isPending && <p role="status">正在读取核验记录…</p>}
      {checks.map((row, i) => (
        <section key={i} className="rounded-lg bg-panel px-3 py-2.5">
          <div className="flex flex-wrap items-center gap-x-2">
            <time className="font-mono-num font-semibold">{row.as_of}</time>
            {row.status === "archived" && <span className="text-ink2">早期记录</span>}
            {row.status === "due" && <span className="text-gold">到期核验</span>}
            {checks[i + 1]?.as_of === row.as_of && <span className="text-optic">同日更新</span>}
            <Link
              className="ml-auto text-optic"
              prefetch={false}
              href={"/replay?focus=" + encodeURIComponent(note.symbol) + "&day=" + row.as_of}
            >
              回看当日
            </Link>
          </div>
          <p className="mt-1 break-words text-ink1">{row.evidence}</p>
          {row.close != null && (
            <p className="text-ink2">
              前收盘价
              <span className="font-mono-num ml-2">
                {row.prev_close == null ? "未留存" : fmtPrice(row.prev_close) + " 元"}
              </span>
            </p>
          )}
          <div className="mt-1 flex flex-wrap items-center justify-between gap-1">
            <time className="font-mono-num text-[11px] text-ink2">
              {row.checked_at ? "核验于 " : ""}
              {checkTime(row.checked_at)}
            </time>
            <button
              type="button"
              className="text-optic"
              title="向当前副驾驶提问，引用这次核验的原记录"
              onClick={() => full(note.symbol, { rightTab: "copilot", question: followUp(note, row) })}
            >
              引用这条记录追问
            </button>
          </div>
        </section>
      ))}
      {query.isError ? (
        <button
          type="button"
          className="desk-button text-gold"
          onClick={() => void (query.isFetchNextPageError ? query.fetchNextPage() : query.refetch())}
        >
          核验记录暂时无法读取，重试
        </button>
      ) : (
        query.hasNextPage && (
          <button
            type="button"
            disabled={query.isFetchingNextPage}
            className="desk-button !text-optic"
            onClick={() => void query.fetchNextPage()}
          >
            {query.isFetchingNextPage ? "读取中…" : "更早的记录"}
          </button>
        )
      )}
    </div>
  );
}

export function CheckHistory({ note }: { note: ResearchNote }) {
  const [open, setOpen] = useState(false);
  const { tracking: task, last_attempt: attempt } = note;
  if (!task) return null;
  const beforeNote = beforeDecision(note);
  const stale = task.status === "waiting" || !!attempt?.issue;
  return (
    <div className="rounded-lg bg-subtle p-3 leading-5">
      <div className="flex flex-wrap items-center justify-between gap-x-2">
        <b className={task.status === "due" ? "text-gold" : "text-optic"}>
          {task.active && attempt?.issue
            ? "等待补齐"
            : beforeNote && task.status === "updated"
              ? "历史参照"
              : labels[task.status]}
        </b>
        {!!note.history_count && (
          <button
            type="button"
            aria-expanded={open}
            className="inline-flex items-center gap-1 py-1 text-ink1"
            onClick={() => setOpen(!open)}
          >
            <History size={13} />
            核验记录 <span className="font-mono-num">{note.history_count}</span>
            <ChevronDown size={13} className={open ? "rotate-180" : ""} />
          </button>
        )}
      </div>
      {attempt?.issue && (
        <p className="text-gold">
          {attempt.as_of && <time>{attempt.as_of} </time>}
          {issues[attempt.issue] ?? "资料暂缺"}
          {task.active && "，下次核验时重试"}。
        </p>
      )}
      {task.as_of && (
        <p className="break-words text-ink1">
          {stale && "上次有效记录 "}
          <time className="font-mono-num mr-2">{task.as_of}</time>
          {task.evidence}
        </p>
      )}
      {beforeNote && <p className="text-gold">收盘记录早于这条判断，仅作背景参考。</p>}
      {attempt && (
        <p className="mt-1 text-[11px] text-ink2">
          {attempt.issue ? "发现缺口" : "核验时间"}{" "}
          <time className="font-mono-num">{checkTime(attempt.checked_at)}</time>
        </p>
      )}
      {open && <Observations note={note} />}
    </div>
  );
}
