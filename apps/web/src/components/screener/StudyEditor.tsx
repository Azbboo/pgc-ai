"use client";

import { composing } from "@/lib/composition";
import { Plus, Redo2, Sparkles, Undo2, X } from "lucide-react";
import { useRef } from "react";
import { applyStudy } from "./studyCommand";
import {
  describe,
  horizons,
  studyHorizon,
  metrics,
  operators,
  type Block,
  type Clause,
  type Field,
  type Op,
  type Study,
} from "./studyModel";
import css from "./Study.module.css";

const phrases = ["涨幅大于3%，成交额大于10亿", "站上五日线且量比大于1.5", "涨幅在-2%到1%之间且成交额大于5亿"];
const titles = Object.entries(metrics).map(([key, [title]]) => (
  <option key={key} value={key}>
    {title}
  </option>
));
const number = (n: number) => (Number.isFinite(n) ? n : "");
const fresh = (): Clause => ({ field: "volume_ratio", op: "gte", value: 1.5 });

type EditorProps = {
  spec: Study;
  days: string[];
  draft: string | null;
  setDraft: (next: string | null) => void;
  update: (spec: Study) => void;
  warn: (text: string) => void;
  busy: boolean;
  undo?: () => void;
  redo?: () => void;
};

export function StudyEditor({ spec, days, draft, setDraft, update, warn, busy, undo, redo }: EditorProps) {
  const input = useRef<HTMLTextAreaElement>(null);
  const change = (groups: Block[]) => update({ ...spec, groups });
  const updateGroup = (idx: number, clauses: Clause[]) => {
    change(spec.groups.flatMap((g, i) => (i !== idx ? [g] : clauses.length ? [{ clauses }] : [])));
  };
  const patch = (idx: number, clause: number, next: Partial<Clause>) => {
    updateGroup(
      idx,
      spec.groups[idx].clauses.map((item, index) => (index === clause ? { ...item, ...next } : item))
    );
  };
  const parse = (text: string) => {
    try {
      update(applyStudy(text, spec, days));
      setDraft(null);
    } catch (error) {
      warn(error instanceof Error ? error.message : "请检查选股条件。");
    }
  };
  const dateOptions = days.map((day) => (
    <option key={day} value={day}>
      {day}
    </option>
  ));
  return (
    <div className="space-y-4">
      <fieldset disabled={busy} className="min-w-0 space-y-2">
        <div className="flex flex-wrap items-center gap-1">
          <label htmlFor="lab-query" className="mr-auto font-semibold text-ink1">
            用一句话选股
          </label>
          <button
            className="desk-button disabled:opacity-40"
            aria-label="撤销上次修改"
            title="撤销上次修改"
            disabled={!undo || draft !== null}
            onClick={undo}
          >
            <Undo2 size={15} />
          </button>
          <button
            className="desk-button disabled:opacity-40"
            aria-label="重做"
            title="重做"
            disabled={!redo || draft !== null}
            onClick={redo}
          >
            <Redo2 size={15} />
          </button>
        </div>
        <div className="rounded-[var(--desk-round)] bg-subtle p-2.5 focus-within:ring-1 focus-within:ring-optic">
          <textarea
            ref={input}
            id="lab-query"
            rows={2}
            maxLength={360}
            value={draft ?? describe(spec.groups)}
            placeholder="再加量比大于1.5，或输入一组新条件"
            onChange={(e) => {
              setDraft(e.target.value);
              warn("");
            }}
            onKeyDown={(e) => {
              if (!composing(e.nativeEvent) && e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                parse(e.currentTarget.value);
              }
            }}
            className="w-full resize-none bg-transparent px-1 text-[13px] leading-6 text-ink1 outline-none"
          />
          <div className="flex items-center justify-between gap-2">
            {draft === null ? (
              <button
                className="desk-button text-optic"
                onClick={() => {
                  setDraft("");
                  warn("");
                  input.current?.focus();
                }}
              >
                <Plus size={14} />
                继续修改
              </button>
            ) : (
              <button
                className="desk-button"
                onClick={() => {
                  setDraft(null);
                  warn("");
                }}
              >
                撤回文字修改
              </button>
            )}
            <button className="desk-button bg-optic/15" onClick={() => parse(draft ?? describe(spec.groups))}>
              <Sparkles className="text-optic" size={14} />
              生成条件
            </button>
          </div>
        </div>
        {draft !== null ? (
          <p className="text-[11px] leading-5 text-ink2">
            用「再加量比大于1」「把成交额改成20亿」「去掉涨幅」修改已有条件，多个分组请注明第几组。直接输入新条件会替换原组合。
          </p>
        ) : (
          <div className="flex flex-wrap gap-2 text-[11px]">
            {phrases.map((phrase, index) => (
              <button
                key={phrase}
                className="rounded-full bg-subtle px-2.5 py-1.5 hover:text-optic"
                title={phrase}
                onClick={() => parse(phrase)}
              >
                {["量价同看", "均线上方", "温和回调"][index]}
              </button>
            ))}
          </div>
        )}
      </fieldset>
      <fieldset disabled={busy || draft !== null} className="min-w-0 space-y-3 disabled:opacity-60">
        {spec.groups.map((group, i) => (
          <div key={i} className="space-y-1.5">
            <div className="flex items-center justify-between">
              <span className="font-medium text-ink1">
                {i > 0 && <b className="mr-2 text-gold">或</b>}第 {i + 1} 组 · 同时满足
              </span>
              <button
                className="desk-button"
                disabled={group.clauses.length >= 8}
                onClick={() => updateGroup(i, [...group.clauses, fresh()])}
              >
                <Plus size={13} />
                条件
              </button>
            </div>
            {group.clauses.map((c, j) => {
              const id = "第" + (i + 1) + "组第" + (j + 1) + "项";
              return (
                <div className={css.row} key={j}>
                  <select
                    aria-label={id + "字段"}
                    value={c.field}
                    onChange={(e) => patch(i, j, { field: e.target.value as Field })}
                  >
                    {titles}
                  </select>
                  <select
                    aria-label={id + "比较"}
                    value={c.op}
                    onChange={(e) => patch(i, j, { op: e.target.value as Op })}
                  >
                    {Object.entries(operators).map(([key, value]) => (
                      <option value={key} key={key}>
                        {value}
                      </option>
                    ))}
                  </select>
                  <label className={css.number}>
                    <input
                      type="number"
                      inputMode="decimal"
                      step="any"
                      aria-label={id + "数值"}
                      value={number(c.value)}
                      onChange={(e) => patch(i, j, { value: e.target.valueAsNumber })}
                    />
                    <span>{metrics[c.field][1]}</span>
                  </label>
                  <button
                    className="desk-button hover:text-statusDanger"
                    aria-label={"移除" + id}
                    disabled={group.clauses.length === 1 && spec.groups.length === 1}
                    onClick={() =>
                      updateGroup(
                        i,
                        group.clauses.filter((_, index) => index !== j)
                      )
                    }
                  >
                    <X size={14} />
                  </button>
                </div>
              );
            })}
          </div>
        ))}
        <button
          className="desk-button bg-optic/10"
          disabled={spec.groups.length >= 4}
          onClick={() => change([...spec.groups, { clauses: [fresh()] }])}
        >
          <Plus size={14} />
          另一组可选条件
        </button>
        <div className={css.params}>
          <label>
            起始交易日
            <select
              value={spec.start}
              className="font-mono-num tabular-nums"
              onChange={(e) => update({ ...spec, start: e.target.value })}
            >
              {dateOptions}
            </select>
          </label>
          <label>
            截止交易日
            <select
              value={spec.end}
              className="font-mono-num tabular-nums"
              onChange={(e) => update({ ...spec, end: e.target.value })}
            >
              {dateOptions}
            </select>
          </label>
          <label>
            每日排序
            <select value={spec.rank} onChange={(e) => update({ ...spec, rank: e.target.value as Field })}>
              {titles}
            </select>
          </label>
          <label>
            排序方式
            <select
              value={spec.descending ? "desc" : "asc"}
              onChange={(e) => update({ ...spec, descending: e.target.value === "desc" })}
            >
              <option value="desc">从高到低</option>
              <option value="asc">从低到高</option>
            </select>
          </label>
          <label>
            每天取前几只
            <input
              type="number"
              min={1}
              max={20}
              step={1}
              value={number(spec.daily_limit)}
              onChange={(e) => update({ ...spec, daily_limit: e.target.valueAsNumber })}
            />
          </label>
          <label>
            观察周期
            <select
              value={spec.horizon}
              onChange={(e) => update({ ...spec, horizon: studyHorizon(Number(e.target.value)) })}
            >
              {horizons.map((d) => (
                <option value={d} key={d}>
                  {d} 个交易日
                </option>
              ))}
            </select>
          </label>
          <label>
            双边总成本（基点）
            <input
              type="number"
              min={0}
              max={200}
              value={number(spec.cost_bps)}
              onChange={(e) => update({ ...spec, cost_bps: e.target.valueAsNumber })}
            />
          </label>
          <div className="self-end pb-1.5 text-[11px] leading-5 text-ink2">
            含手续费与滑点
            <br />1 个基点等于 0.01%
          </div>
        </div>
      </fieldset>
      <details className="text-[11px] leading-5">
        <summary className="cursor-pointer text-ink1">可用字段和计算口径</summary>
        <p className="mt-1">
          支持
          {Object.values(metrics)
            .map(([n]) => n)
            .join("、")}
          。金额请带上元、万元或亿元。区间包含上下限。
        </p>
        <p>
          可单独调整参数，如「最近10个交易日，按成交额降序，每天取3只，观察5日，总成本10个基点」。最近的天数从选定的截止日往前数。
        </p>
        <p>
          量比比较当日和此前 5
          个交易日的平均成交量。均线使用未复权收盘价。每日按有成交的股票筛选，涨跌逐日按当日参考昨收计算。缺失值不参与比较。
        </p>
      </details>
    </div>
  );
}
