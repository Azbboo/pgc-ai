import { CalendarClock, Bell, BellOff, Layers3, ShieldCheck } from "lucide-react";
import { ApiError } from "@/lib/httpClient";
import { checkTime } from "../notebookModel";
import type { Ref } from "../library/client";
import {
  depths,
  endings,
  engines,
  frequency,
  issues,
  roles,
  styles,
  type Estimate,
  type Job,
  type Proposal,
} from "./model";
import s from "../library/Library.module.css";
import t from "./Tasks.module.css";

export function notice(error: unknown) {
  if (!error) return null;
  if (
    error instanceof ApiError &&
    error.status < 500 &&
    /^[\u4e00-\u9fff]/.test(error.message) &&
    !/[a-z{}]/i.test(error.message)
  )
    return error.message;
  return "暂时未能完成，请检查范围和账户状态后重试。";
}

export function ScopeSummary({ p }: { p: Proposal }) {
  const q = p.scope;
  return (
    <div className="grid gap-2">
      <div className={s.head}>
        {q.symbols.map((x) => (
          <span key={x} className={t.chip + " font-mono-num"}>
            {x.slice(0, 6)}
          </span>
        ))}
        <span className="text-ink2">
          {q.source} {q.period} {q.adjustment}
        </span>
        {q.follow && (
          <span>
            追问第 {q.follow.revision} 版 · {q.basis === "frozen" ? "沿用当时证据" : "重新核验"}
          </span>
        )}
      </div>
      <p className="whitespace-pre-wrap text-sm">{q.question}</p>
      {q.excerpt && (
        <details className={t.details}>
          <summary>本人带入的原文 · 待核实</summary>
          <p className="whitespace-pre-wrap">{q.excerpt}</p>
        </details>
      )}
      <p>
        {styles[q.style]} · {depths[q.depth]} · {engines[q.provider]} ·{" "}
        {q.output === "summary" ? "摘要优先" : "逐项展开"}
        {q.challenge ? " · 挑战判断" : ""}
        {q.framework && q.style === "custom" ? " · " + q.framework : ""}
      </p>
      <p className="text-ink2">
        行情　
        {q.basis === "frozen"
          ? "原报告时点"
          : q.to_day
            ? [q.from_day, q.to_day].filter(Boolean).join(" 至 ")
            : "每次执行时取最近可用收盘"}
        <br />
        本人资料 {q.materials.length} 份 · 记忆 {q.memories.length} 条 ·{" "}
        {q.method ? "引用个人方法" : "无个人方法"}
      </p>
      <div>
        <b>
          {frequency[p.frequency]} · 最多 {p.limit} 次 · 累计上限 {p.budget} 点
        </b>
        <p className="text-ink2">
          {p.starts ? checkTime(p.starts) : "确认后"} 至 {checkTime(p.expires)}（北京时间）
        </p>
        <p className="text-ink2">
          停止条件　{endings[p.stop]}、到期或费用不足　{p.notify === "inbox" ? "站内提醒" : "静默留档"}
        </p>
      </div>
    </div>
  );
}

export function coverage(p: Proposal, e: Estimate, j?: Job) {
  const count = Math.max(0, p.limit - (j?.finished ?? 0));
  const spent = j?.spent ?? 0;
  const next = spent + e.cost;
  const needed = spent + count * e.cost;
  const remaining = e.cost ? Math.min(count, Math.max(0, Math.floor((p.budget - spent) / e.cost))) : count;
  return { spent, count, remaining, next, needed };
}

export function verify(p: Proposal, e: Estimate, j?: Job) {
  if (e.issue) return issues[e.issue] || "暂不可用，请重新选择研究方式。";
  if ((j?.finished ?? 0) >= p.limit) return "请增加总次数，覆盖已交付的报告和下一轮。";
  if ((j?.spent ?? 0) + e.cost > p.budget) return "费用上限需覆盖已结算金额和下一轮。";
  return "";
}
export function Review({
  p,
  e,
  previous,
  reuse,
  change,
  busy,
}: {
  p: Proposal;
  e: Estimate;
  previous?: Job;
  reuse: (ref: Ref) => void;
  change: (p: Proposal) => void;
  busy: boolean;
}) {
  const q = p.scope;
  const { count, spent: cost, remaining, next, needed } = coverage(p, e, previous);
  const issue = verify(p, e, previous);
  const Notification = p.notify === "inbox" ? Bell : BellOff;
  const frozen = q.basis === "frozen";
  return (
    <section className={t.sheet + " " + t.receipt} aria-label="确认研究范围与授权">
      <header className="grid gap-2">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-ink2">
          <span className="inline-flex items-center gap-1.5 text-optic">
            <Layers3 size={14} />
            {q.source || "自主研究"}
          </span>
          {q.period} {q.adjustment}
          {q.follow && (
            <span>
              追问第 {q.follow.revision} 版 · {frozen ? "沿用当时证据" : "重新核验"}
            </span>
          )}
          <span className="ml-auto flex items-center gap-1.5">
            <i className="size-1.5 rounded-full bg-gold" />
            待确认
          </span>
        </div>
        <h3 className="whitespace-pre-wrap text-[17px] font-semibold leading-relaxed">{q.question}</h3>
        <div className="flex flex-wrap gap-2">
          {e.symbols.map((r) => (
            <span key={r.symbol} className={t.chip}>
              <b>{r.name}</b> <span className="font-mono-num text-xs">{r.symbol.slice(0, 6)}</span>
              {!r.covered && <span className="text-gold">缺价</span>}
            </span>
          ))}
        </div>
        {q.excerpt && (
          <details className={t.details}>
            <summary>本人带入的原文 · 待核实</summary>
            <p className="whitespace-pre-wrap">{q.excerpt}</p>
          </details>
        )}
      </header>
      {previous && (
        <details className={t.details}>
          <summary>
            调整前 · 已交付 {previous.finished} 次，已结算 {cost} 点
          </summary>
          <ScopeSummary p={previous.proposal} />
          <p className="mt-2 text-ink2">
            确认后先停止未交付的本轮，再按新范围排队。历次授权和已交付报告保留。
          </p>
        </details>
      )}
      <div className={t.arrangement}>
        <div>
          <CalendarClock size={16} className="text-optic" />
          <div>
            <b>
              {frequency[p.frequency]}
              {p.frequency !== "once" && (
                <>
                  {" "}
                  · 累计最多 <span className="font-mono-num">{p.limit}</span> 次
                </>
              )}
            </b>
            <p className="text-ink2">
              {p.starts ? <time className="font-mono-num">{checkTime(p.starts)}</time> : "确认后排队"}
              　至 <time className="font-mono-num">{checkTime(p.expires)}</time>（北京时间）
            </p>
          </div>
        </div>
        <div>
          <Notification size={16} className="text-optic" />
          <div>
            <b>{p.notify === "inbox" ? "站内提醒" : "静默留档"}</b>
            <p className="text-ink2">
              {p.frequency === "once" ? "交付后结束" : endings[p.stop] + "、到期或费用不足时停止"}
            </p>
          </div>
        </div>
      </div>
      {p.frequency === "close" && e.first_at && e.issue !== "window" && (
        <p>
          首次可核验　
          <time dateTime={e.first_at} className="font-mono-num">
            {checkTime(e.first_at)}
          </time>
          （北京时间）
          <span className="block text-ink2">仅在开市日收盘后核对，没有有效行情时顺延，不消耗额度。</span>
        </p>
      )}
      <div className={t.prompt}>
        <div className="flex flex-wrap items-center gap-x-2">
          <b>
            {q.depth === "auto" ? "自动选择 · " : ""}
            {depths[e.depth]}研究
          </b>
          <span>
            {styles[q.style]} · {q.output === "summary" ? "摘要优先" : "逐项展开"}
            {q.challenge ? " · 优先挑战判断" : ""}
          </span>
          <span className="ml-auto text-xs text-ink2">{e.roles.map((r) => roles[r]).join("　")}</span>
        </div>
        {q.style === "custom" && <p className="whitespace-pre-wrap">{q.framework}</p>}
        <p>
          {frozen ? "沿用日线" : "当前可查日线"}　
          <time className="font-mono-num">
            {e.day ? [e.from_day, e.day].filter(Boolean).join(" 至 ") : "无有效收盘"}
          </time>{" "}
          · 覆盖{" "}
          <span className="font-mono-num">
            {e.covered}/{q.symbols.length}
          </span>{" "}
          只
        </p>
        <p className="text-ink2">
          截至 <time className="font-mono-num">{checkTime(e.cutoff)}</time>，匹配{" "}
          <span className="font-mono-num">{e.events}</span>{" "}
          条公开资料。按未复权日线核验，盘中细节和其他周期只作提问背景。
          {q.basis === "current" && !q.to_day ? "执行时会更新证据，实际以每份报告的截止时间为准。" : ""}
        </p>
        {!!e.issues.length && <p>部分资料未能读取，结果将标出缺项。</p>}
      </div>
      {(!!e.materials.length || !!e.memories.length || e.method) && (
        <div className="grid gap-2">
          {e.materials.map((d, i) => (
            <details key={i} className={t.details}>
              <summary>
                {d.title} · 第 {d.revision} 版{d.truncated ? " · 节选" : ""}
              </summary>
              <p className="whitespace-pre-wrap">{d.excerpt}</p>
            </details>
          ))}
          {e.memories.map((m, i) => (
            <p key={i}>记忆　{m}</p>
          ))}
          {e.method && (
            <p>
              个人方法　{e.method} · 第 {q.method?.revision} 版
            </p>
          )}
        </div>
      )}
      {e.reuse && (
        <div className={s.head + " rounded-xl bg-subtle p-3"}>
          <span>{checkTime(e.reuse.at)} 有同一范围与资料的报告</span>
          <button className="desk-button !text-optic" disabled={busy} onClick={() => reuse(e.reuse!)}>
            直接查看，不启动任务
          </button>
        </div>
      )}
      <div className="grid gap-2">
        <div className={t.allowance}>
          <div>
            <b>{engines[q.provider]}</b>
            <p className="text-ink2">
              {e.cost > 0 && (
                <>
                  每次 <span className="font-mono-num">{e.cost}</span> 点 ·{" "}
                </>
              )}
              最多再执行 <span className="font-mono-num">{remaining}</span> 次
            </p>
          </div>
          <div>
            {e.cost > 0 ? (
              <span>
                后续最多 <b className="font-mono-num text-lg text-optic">{remaining * e.cost}</b> 点
              </span>
            ) : (
              <b className="text-base text-optic">{q.provider === "personal" ? "个人服务另计" : "不扣点"}</b>
            )}
            {(cost > 0 || p.budget > 0 || e.cost > 0) && (
              <p className="text-ink2">
                已用 <span className="font-mono-num">{cost}</span> 点 · 累计上限{" "}
                <span className="font-mono-num">{p.budget}</span> 点
              </p>
            )}
          </div>
        </div>
        {e.remaining != null && (
          <p>
            当前可用 {e.remaining} 点{e.hour_reset && "　小时额度更新 " + checkTime(e.hour_reset)}
            {e.day_reset && "　日额度更新 " + checkTime(e.day_reset)}
          </p>
        )}
        <p>
          {q.provider === "rules"
            ? "只核对行情、披露和方法命中情况。问题与原文作为研究背景，规则不会解释原文或代为判断。"
            : "每轮将问题、研究框架、核验结果及所选原文发送给" +
              engines[q.provider] +
              "。仅提交有权使用的资料。" +
              (q.provider === "personal"
                ? "个人服务费用按你的协议另计，点数上限不含这部分费用。"
                : "先预留点数，报告交付后结算，取消或失败释放预留。")}
        </p>
        {remaining < count && (
          <div className="space-y-1">
            <p className="text-gold">
              覆盖后续 {count} 次需要累计上限 {needed} 点。
              {remaining > 0 ? "达到上限时会提前停止。" : "当前上限不足以执行下一轮。"}
            </p>
            {(!e.issue || e.issue === "budget") && (
              <div className="flex flex-wrap items-center gap-2">
                {next > p.budget && needed > next && next <= 100000 && (
                  <button
                    className="desk-button !text-optic"
                    disabled={busy}
                    onClick={() => change({ ...p, budget: next })}
                  >
                    填入下一轮所需上限 {next} 点
                  </button>
                )}
                {needed <= 100000 && (
                  <button
                    className="desk-button !text-optic"
                    disabled={busy}
                    onClick={() => change({ ...p, budget: needed })}
                  >
                    将草案上限填为 {needed} 点
                  </button>
                )}
              </div>
            )}
          </div>
        )}
        {issue && (
          <div role="alert" className="space-y-2">
            <p className="text-amber-500">{issue}</p>
            <div className={s.head}>
              {q.provider !== "rules" && (
                <button
                  className="desk-button"
                  onClick={() => change({ ...p, scope: { ...q, provider: "rules" } })}
                >
                  改用规则核验
                </button>
              )}
              {e.depth !== "quick" && (
                <button
                  className="desk-button"
                  onClick={() => change({ ...p, scope: { ...q, depth: "quick" } })}
                >
                  缩小到快速研究
                </button>
              )}
            </div>
          </div>
        )}
        <p className="flex items-start gap-2 text-xs leading-5 text-ink2">
          <ShieldCheck className="mt-0.5 shrink-0" size={15} />
          保留版本与执行记录。不会改动计划、提交委托或对外分享。
        </p>
      </div>
    </section>
  );
}
