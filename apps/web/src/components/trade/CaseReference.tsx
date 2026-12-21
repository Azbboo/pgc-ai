"use client";

import { useState } from "react";
import { BookMarked, ChevronDown } from "lucide-react";
import { eligibleCases, resolveCase, sameRef } from "./caseSources";
import { mistakeLabels, type CaseRef, type CaseSnapshot, type Fill } from "./journal";
import { planTime } from "./planModel";
import css from "./TradeDesk.module.css";

type Props = { fill: Fill; index: Map<number, Fill> };

function Describe({ record: r }: { record: CaseSnapshot }) {
  return (
    <>
      <span className="mr-2 font-medium">
        {r.name} · {r.side === "buy" ? "买入" : "卖出"}
      </span>
      <span className="font-mono-num text-ink2">{r.at.replace("T", " ")}</span>
      {r.mistake && <span className="ml-2 text-gold">{mistakeLabels[r.mistake]}</span>}
      {r.success && <span className="ml-2 text-optic">成功案例</span>}
    </>
  );
}

export function CitedCase({ fill, index, chosen = fill.case_ref }: { chosen?: CaseRef | null } & Props) {
  const cited = resolveCase(index, fill, chosen);
  if (!cited) return null;
  const { data: r, state } = cited;
  return (
    <div className="space-y-1 rounded-subtle bg-subtle p-3 leading-5 [overflow-wrap:anywhere]" data-no-study>
      <p className="flex flex-wrap items-center gap-x-1.5 text-ink2">
        <BookMarked size={14} />
        {state === "draft" ? "待引用" : "复盘时引用"}
        {r.reviewed_at && <span className="font-mono-num">· {planTime(r.reviewed_at)} 版</span>}
      </p>
      <p>
        <Describe record={r} />
      </p>
      {r.note && <p>{r.note}</p>}
      {r.lesson && <p>下次　{r.lesson}</p>}
      {state === "changed" && <p className="text-gold">原案例已修改，保留引用时的内容。</p>}
      {state === "void" && <p className="text-gold">原成交已撤销，仅保留引用时的内容。</p>}
    </div>
  );
}

type Picker = Props & { chosen?: CaseRef | null; choose: (v: CaseRef | null) => void };

export function CasePicker({ fill, index, chosen, choose }: Picker) {
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [limit, setLimit] = useState(6);
  const choices = eligibleCases(Array.from(index.values()), fill);
  if (!chosen && !choices.length) return null;
  const needle = text.toLowerCase().trim();
  const hits = choices.filter((c) =>
    [
      c.symbol,
      c.name,
      c.note,
      c.lesson,
      c.success ? "成功案例" : "",
      c.mistake ? "错题" + mistakeLabels[c.mistake] : "",
    ].some((v) => v?.toLowerCase().includes(needle))
  );
  return (
    <div className="space-y-2" data-no-study>
      {chosen && <CitedCase fill={fill} index={index} chosen={chosen} />}
      <div className="flex flex-wrap gap-2">
        {choices.length > 0 && (
          <button
            type="button"
            aria-expanded={open}
            className="flex min-h-9 items-center gap-1 text-optic max-sm:min-h-11"
            onClick={() => setOpen(!open)}
          >
            <BookMarked size={14} />
            {open ? "收起案例" : chosen ? "改选案例" : "引用旧案例"}
            <ChevronDown size={14} className={open ? "rotate-180" : ""} />
          </button>
        )}
        {chosen && (
          <button
            type="button"
            className="ml-auto min-h-9 text-ink2 max-sm:min-h-11"
            onClick={() => choose(null)}
          >
            移除引用
          </button>
        )}
      </div>
      {open && choices.length > 0 && (
        <div className="space-y-2 rounded-subtle bg-subtle p-3 leading-5">
          <p className="text-ink2">只列本组合更早的成交。保存时保留所选版本，仅作复盘对照。</p>
          <label className={css.field}>
            <span className="sr-only">查找旧案例</span>
            <input
              type="search"
              value={text}
              onChange={(e) => {
                setText(e.target.value);
                setLimit(6);
              }}
              placeholder="股票、偏差类型或经验关键词"
            />
          </label>
          {hits.slice(0, limit).map((f) => {
            const ref = { seq: f.seq, review_seq: f.review_seq! };
            return (
              <button
                type="button"
                key={f.seq}
                aria-pressed={sameRef(chosen, ref)}
                className="block w-full rounded-subtle bg-rail p-2.5 text-left hover:bg-optic/10 aria-pressed:bg-optic/15"
                onClick={() => {
                  choose(ref);
                  setOpen(false);
                }}
              >
                <Describe record={f} />
                <span className="mt-1 line-clamp-2 break-words text-ink2">{f.lesson || f.note}</span>
              </button>
            );
          })}
          {hits.length === 0 && <p role="status">没有匹配的错题或成功案例。</p>}
          {hits.length > limit && (
            <button type="button" className="min-h-9 text-optic" onClick={() => setLimit(limit + 12)}>
              查看更多案例
            </button>
          )}
        </div>
      )}
    </div>
  );
}
