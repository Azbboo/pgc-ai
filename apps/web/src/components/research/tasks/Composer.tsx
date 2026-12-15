"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { useRef, useState } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { ArrowLeft, ArrowRight, CalendarDays } from "lucide-react";
import { useResearchPreferences } from "@/hooks/useResearchPreferences";
import { useAuthStore } from "@/stores/useTerminalStore";
import { type Ref, uid } from "../library/client";
import { Subjects, Sources } from "./Sources";
import { notice, Review, verify } from "./Review";
import {
  asISO,
  depths,
  endings,
  engines,
  frequency,
  invalid,
  jobs,
  local,
  styles,
  type Job,
  type Proposal,
  type Scope,
} from "./model";
import t from "./Tasks.module.css";
import s from "../library/Library.module.css";

function Select<K extends string>({
  label,
  value,
  options,
  set,
  disabled,
}: {
  label: string;
  value: K;
  options: Record<K, string>;
  set: (v: K) => void;
  disabled?: boolean;
}) {
  return (
    <label className={s.field}>
      {label}
      <PrecisionSelect<K>
        variant="field"
        disabled={disabled}
        value={value}
        aria-label={label}
        onChange={set}
        options={(Object.keys(options) as K[]).map((k) => [k, options[k]] as const)}
      />
    </label>
  );
}

function Schedule({ p, patch }: { p: Proposal; patch: (next: Partial<Proposal>) => void }) {
  const fixed = !!p.scope.to_day || p.scope.basis === "frozen";
  return (
    <div className="grid gap-3">
      <div className={s.head}>
        <CalendarDays size={15} />
        <b>执行安排</b>
        <span className="ml-auto text-ink2">北京时间 · 最长一年</span>
      </div>
      <div className={t.options}>
        <Select
          label="检查频率"
          options={frequency}
          value={p.frequency}
          disabled={fixed}
          set={(value) => {
            const range = value === "weekly" ? 35 : value === "hourly" ? 1 : 10;
            if (value === "once") patch({ frequency: value, limit: 1, stop: "limit" });
            else
              patch({
                frequency: value,
                ...(p.frequency === "once"
                  ? {
                      limit: 5,
                      expires: new Date(
                        Math.max(Date.now(), p.starts ? Date.parse(p.starts) : 0) + range * 86400_000
                      ).toISOString(),
                    }
                  : {}),
              });
          }}
        />
        <label className={s.field}>
          开始时间 · 留空即排队
          <input
            type="datetime-local"
            value={local(p.starts)}
            onChange={(e) => patch({ starts: asISO(e.target.value) || null })}
          />
        </label>
        <label className={s.field}>
          截止时间
          <input
            type="datetime-local"
            value={local(p.expires)}
            onChange={(e) => patch({ expires: asISO(e.target.value) })}
          />
        </label>
      </div>
      {fixed && <p className="text-ink2">已固定历史资料，只能单次核验。切回最新资料后可持续跟踪。</p>}
      <div className={t.options}>
        {p.frequency !== "once" && (
          <>
            <label className={s.field}>
              累计次数上限
              <input
                type="number"
                min={1}
                max={365}
                value={p.limit || ""}
                onChange={(e) => patch({ limit: Number(e.target.value) })}
              />
            </label>
            <Select label="停止条件" options={endings} value={p.stop} set={(stop) => patch({ stop })} />
          </>
        )}
        <Select
          label="结果通知"
          value={p.notify}
          options={{ inbox: "站内提醒", silent: "静默留档" }}
          set={(notify) => patch({ notify })}
        />
        <label className={s.field}>
          累计费用上限（点）
          <input
            type="number"
            min={0}
            max={100000}
            value={p.budget}
            onChange={(e) => patch({ budget: Number(e.target.value) })}
          />
        </label>
      </div>
      {p.frequency === "close" && (
        <p className="text-ink2">收盘后核对当日可用行情。没有有效收盘时顺延，截止后停止。</p>
      )}
    </div>
  );
}

function Editor({
  owner,
  p,
  set,
  locked,
  unlock,
  clipped,
}: {
  owner: string;
  p: Proposal;
  set: (p: Proposal) => void;
  locked?: boolean;
  unlock: () => void;
  clipped?: boolean;
}) {
  const q = p.scope;
  const { prefs, change } = useResearchPreferences();
  const patch = (fields: Partial<Proposal>) => set({ ...p, ...fields });
  const update = (fields: Partial<Scope>) => {
    // An excerpt is tied to the original subjects. Dropping one also drops that evidence.
    const changed = fields.symbols && q.symbols.some((s) => !fields.symbols!.includes(s));
    const scope = {
      ...q,
      ...fields,
      ...(changed
        ? { excerpt: "", source: "", period: "", adjustment: "", materials: [], memories: [], method: null }
        : {}),
    };
    patch({
      scope,
      ...(scope.to_day || scope.basis === "frozen"
        ? { frequency: "once" as const, limit: 1, stop: "limit" as const }
        : {}),
    });
  };
  const frozen = q.basis === "frozen";
  return (
    <div className={t.sheet}>
      <Subjects q={q} set={update} locked={!!locked} unlock={unlock} />
      {!!q.excerpt && !locked && !q.follow && (
        <p className="text-ink2">移除股票会一并清除带入的原文与个人引用。</p>
      )}
      {clipped && (
        <p className="text-amber-500">带入的文字过长，已节选。问题和背景各限 2,000 字，请核对后再提交。</p>
      )}
      <div className={t.prompt}>
        <textarea
          aria-label="研究问题"
          rows={3}
          className={t.question}
          value={q.question}
          maxLength={2000}
          placeholder="你想核对什么？比如，最近的上涨有没有同业和资金支持？"
          onChange={(e) => update({ question: e.target.value })}
        />
        <div className={s.head}>
          <label className="flex cursor-pointer items-center gap-2">
            <input
              type="checkbox"
              checked={q.challenge}
              onChange={(e) => update({ challenge: e.target.checked })}
            />
            优先挑战我的判断
          </label>
          <span className="ml-auto text-ink2">{q.question.length} / 2,000</span>
        </div>
      </div>
      {!!(q.source || q.period || q.excerpt) && (
        <div className="grid gap-2">
          <div className={s.head}>
            <b>{q.source || "随附原文"}</b>{" "}
            <span className="text-ink2">
              {q.period} {q.adjustment}
            </span>
            <button
              className="desk-button ml-auto"
              onClick={() => update({ source: "", period: "", adjustment: "", excerpt: "" })}
            >
              移除背景
            </button>
          </div>
          {!!q.excerpt && (
            <label className={s.field}>
              引用片段 · 仅作提问背景
              <textarea
                rows={Math.min(6, 2 + Math.floor(q.excerpt.length / 50))}
                value={q.excerpt}
                maxLength={2000}
                onChange={(e) => update({ excerpt: e.target.value })}
              />
            </label>
          )}
        </div>
      )}
      {!frozen && (
        <>
          <details className={t.details} open={q.to_day ? true : undefined}>
            <summary>
              行情选区　{q.to_day ? [q.from_day, q.to_day].filter(Boolean).join(" 至 ") : "最近可用收盘"} ·
              未复权日线
            </summary>
            <div className={t.options}>
              <label className={s.field}>
                起点（可选）
                <input
                  type="date"
                  value={q.from_day ?? ""}
                  onChange={(e) => update({ from_day: e.target.value || null })}
                />
              </label>
              <label className={s.field}>
                截止日
                <input
                  type="date"
                  value={q.to_day ?? ""}
                  onChange={(e) => update({ to_day: e.target.value || null })}
                />
              </label>
              <button className="desk-button" onClick={() => update({ from_day: null, to_day: null })}>
                跟随最新资料
              </button>
            </div>
          </details>
          <Sources owner={owner} q={q} set={update} memory={!!prefs?.memory} />
        </>
      )}
      {q.follow && (
        <p className="text-ink2">
          {frozen ? "证据固定在原报告时点。" : "按原报告对象更新证据，个人资料需重新选择。"}
        </p>
      )}
      <div className="grid gap-3">
        <div className={t.options}>
          <Select
            label="研究方式"
            options={engines}
            value={q.provider}
            set={(provider) => update({ provider })}
          />
          <Select label="研究深度" options={depths} value={q.depth} set={(depth) => update({ depth })} />
          <Select label="研究风格" options={styles} value={q.style} set={(style) => update({ style })} />
          <Select
            label="报告形式"
            options={{ summary: "摘要优先", detailed: "逐项展开" }}
            value={q.output}
            set={(output) => update({ output })}
          />
        </div>
        {q.style === "custom" && (
          <label className={s.field}>
            我的研究框架
            <textarea
              value={q.framework}
              maxLength={600}
              onChange={(e) => update({ framework: e.target.value })}
            />
          </label>
        )}
        <div className={s.head}>
          <p className="text-ink2">
            {q.provider === "rules"
              ? "免费核对行情与披露，原文仅作留档。"
              : q.provider === "platform"
                ? "提交前按实际研究深度核对点数。"
                : "个人服务需已开通，费用另计。"}
          </p>
          {prefs &&
            (prefs.depth !== q.depth || prefs.style !== q.style || prefs.framework !== q.framework) && (
              <button
                className="desk-button ml-auto"
                disabled={change.isPending || (q.style === "custom" && !q.framework.trim())}
                onClick={() => change.mutate({ depth: q.depth, style: q.style, framework: q.framework })}
              >
                记住深度与风格
              </button>
            )}
        </div>
      </div>
      <Schedule p={p} patch={patch} />
    </div>
  );
}

export type Origin = { href: string; watch?: import("@/stores/studyViewport").StudyWatch };
export type Draft = {
  origin?: Origin;
  locked?: boolean;
  clipped?: boolean;
  p: Proposal;
  previous?: Job;
  id: string;
};
export const draft = (p: Proposal, previous?: Job): Draft => ({ p, previous, id: uid() });
export function Composer({
  owner,
  value,
  update,
  cancel,
  open,
  done,
}: {
  owner: string;
  value: Draft;
  update: (d: Draft) => void;
  cancel: () => void;
  open: (ref: Ref) => void;
  done: (r: Job) => void;
}) {
  const { p, previous, id } = value;
  const body = useRef<HTMLDivElement>(null);
  const [review, setReview] = useState<string>();
  function top() {
    body.current?.scrollTo(0, 0);
    if (window.innerWidth < 1024) body.current?.scrollIntoView({ block: "start" });
  }
  // A fresh authorization review is disposable. A library change from another window
  // invalidates the preview too, without putting the question or excerpts in cache keys.
  const personal = !!(p.scope.materials.length || p.scope.memories.length || p.scope.method);
  const estimate = useQuery({
    queryKey: ["user", owner, "library", "estimate", id, review],
    queryFn: () => jobs.estimate(p),
    enabled: !!review,
    gcTime: 0,
    retry: 0,
    refetchOnWindowFocus: personal,
    refetchOnReconnect: personal,
  });
  const checking = !!review && (estimate.isPending || estimate.isFetching);
  const quote = review && !checking && estimate.isSuccess ? estimate.data : undefined;
  const submit = useMutation({
    gcTime: 0,
    retry: 0,
    mutationFn: () => jobs.submit(previous ?? { key: id, revision: 0 }, p, quote!.ticket),
    onSuccess: (r) => {
      if (useAuthStore.getState().authUser?.user_id === owner) done(r);
    },
  });
  const busy = checking || submit.isPending;
  const set = (next: Proposal) => {
    if (review) {
      setReview(undefined);
      if (quote) top();
    }
    submit.reset();
    update({ ...value, p: next });
  };
  const issue = quote ? verify(p, quote, previous) : invalid(p);
  const error = notice(estimate.error || submit.error);
  return (
    <div className={t.column}>
      <div className={s.page} ref={body}>
        <fieldset className="min-w-0" disabled={busy}>
          {checking ? (
            <p className="p-4 text-sm text-ink2" role="status">
              正在重新核对范围、授权和费用…
            </p>
          ) : quote ? (
            <Review p={p} e={quote} previous={previous} reuse={open} change={set} busy={busy} />
          ) : (
            <Editor
              owner={owner}
              p={p}
              set={set}
              locked={value.locked}
              clipped={value.clipped}
              unlock={() => update({ ...value, locked: false })}
            />
          )}
        </fieldset>
      </div>
      <div className={t.rail} data-error={!!error}>
        <div className={t.footer + " !pt-0"}>
          <p className="text-ink2" aria-live="polite">
            {error ||
              issue ||
              (quote
                ? "确认后在后台执行，可离开页面。"
                : previous
                  ? "调整任务 · 原授权仍然有效"
                  : "草案 · 核对范围时不扣点")}
          </p>
          {quote ? (
            <button className="desk-button" disabled={busy} onClick={() => set(p)}>
              <ArrowLeft size={14} />
              调整范围
            </button>
          ) : (
            <button className="desk-button" disabled={busy} onClick={cancel}>
              放弃草案
            </button>
          )}
          <button
            className={s.primary}
            disabled={busy || !!issue}
            onClick={() => {
              if (quote) submit.mutate();
              else {
                setReview(uid());
                top();
              }
            }}
          >
            {busy ? "正在处理…" : quote ? (previous ? "确认调整并排队" : "确认并启动研究") : "核对范围与费用"}{" "}
            <ArrowRight size={14} />
          </button>
        </div>
      </div>
    </div>
  );
}
