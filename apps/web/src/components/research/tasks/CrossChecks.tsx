"use client";

import { useState } from "react";
import { GitBranch, MoveRight } from "lucide-react";
import type { PairedObservation } from "./model";
import t from "./Tasks.module.css";

export function CrossChecks({ pairs, day }: { pairs: PairedObservation[]; day: string | null }) {
  const opposed = pairs.filter((p) => p.opposed);
  const aligned = pairs.filter((p) => !p.opposed);
  const [conflicts, setConflicts] = useState(!!opposed.length);
  const [expand, setExpand] = useState(false);
  const rows = conflicts ? opposed : aligned;
  return (
    <section className={t.cross}>
      <div role="group" aria-label="对照各项证据" className="flex flex-wrap gap-1.5">
        {([true, false] as const).map((flag) => {
          const count = flag ? opposed.length : aligned.length;
          if (!count) return null;
          const Icon = flag ? GitBranch : MoveRight;
          return (
            <button
              key={String(flag)}
              aria-pressed={conflicts === flag}
              onClick={() => {
                setConflicts(flag);
                setExpand(false);
              }}
            >
              <Icon size={14} />
              {flag ? "方向相反" : "方向一致"} <span className="font-mono-num">{count}</span>
            </button>
          );
        })}
      </div>
      <ul className="mt-2">
        {rows.slice(0, expand ? undefined : 3).map((row) => (
          <li
            key={row.symbol + row.topic}
            data-research-symbols={row.symbol}
            data-research-day={day ?? undefined}
          >
            <span>
              <b>{row.name}</b>　{row.topic}
            </span>
            <span className="font-mono-num">
              {row.first}　{row.second}
            </span>
          </li>
        ))}
      </ul>
      {rows.length > 3 && (
        <button className="desk-button mt-1 !text-optic" onClick={() => setExpand(!expand)}>
          {expand ? "收起" : "再看 " + (rows.length - 3) + " 项"}
        </button>
      )}
      <p className="mt-1.5 text-xs text-ink2">仅比较有明确方向的观测值。同向也可能是同步走弱。</p>
    </section>
  );
}
