"use client";

import { useId, useState } from "react";
import { checkTime } from "../notebookModel";
import type { Report } from "./model";
import t from "./Tasks.module.css";

export type Sources = NonNullable<Report["model"]>["sources"];

export function referenceParts(text: string, sources: Sources) {
  const items = new Map(sources.map((s) => [s.index, s]));
  return text.split(/([\[【〔]\s*[0-9]+(?:\s*[,、，]\s*[0-9]+)*\s*[\]】〕])/).map((part, i) => {
    if (i % 2 === 0) return part;
    const numbers = [
      ...new Set(
        part
          .slice(1, -1)
          .split(/[,、，]/)
          .map(Number)
      ),
    ];
    // Keep unmatched legacy text intact. Only this version's original sources are linked.
    return numbers.every((n) => items.has(n)) ? numbers.map((n) => items.get(n)!) : part;
  });
}

export function Materials({ sources }: { sources: Sources }) {
  return (
    <ul>
      {sources.map((src) => (
        <li key={src.index}>
          <p className="text-xs text-ink2">
            <span className="font-mono-num">[{src.index}]</span> {src.source}　
            <span className="font-mono-num">
              {src.when?.length === 10 ? src.when : src.when ? checkTime(src.when) : "提问时提供"}
            </span>
          </p>
          <p className="whitespace-pre-wrap">{src.text}</p>
        </li>
      ))}
    </ul>
  );
}

export function CitedLine({ text, sources }: { text: string; sources: Sources }) {
  const [active, setActive] = useState(-1);
  const id = useId();
  const parts = referenceParts(text, sources);
  const chosen = parts[active];
  return (
    <>
      {parts.map((part, i) => {
        if (typeof part === "string") return part;
        const label = part.map((s) => s.index).join("、");
        return (
          <button
            key={i}
            className={t.reference + " font-mono-num"}
            aria-label={"查看材料 " + label}
            title={part.map((s) => s.source).join("、")}
            aria-expanded={active === i}
            aria-controls={active === i ? id : undefined}
            onClick={() => setActive(active === i ? -1 : i)}
          >
            {label}
          </button>
        );
      })}
      {Array.isArray(chosen) && (
        <div id={id} className={t.excerpt} aria-label="本句引用" role="region">
          <Materials sources={chosen} />
          <button className="desk-button mt-1 !text-optic" onClick={() => setActive(-1)}>
            收起引用
          </button>
        </div>
      )}
    </>
  );
}
