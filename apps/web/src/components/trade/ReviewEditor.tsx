"use client";

import { useState } from "react";
import { Check } from "lucide-react";
import { useSheetField } from "@/hooks/useSheetField";
import { useAuthStore } from "@/stores/useAuthStore";
import {
  disciplineLabels,
  mistakeLabels,
  reviewed,
  thesisLabels,
  type Account,
  type Fill,
  type Save,
} from "./journal";
import { CasePicker } from "./CaseReference";
import { resolveCase } from "./caseSources";
import css from "./TradeDesk.module.css";

type Fields = Pick<Fill, "case_ref" | "discipline" | "thesis" | "success" | "mistake" | "lesson" | "note"> & {
  source: number;
};
type Props = {
  index: Map<number, Fill>;
  fill: Fill;
  save: Save;
  account: Account;
  revision: number;
  pending: boolean;
  close: () => void;
};

export function ReviewEditor({ index, fill, save, pending, close, account, revision }: Props) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const key = ["fill-review", owner, account, fill.book_id ?? "main", fill.seq].join("/");
  const [draft, write] = useSheetField<Fields | null>(key, null);
  const source = fill.review_seq ?? 0;
  const current = draft ?? {
    source,
    case_ref: fill.case_ref,
    note: fill.note,
    discipline: fill.discipline,
    mistake: fill.mistake || "",
    lesson: fill.lesson || "",
    success: fill.success ?? false,
    thesis: fill.thesis ?? "",
  };
  const { note, discipline, mistake, lesson, success, thesis } = current;
  const update = (change: Partial<Fields>) => write({ ...current, ...change });
  const [reversing, setReversing] = useState<number | null>(null);
  const stale = current.source !== source;
  const missing = !!current.case_ref && !resolveCase(index, fill, current.case_ref);
  const moved = reversing != null && reversing !== revision;
  function dismiss() {
    write(null);
    close();
  }
  return (
    <fieldset disabled={pending} className="min-w-0 space-y-3 p-4 pt-1">
      {stale && (
        <div role="alert" className="space-y-2 rounded-xl bg-gold/10 p-3">
          <p className="text-gold">另一窗口已更新这笔复盘。上方是最新记录，草稿仍保留在下方。</p>
          <div className="flex flex-wrap gap-2">
            <button
              className={css.secondary}
              onClick={() => {
                write(null);
                setReversing(null);
              }}
            >
              使用最新复盘
            </button>
            <button
              className={css.secondary}
              onClick={() => {
                update({ source });
                setReversing(null);
              }}
            >
              保留草稿，重新核对
            </button>
          </div>
        </div>
      )}
      {reversing != null ? (
        <>
          {moved && (
            <p role="alert" className="text-gold">
              账本已有更新，请取消后重新核对成交。
            </p>
          )}
          <p>
            撤销这笔{fill.side === "buy" ? "买入" : "卖出"}并重算本账户的数量和盈亏？已关联的研究计划保留。
          </p>
          <div className="flex gap-2">
            <button className={css.secondary} onClick={() => setReversing(null)}>
              取消
            </button>
            <button
              className={css.secondary}
              disabled={pending || moved || stale}
              onClick={async () => {
                if (!stale && !moved && (await save({ kind: "void", seq: fill.seq }))) dismiss();
              }}
            >
              确认撤销
            </button>
          </div>
        </>
      ) : (
        <>
          <div className="flex flex-wrap gap-1.5">
            {(Object.keys(disciplineLabels) as (keyof typeof disciplineLabels)[]).map((key) => (
              <button
                key={key}
                className={css.secondary}
                aria-pressed={discipline === key}
                onClick={() => update({ discipline: discipline === key ? "" : key })}
              >
                {disciplineLabels[key]}
              </button>
            ))}
          </div>
          <label className={css.field}>
            原判断是否成立
            <select value={thesis} onChange={(e) => update({ thesis: e.target.value as Fill["thesis"] })}>
              <option value="">暂不评价</option>
              {Object.entries(thesisLabels).map(([id, title]) => (
                <option key={id} value={id}>
                  {title}
                </option>
              ))}
            </select>
          </label>
          <label className={css.field}>
            个人复盘
            <textarea
              rows={3}
              maxLength={1000}
              value={note}
              onChange={(e) => update({ note: e.target.value })}
              placeholder="哪些判断得到验证？有什么值得再次检查？"
            />
          </label>
          <label className={css.field}>
            加入交易错题
            <select value={mistake} onChange={(e) => update({ mistake: e.target.value as Fill["mistake"] })}>
              <option value="">不标记</option>
              {Object.entries(mistakeLabels).map(([id, title]) => (
                <option key={id} value={id}>
                  {title}
                </option>
              ))}
            </select>
          </label>
          <label className="flex min-h-8 items-center gap-2 text-ink2">
            <input
              type="checkbox"
              checked={success}
              onChange={(e) => update({ success: e.target.checked })}
            />
            收入成功案例，保留可复用经验
          </label>
          <label className={css.field}>
            下次怎么做
            <input
              value={lesson}
              maxLength={500}
              onChange={(e) => update({ lesson: e.target.value })}
              placeholder="写下一条改进办法或可复用经验"
            />
          </label>
          <CasePicker
            fill={fill}
            index={index}
            chosen={current.case_ref}
            choose={(case_ref) => update({ case_ref })}
          />
          {missing && (
            <p role="alert" className="text-gold">
              原案例已有变化，请改选案例或移除引用。
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            <button className="mr-auto text-ink2 hover:text-gold" onClick={() => setReversing(revision)}>
              撤销成交
            </button>
            <button className={css.secondary} onClick={dismiss}>
              取消
            </button>
            <button
              className={css.secondary}
              disabled={
                pending ||
                stale ||
                missing ||
                (!current.case_ref &&
                  !reviewed(fill) &&
                  !discipline &&
                  !note.trim() &&
                  !mistake &&
                  !lesson.trim() &&
                  !thesis &&
                  !success)
              }
              onClick={async () => {
                if (
                  await save({
                    kind: "review",
                    case_ref: current.case_ref ?? null,
                    seq: fill.seq,
                    note: note.trim(),
                    discipline,
                    mistake,
                    thesis,
                    success,
                    lesson: lesson.trim(),
                  })
                )
                  dismiss();
              }}
            >
              <Check size={14} />
              保存复盘
            </button>
          </div>
        </>
      )}
    </fieldset>
  );
}
