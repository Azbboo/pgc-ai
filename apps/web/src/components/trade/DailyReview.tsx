"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { Check, ChevronLeft, ChevronRight, PenLine, Plus } from "lucide-react";
import { useAuthStore } from "@/stores/useAuthStore";
import { useSheetField } from "@/hooks/useSheetField";
import { DailyContext } from "./DailyContext";
import {
  dailyChanges,
  dailyEvent,
  dailyStats,
  diaryShift,
  isDiaryDay,
  newDraft,
  type DailyDraft,
} from "./dailyModel";
import { tradeTime, type Daily, type DailyRecord, type Journal, type Save } from "./journal";
import { TradeReplayLink } from "./TradeReplayLink";
import css from "./TradeDesk.module.css";
import ui from "./DailyReview.module.css";

type DailyProps = {
  journal: Journal;
  save: Save;
  pending: boolean;
  record: () => void;
  day: string;
  select: (day: string) => void;
};

export function DailyReview({ journal, save, pending, record, day, select }: DailyProps) {
  const today = tradeTime().slice(0, 10);
  const current = journal.daily?.[day];
  const { fills, postings, changes, stamp } = dailyStats(journal, day);
  const traded = Array.from(new Map(fills.map((f) => [f.symbol, f])).values());
  const days = Array.from(
    new Set([
      ...Object.keys(journal.daily ?? {}),
      ...journal.fills.map((f) => f.at.slice(0, 10)),
      ...(journal.adjustments?.map((p) => p.at.slice(0, 10)) ?? []),
    ])
  )
    .filter((d) => isDiaryDay(d, today) && d !== day)
    .sort()
    .reverse();
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const key = ["daily-draft", owner, journal.account, journal.book_id ?? "main", day].join("/");
  return (
    <section className={ui.panel} aria-label="三分钟复盘">
      <div className={ui.tools}>
        <div className={ui.date}>
          <button
            aria-label="前一天"
            disabled={pending || day <= "0001-01-02"}
            onClick={() => select(diaryShift(day, -1))}
          >
            <ChevronLeft size={15} />
          </button>
          <input
            type="date"
            aria-label="复盘日期"
            disabled={pending}
            min="0001-01-02"
            max={today}
            className="font-mono-num"
            value={day}
            onChange={(e) => {
              if (isDiaryDay(e.target.value, today)) select(e.target.value);
            }}
          />
          <button
            aria-label="后一天"
            disabled={pending || day >= today}
            onClick={() => select(diaryShift(day, 1))}
          >
            <ChevronRight size={15} />
          </button>
        </div>
        {day !== today && (
          <button className="desk-button !text-optic" disabled={pending} onClick={() => select(today)}>
            今天
          </button>
        )}
        {days.length > 0 && (
          <PrecisionSelect
            variant="compact"
            aria-label="跳到有记录的日期"
            disabled={pending}
            value=""
            size="md"
            onChange={(nextValue) => {
              if (nextValue) select(nextValue);
            }}
            options={[
              { value: "", label: "历史记录", disabled: true },
              ...days.map((d) => [d, d + (journal.daily[d] ? " · 已复盘" : "")] as const),
            ]}
          />
        )}
        <button className="desk-button ml-auto !text-optic" disabled={pending} onClick={record}>
          <Plus size={14} />
          补记成交
        </button>
      </div>
      <div className={ui.context}>
        <div className={ui.figures}>
          <strong>
            {fills.length ? (
              <>
                <b className="font-mono-num">{fills.length}</b> 笔成交
              </>
            ) : (
              "当日未记成交"
            )}
          </strong>
          {fills.length > 0 && (
            <>
              <span>
                关联计划 <b className="font-mono-num">{fills.filter((f) => f.plan).length}</b> 笔
              </span>
              <span>
                自评计划外{" "}
                <b className="font-mono-num">{fills.filter((f) => f.discipline === "unplanned").length}</b> 笔
              </span>
            </>
          )}
          {postings.length > 0 && (
            <span>
              账单核对 <b className="font-mono-num">{postings.length}</b> 笔
            </span>
          )}
        </div>
        {traded.length > 0 && (
          <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-ink2">
            回放成交日{" "}
            {traded.map((fill) => (
              <TradeReplayLink key={fill.symbol} fill={fill} showName />
            ))}
          </div>
        )}
        <DailyContext day={day} changes={changes} account={journal.account} />
      </div>
      <DailyForm
        key={key}
        scope={key}
        day={day}
        saved={current}
        save={save}
        activity={stamp}
        pending={pending}
      />
    </section>
  );
}

function ReadEntry({ entry }: { entry: Daily }) {
  return (
    <div className="space-y-1 break-words leading-5 text-ink2">
      <p className="text-ink1">
        {entry.complete ? "记录已核对" : "仍有待补记成交"} ·{" "}
        {entry.unplanned ? "有计划外决定" : "无计划外决定"}
      </p>
      {entry.reason && <p>计划外原因　{entry.reason}</p>}
      {entry.reflection && <p>当日心得　{entry.reflection}</p>}
      {entry.tomorrow && <p>明日关注　{entry.tomorrow}</p>}
    </div>
  );
}

function DailyForm({
  day,
  saved,
  save,
  pending,
  scope,
  activity,
}: {
  day: string;
  saved?: DailyRecord;
  save: Save;
  pending: boolean;
  scope: string;
  activity: string;
}) {
  const [draft, write] = useSheetField<DailyDraft | null>(scope, null);
  const current = draft ?? newDraft(day, activity, saved);
  const set = (value: Partial<Daily>) => write({ ...current, ...value });
  const { server, book } = dailyChanges(current, activity, saved);
  const event = dailyEvent(current);
  const versions = saved?.versions ?? [];
  if (!draft && saved)
    return (
      <div className="space-y-3">
        <div className="flex items-start gap-2">
          <Check className="mt-0.5 shrink-0 text-optic" size={16} />
          <ReadEntry entry={saved} />
          <button
            className="desk-button ml-auto !text-optic"
            disabled={pending}
            onClick={() => write(current)}
          >
            <PenLine size={13} />
            修改复盘
          </button>
        </div>
        {versions.length > 0 && (
          <details className={ui.versions}>
            <summary>修改记录 · {versions.length} 版</summary>
            {versions
              .slice()
              .reverse()
              .map((r, i) => (
                <article key={r.review_seq}>
                  <p className="mb-1 text-optic">
                    第 {versions.length - i} 版 ·{" "}
                    <time dateTime={r.reviewed_at}>
                      {tradeTime(new Date(r.reviewed_at)).replace("T", " ")}
                    </time>
                  </p>
                  <ReadEntry entry={r} />
                </article>
              ))}
          </details>
        )}
      </div>
    );
  return (
    <form
      onSubmit={async (e) => {
        e.preventDefault();
        if (pending || !event || server || book) return;
        if (await save(event)) write(null);
      }}
    >
      <fieldset disabled={pending} className="min-w-0 space-y-3">
        {(server || book) && (
          <div role="alert" className="space-y-2 rounded-subtle bg-gold/10 p-3">
            <strong className="text-gold">
              {server ? "另一个窗口已更新当日复盘" : "当日记录有变化，请再核对"}
            </strong>
            {server && saved && <ReadEntry entry={saved} />}
            <div className="flex flex-wrap gap-2">
              {server && (
                <button type="button" className={css.secondary} onClick={() => write(null)}>
                  使用最新复盘
                </button>
              )}
              <button
                type="button"
                className={css.secondary}
                onClick={() =>
                  write({
                    ...current,
                    activity,
                    source: saved?.review_seq ?? 0,
                    ...(book ? { complete: undefined, unplanned: undefined } : {}),
                  })
                }
              >
                保留草稿，重新核对
              </button>
            </div>
          </div>
        )}
        <Decision
          question="成交都记全了吗？"
          labels={["已记全", "还有遗漏"]}
          value={current.complete}
          choose={(complete) => set({ complete })}
        />
        <Decision
          question="有计划外决定吗？"
          labels={["有", "没有"]}
          value={current.unplanned}
          choose={(unplanned) => set({ unplanned })}
        />
        {current.unplanned && (
          <label className={css.field}>
            当时有哪些变化？
            <input
              maxLength={500}
              placeholder="可选，补充计划外决定的依据"
              value={current.reason}
              onChange={(e) => set({ reason: e.target.value })}
            />
          </label>
        )}
        <div className={ui.notes}>
          <label className={css.field}>
            今天最值得记住的事
            <textarea
              rows={2}
              maxLength={1000}
              placeholder="可选，写一句心得"
              value={current.reflection}
              onChange={(e) => set({ reflection: e.target.value })}
            />
          </label>
          <label className={css.field}>
            明天要特别注意什么？
            <textarea
              rows={2}
              maxLength={500}
              placeholder="可选，保留在当日复盘"
              value={current.tomorrow}
              onChange={(e) => set({ tomorrow: e.target.value })}
            />
          </label>
        </div>
        <div className="flex flex-wrap items-center justify-end gap-2">
          {draft && (
            <button type="button" className="desk-button mr-auto" onClick={() => write(null)}>
              {saved ? "取消修改" : "清空草稿"}
            </button>
          )}
          {!event && <span className="text-ink2">请先选择前两项</span>}
          <button disabled={!event || server || book} type="submit" className={css.primary}>
            <Check size={15} />
            保存当日复盘
          </button>
        </div>
        {draft && <p className="text-[11px] text-ink2">草稿暂存于本工作标签，刷新或关闭后清除。</p>}
      </fieldset>
    </form>
  );
}

function Decision({
  question,
  labels,
  value,
  choose,
}: {
  question: string;
  labels: [string, string];
  value?: boolean;
  choose: (value: boolean) => void;
}) {
  return (
    <div role="group" aria-label={question} className={ui.decision}>
      <span>{question}</span>
      <div>
        {labels.map((label, i) => (
          <button
            key={label}
            type="button"
            aria-pressed={value === (i === 0)}
            onClick={() => choose(i === 0)}
          >
            {label}
          </button>
        ))}
      </div>
    </div>
  );
}
