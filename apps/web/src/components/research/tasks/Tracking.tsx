"use client";

import { useId, useState } from "react";
import { useInfiniteQuery, useMutation } from "@tanstack/react-query";
import { FileCheck2, History, ReceiptText, RefreshCw } from "lucide-react";
import { useAuthStore } from "@/stores/useTerminalStore";
import { checkTime } from "../notebookModel";
import { type Ref, exact } from "../library/client";
import { Reading } from "./Reading";
import { ScopeSummary, notice } from "./Review";
import {
  type Control,
  type Job,
  type Proposal,
  type Report,
  actions,
  engines,
  frequency,
  issues,
  jobs,
  status,
} from "./model";
import s from "../library/Library.module.css";
import t from "./Tasks.module.css";

const bills = {
  pending: "准备预留",
  held: "已预留",
  refund: "正在释放",
  released: "已释放",
  delivered: "已结算",
};
const choices: Record<Control, string> = {
  cancel: "停止未交付的核验，不再安排后续任务。保留既有报告与明细，释放本次预留。终止后可另建任务。",
  pause: "暂停未交付的核验并释放本次预留。已有报告保留，可以手动恢复。",
  retry: "按原范围、次数和费用上限再次执行。资料授权或价格变化后需先调整任务。",
  resume: "重新排队，继续按已确认的范围和费用上限执行，截止时间不变。",
};

export function tracking(job: Job) {
  return job.status === "running" || job.status === "queued";
}

export function Tracking({
  owner,
  jobId,
  version,
  edit,
  pick,
  follow,
  done,
}: {
  owner: string;
  jobId: string;
  version?: number;
  edit: (p: Proposal, job?: Job) => void;
  pick: (ref: Ref) => void;
  follow: (r: Report, frozen: boolean) => void;
  done: (j: Job) => void;
}) {
  const [action, setAction] = useState<{ ref: Ref; name: Control }>();
  const sectionId = useId();
  const [selected, setSelected] = useState<"scope" | "history" | "cost" | null>();
  const info = useInfiniteQuery({
    queryKey: ["user", owner, "jobs", "actions", jobId],
    initialPageParam: 0,
    queryFn: ({ signal, pageParam }) => jobs.detail(jobId, signal, pageParam),
    getNextPageParam: (page) => (page.actions.length === 60 ? page.actions.at(-1)!.revision : undefined),
    refetchInterval: (query) => {
      const current = query.state.data?.pages[0];
      return current && (tracking(current) || current.bills.some((b) => b.status === "refund"))
        ? 7000
        : false;
    },
    refetchOnWindowFocus: true,
    staleTime: 0,
    gcTime: 0,
    retry: 1,
  });
  const write = useMutation({
    gcTime: 0,
    retry: 0,
    mutationFn: ({ ref, name }: NonNullable<typeof action>) => jobs.control(ref, name),
    onSuccess: (r) => {
      if (useAuthStore.getState().authUser?.user_id === owner) {
        setAction(undefined);
        done(r);
      }
    },
    onError: () => void info.refetch(),
  });
  const job = info.data?.pages[0];
  if (!job)
    return info.isError ? (
      <button className="desk-button" onClick={() => void info.refetch()}>
        任务暂不可读，重试
      </button>
    ) : (
      <p>正在读取任务…</p>
    );
  const p = job.proposal;
  const live = tracking(job);
  const available: Control[] = live
    ? ["pause", "cancel"]
    : job.status === "paused"
      ? ["resume", "cancel"]
      : job.status === "failed" || job.status === "blocked"
        ? ["retry", "cancel"]
        : [];
  const choose = (v: number) => {
    if (section)
      document.getElementById(sectionId)?.previousElementSibling?.scrollIntoView({ block: "nearest" });
    setSelected(null);
    pick({ key: job.key, revision: v });
  };
  const current = version ?? job.finished;
  const missing = version !== undefined && (version <= 0 || version > job.finished);
  const section = selected === undefined ? (job.finished ? null : "scope") : selected;
  const controls = (name: "scope" | "history" | "cost") => ({
    "aria-expanded": section === name,
    "aria-controls": section === name ? sectionId : undefined,
    onClick: () => setSelected(section === name ? null : name),
  });
  return (
    <div className={t.sheet + " !max-w-none"} style={{ width: "100%" }}>
      <div className={s.head}>
        <strong className={live ? "text-optic" : ""}>
          {status[job.status]} · {frequency[p.frequency]} · 已交付 {job.finished}/{p.limit} 次
        </strong>
        {available.length > 0 ? (
          <button className="desk-button" disabled={write.isPending} onClick={() => edit(p, job)}>
            调整任务
          </button>
        ) : (
          <button className="desk-button" onClick={() => edit(p)}>
            以此另建
          </button>
        )}
        {available.map((name) => (
          <button
            className="desk-button"
            key={name}
            disabled={write.isPending}
            onClick={() => {
              write.reset();
              setAction({ ref: exact(job), name });
            }}
          >
            {actions[name]}
          </button>
        ))}
        <button
          className="desk-button"
          disabled={info.isFetching}
          title="刷新任务"
          aria-label="刷新任务"
          onClick={() => void info.refetch()}
        >
          <RefreshCw size={14} className={info.isFetching ? "animate-spin" : ""} />
        </button>
      </div>
      <div className="-mt-3 text-ink2">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <span>
            更新{" "}
            <time className="font-mono-num" dateTime={job.updated_at}>
              {checkTime(job.updated_at)}
            </time>
          </span>
          {job.status === "queued" && (
            <span>
              计划{" "}
              <time className="font-mono-num" dateTime={job.scheduled_at}>
                {checkTime(job.scheduled_at)}
              </time>{" "}
              起核查
            </span>
          )}
          <span>北京时间</span>
        </div>
        {job.issue && job.issue !== "limit" && (
          <p className="mt-1 text-ink1">{issues[job.issue] || "本轮已停止，请核对执行记录。"}</p>
        )}
        {job.status === "queued" && Date.parse(job.scheduled_at) + 180000 < Date.now() && (
          <p>已经超过计划时间，尚未收到执行回执。请稍后刷新或联系管理员核对服务。</p>
        )}
        {info.isError && <p>当前保留上次记录，请刷新核对最新进度。</p>}
      </div>
      {action && (
        <section className={t.prompt}>
          <b>确认{actions[action.name]}</b>
          <p>{choices[action.name]}</p>
          <p>
            {engines[p.scope.provider]} · 每次 {job.cost} 点，已使用 {job.spent}/{p.budget} 点，截止{" "}
            {checkTime(p.expires)}。
          </p>
          {write.isError && <p role="alert">{notice(write.error)}</p>}
          {action.ref.revision !== job.revision && <p>任务已更新，请重新选择操作。</p>}
          <div className={s.head}>
            <button className="desk-button" disabled={write.isPending} onClick={() => setAction(undefined)}>
              先保留
            </button>
            <button
              className={s.primary}
              disabled={action.ref.revision !== job.revision || write.isPending}
              onClick={() => write.mutate(action)}
            >
              确认{actions[action.name]}
            </button>
          </div>
        </section>
      )}
      <div>
        <div className={t.actions} role="group" aria-label="核对任务">
          <button {...controls("scope")}>
            <FileCheck2 size={14} />
            当前授权
          </button>
          <button {...controls("history")}>
            <History size={14} />
            执行记录 <span className="font-mono-num">{job.revision}</span>
          </button>
          <button {...controls("cost")}>
            <ReceiptText size={14} />
            费用明细{" "}
            <span className="font-mono-num">
              {p.budget > 0 ? job.spent + "/" + p.budget + " 点" : "不扣点"}
            </span>
          </button>
        </div>
        {section && (
          <section className={t.details + " mt-2"} id={sectionId}>
            {section === "scope" ? (
              <ScopeSummary p={p} />
            ) : section === "history" ? (
              <>
                <ol className={t.track}>
                  {info.data?.pages
                    .flatMap((g) => g.actions)
                    .map((a) => (
                      <li key={a.revision}>
                        <time className="font-mono-num text-ink2">{checkTime(a.at)}</time>
                        <b>
                          {actions[a.action]} · {status[a.status]}
                        </b>
                        <span>{a.issue && issues[a.issue]}</span>
                        {a.action === "deliver" && (
                          <button className="desk-button !text-optic" onClick={() => choose(a.finished)}>
                            查看第 {a.finished} 版
                          </button>
                        )}
                        {a.proposal && (
                          <details className="basis-full">
                            <summary className="text-optic">核对当时授权</summary>
                            <ScopeSummary p={a.proposal} />
                            <button
                              className="desk-button"
                              onClick={() => edit(a.proposal!, available.length ? job : undefined)}
                            >
                              {available.length ? "恢复为待确认草案" : "沿用当时范围另建"}
                            </button>
                          </details>
                        )}
                      </li>
                    ))}
                </ol>
                {info.hasNextPage && (
                  <button
                    className="desk-button"
                    disabled={info.isFetching}
                    onClick={() => void info.fetchNextPage()}
                  >
                    更早的记录
                  </button>
                )}
              </>
            ) : (
              <>
                <p>
                  已结算 {job.spent} 点 / 上限 {p.budget} 点
                </p>
                {!job.bills.length && <p>尚无预留记录。</p>}
                <ol className={t.track}>
                  {job.bills.map((b, i) => (
                    <li key={i}>
                      <time className="font-mono-num text-ink2">{checkTime(b.created_at)}</time>
                      <b>{engines[b.provider]}</b>
                      {bills[b.status]} · 预留 {b.reserved} 点 · 结算 {b.settled} 点
                      {b.provider === "personal" && " · 个人服务另计"}
                    </li>
                  ))}
                </ol>
              </>
            )}
          </section>
        )}
      </div>
      {missing ? (
        <div className={t.prompt} role="status">
          <p>
            未找到指定的报告版本。
            {job.finished ? "本任务已交付 " + job.finished + " 版。" : "本任务尚未交付报告。"}
          </p>
          {!!job.finished && (
            <button
              className="desk-button justify-self-start !text-optic"
              onClick={() => choose(job.finished)}
            >
              查看最新报告
            </button>
          )}
        </div>
      ) : (
        !!job.finished && (
          <Reading job={job} owner={owner} revision={current} switchTo={choose} follow={follow} />
        )
      )}
      {!job.finished && live && (
        <p className="text-ink2">
          可关页后回来查看，报告交付时{p.notify === "inbox" ? "会在消息中心提醒你。" : "可在这里查看。"}
        </p>
      )}
    </div>
  );
}
