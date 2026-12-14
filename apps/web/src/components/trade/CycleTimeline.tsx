"use client";

import { useState, type ReactNode } from "react";
import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import {
  ArrowUpRight,
  Bell,
  BookOpenText,
  CheckCheck,
  ListChecks,
  NotebookPen,
  ReceiptText,
  ScanEye,
  ScrollText,
  Sparkle,
  TableProperties,
} from "lucide-react";
import type { ApiTradeTrail as Trail, ApiTrailPoint as Point } from "@pgc-ai/api-contract";
import { ApiError, request } from "@/lib/httpClient";
import { useAuthStore } from "@/stores/useTerminalStore";
import { planTiming } from "./growthProfile";
import type { Fill, Journal } from "./journal";
import { planTime } from "./planModel";
import css from "./CycleTimeline.module.css";

const icons = {
  fill: ReceiptText,
  inventory: TableProperties,
  review: NotebookPen,
  plan: ListChecks,
  thesis: BookOpenText,
  check: ScanEye,
  report: ScrollText,
  alert: Bell,
  feedback: CheckCheck,
  news: Sparkle,
};

function local(stamp: string) {
  const at = Date.parse(stamp);
  return Number.isFinite(at) ? new Date(at + 8 * 3600_000).toISOString().slice(0, 19) : "";
}

function PlanStamp({ fill }: { fill: Fill }) {
  const snap = fill.plan_snapshot;
  if (!snap) return <p className="text-ink2">{fill.plan ? "缺少原计划快照" : "未关联计划"}</p>;
  const status = planTiming(fill);
  const label =
    status === "prior"
      ? "事前计划"
      : status === "same"
        ? "时间相近，先后待核"
        : status === "later"
          ? "成交后保存"
          : "原计划时间待核";
  return (
    <p>
      <span className={status === "prior" ? "text-optic" : "text-gold"}>{label}</span>
      {snap.book && <span className="font-mono-num"> · 第 {snap.book.revision} 版</span>}
      {"　"}
      {snap.goal || snap.source}
    </p>
  );
}

function PointRow({ point: p, fill, review }: { point: Point; fill?: Fill; review: (id: number) => void }) {
  const Icon = icons[p.kind];
  const stamp = local(p.at);
  const entered = p.entered_at && local(p.entered_at);
  const recordedLater = entered && entered > stamp && entered.slice(0, 16) !== stamp.slice(0, 16);
  const job =
    p.job_id &&
    p.revision &&
    new URLSearchParams({ mode: "study", job: p.job_id, version: String(p.revision) });
  const isFill = p.kind === "fill";
  return (
    <li className={css.row} data-linked={!!p.linked}>
      <time className="font-mono-num text-ink2" dateTime={p.at}>
        {stamp.slice(11, fill?.at.length === 16 ? 16 : 19)}
      </time>
      <span className={css.mark}>
        <Icon size={14} aria-hidden />
      </span>
      <div className="min-w-0 space-y-1">
        <div className="flex flex-wrap items-baseline gap-x-2">
          <b className="font-semibold">{p.label}</b>
          {p.revision && <span className="font-mono-num text-ink2">第 {p.revision} 版</span>}
          {!p.linked && <span className={css.tag}>同期背景</span>}
          {p.kind === "plan" && p.linked && <span className="text-optic">记账关联</span>}
          {p.kind === "news" && <span className="text-ink2">首次收录</span>}
          {isFill && fill && (
            <>
              <b className="font-mono-num">{p.summary}</b>
              <button type="button" className={css.link} onClick={() => review(fill.seq)}>
                逐笔复盘
              </button>
            </>
          )}
          {job && (
            <Link className={css.link} href={"/agent?" + job}>
              查看原报告
              <ArrowUpRight size={13} />
            </Link>
          )}
          {p.url && (
            <a className={css.link} target="_blank" rel="noopener noreferrer" href={p.url}>
              查看原文
              <ArrowUpRight size={13} />
            </a>
          )}
        </div>
        {!isFill && <p>{p.summary}</p>}
        {recordedLater && (
          <p className="text-gold">
            补记于 <time className="font-mono-num">{planTime(p.entered_at!)}</time>
          </p>
        )}
        {isFill && fill && <PlanStamp fill={fill} />}
        {p.details?.map((line, i) => (
          <p key={i} className="text-ink2">
            {line}
          </p>
        ))}
        {p.observed_at && (
          <p className="text-ink2">
            {p.kind === "news" ? "发布于" : "对应提醒"}{" "}
            <time className="font-mono-num">{planTime(p.observed_at)}</time>
            {p.snooze_until && (
              <>
                　暂缓至 <time className="font-mono-num">{planTime(p.snooze_until)}</time>
              </>
            )}
          </p>
        )}
      </div>
    </li>
  );
}

type Props = { rows: Fill[]; journal: Journal; review: (seq: number) => void };
const pageSize = 40;
function Timeline({ rows, journal, review }: Props) {
  const token = useAuthStore((s) => s.accessToken);
  const user = useAuthStore((s) => s.authUser?.user_id);
  const [onlyLinked, setOnlyLinked] = useState(false);
  const [limit, setLimit] = useState(pageSize);
  const first = rows[0];
  const { revision, account } = journal;
  const book = first.book_id ?? journal.book_id ?? "main";
  const query = useQuery({
    queryKey: ["trade-trail", user, account, book, revision, first.seq],
    enabled: !!user && !!token,
    retry: false,
    gcTime: 0,
    refetchOnWindowFocus: false,
    queryFn: ({ signal }) => {
      const params = new URLSearchParams({ account, book_id: book, revision: String(revision) });
      return request<Trail>("/user/trades/" + first.seq + "/trail?" + params, { token, signal });
    },
  });
  if (query.isPending)
    return (
      <p className="py-3 text-ink2" role="status">
        正在核对本轮记录…
      </p>
    );
  const stale = query.error instanceof ApiError && [404, 409].includes(query.error.status);
  if (stale) return <p className="py-3 text-gold">账本已变化，请刷新后重新查看。</p>;
  if (query.isError)
    return (
      <button className="desk-button" onClick={() => void query.refetch()}>
        读取未完成，重试
      </button>
    );
  const { items, opened_at, closed_at } = query.data;
  const shown = onlyLinked ? items.filter((i) => i.linked) : items;
  const fills = new Map(rows.map((f) => [f.seq, f]));
  const groups = new Map<string, Point[]>();
  for (const p of shown.slice(0, limit)) {
    const phase =
      Date.parse(p.at) < Date.parse(opened_at)
        ? "开仓前"
        : closed_at && Date.parse(p.at) > Date.parse(closed_at)
          ? "平仓后"
          : "持仓期间";
    const id = local(p.at).slice(0, 10) + " · " + phase;
    if (!groups.has(id)) groups.set(id, []);
    groups.get(id)!.push(p);
  }

  return (
    <section className={css.timeline} aria-label="本轮时间线" data-no-study>
      <div className={css.tools}>
        <p>
          {account === "actual"
            ? "按北京时间排列。同期背景仅作对照，不能据此推断成交原因。"
            : "模拟记录仅对照已关联计划和同期公开消息。"}
        </p>
        {items.some((i) => !i.linked) && (
          <label>
            <input
              type="checkbox"
              checked={onlyLinked}
              onChange={(e) => {
                setOnlyLinked(e.target.checked);
                setLimit(pageSize);
              }}
            />
            只看直接关联
          </label>
        )}
      </div>
      {Array.from(groups, ([day, points]) => (
        <div key={day}>
          <h3 className={css.date}>
            <span className="font-mono-num">{day.slice(0, 10)}</span>
            {day.slice(10)}
          </h3>
          <ol>
            {points.map((p) => (
              <PointRow key={p.id} point={p} fill={p.fill ? fills.get(p.fill) : undefined} review={review} />
            ))}
          </ol>
        </div>
      ))}
      {shown.length > limit && (
        <button className="desk-button" onClick={() => setLimit((prev) => prev + pageSize)}>
          继续查看 · 还剩 {shown.length - limit} 条
        </button>
      )}
    </section>
  );
}

export function CycleView({ children, ...props }: Props & { children: ReactNode }) {
  const [timeline, setTimeline] = useState(false);
  const { rows, journal } = props;
  return (
    <>
      <div className={css.switcher}>
        <div role="group" aria-label="查看交易档案">
          <button type="button" aria-pressed={!timeline} onClick={() => setTimeline(false)}>
            成交明细
          </button>
          <button type="button" aria-pressed={timeline} onClick={() => setTimeline(true)}>
            本轮时间线
          </button>
        </div>
        {journal.account === "actual" && (
          <Link className={css.link} href={"/research?symbol=" + rows[0].symbol + "&decisions=1"}>
            决策记录
            <ArrowUpRight size={14} />
          </Link>
        )}
      </div>
      {timeline ? <Timeline {...props} /> : children}
    </>
  );
}
