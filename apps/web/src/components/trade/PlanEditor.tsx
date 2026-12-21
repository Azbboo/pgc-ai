"use client";

import { useState, useEffect } from "react";
import { useQuery } from "@tanstack/react-query";
import { Check, Plus, X } from "lucide-react";
import { api } from "@/lib/api";
import { fmtPrice } from "@/lib/formatters";
import {
  dropScenario,
  horizonLabel,
  levelLabel,
  levels,
  newScenario,
  type Scenario,
  type Terms,
} from "./planModel";
import css from "./TradeDesk.module.css";

type EditorProps = {
  terms: Terms;
  update: (next: Terms) => void;
  locked: boolean;
  focus?: number;
};

function StockChoice({ selected, choose }: { selected: string; choose: (code: string) => void }) {
  const [search, setSearch] = useState("");
  const [term, setTerm] = useState("");
  useEffect(() => {
    const id = window.setTimeout(() => setTerm(search.trim()), 190);
    return () => window.clearTimeout(id);
  }, [search]);
  const query = useQuery({
    queryKey: ["plan-symbol", term],
    enabled: !!term,
    queryFn: () => api.marketSearch(term, 6),
    staleTime: 30_000,
    retry: false,
  });
  if (selected)
    return (
      <button className="desk-button !text-optic" onClick={() => choose("")}>
        更换股票
      </button>
    );
  return (
    <div className="basis-full">
      <label className={css.field}>
        选择股票
        <input
          type="search"
          value={search}
          placeholder="输入股票代码、名称或拼音"
          onChange={(e) => setSearch(e.target.value)}
        />
      </label>
      {search.trim() && (
        <div className="mt-1 grid grid-cols-2 gap-1">
          {query.isPending || search.trim() !== term ? (
            <span>正在查找…</span>
          ) : query.isError ? (
            <button className="desk-button" onClick={() => void query.refetch()}>
              搜索失败，重试
            </button>
          ) : query.data?.length ? (
            query.data.map((x) => (
              <button
                className="desk-button justify-between"
                key={x.symbol}
                onClick={() => {
                  choose(x.symbol);
                  setSearch("");
                }}
              >
                {x.name} <span className="font-mono-num text-ink2">{x.code}</span>
              </button>
            ))
          ) : (
            <span>没有匹配的股票</span>
          )}
        </div>
      )}
    </div>
  );
}

export function PlanEditor({ terms, update, locked, focus }: EditorProps) {
  const [tab, setTab] = useState(focus ?? terms.primary);
  const sc = terms.scenarios[tab];
  const patch = (change: Partial<Scenario>) => {
    update({ ...terms, scenarios: terms.scenarios.map((s, i) => (i === tab ? { ...s, ...change } : s)) });
  };
  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center gap-2">
        {terms.symbol && <b className="font-mono-num text-[13px]">{terms.symbol}</b>}
        {!locked && <StockChoice selected={terms.symbol} choose={(symbol) => update({ ...terms, symbol })} />}
        <div className={css.segments + " ml-auto"}>
          {(["general", "short", "trend"] as const).map((k) => (
            <button
              key={k}
              aria-pressed={terms.horizon === k}
              onClick={() => update({ ...terms, horizon: k })}
            >
              {horizonLabel[k]}
            </button>
          ))}
        </div>
      </div>
      <label className={css.field}>
        计划依据
        <textarea
          value={terms.goal}
          maxLength={500}
          rows={2}
          placeholder="为什么关注这只股票？"
          onChange={(e) => update({ ...terms, goal: e.target.value })}
        />
      </label>
      <label className={css.field}>
        什么情况会推翻判断
        <textarea
          value={terms.invalidation}
          maxLength={400}
          rows={2}
          placeholder="写下可核实的反证或失效条件"
          onChange={(e) => update({ ...terms, invalidation: e.target.value })}
        />
      </label>
      <div className="flex flex-wrap items-center gap-1">
        {terms.scenarios.map((s, i) => (
          <button key={i} aria-pressed={i === tab} onClick={() => setTab(i)} className="desk-button min-w-0">
            {i === terms.primary && <Check size={13} />}
            <span className="max-w-32 truncate">{s.label || "未命名"}</span>
          </button>
        ))}
        {terms.scenarios.length < 4 && (
          <button
            className="desk-button !text-optic"
            onClick={() => {
              setTab(terms.scenarios.length);
              update({ ...terms, scenarios: [...terms.scenarios, newScenario(terms.scenarios.length)] });
            }}
          >
            <Plus size={14} />
            添加情景
          </button>
        )}
      </div>
      <div className="space-y-3 rounded-subtle bg-subtle p-3">
        <div className="flex flex-wrap items-end gap-2">
          <label className={css.field + " grow"}>
            情景名称
            <input maxLength={30} value={sc.label} onChange={(e) => patch({ label: e.target.value })} />
          </label>
          <button
            className="desk-button"
            aria-pressed={terms.primary === tab}
            onClick={() => update({ ...terms, primary: tab })}
          >
            {terms.primary === tab ? "正在跟踪" : "设为跟踪情景"}
          </button>
          {terms.scenarios.length > 1 && (
            <button
              className="desk-button"
              onClick={() => {
                update(dropScenario(terms, tab));
                setTab(0);
              }}
            >
              移除此情景
            </button>
          )}
        </div>
        <p className="text-ink2">价位可留空。填写观察区间时，单个价位请将上下沿设为相同数值。</p>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4">
          {levels.map((k) => (
            <label key={k} className={css.field}>
              {levelLabel[k]}
              <input
                type="number"
                className="font-mono-num"
                inputMode="decimal"
                min="0.0001"
                max="999999"
                step="0.0001"
                placeholder="可选"
                value={sc[k] ?? ""}
                onChange={(e) => patch({ [k]: e.target.value ? Number(e.target.value) : null })}
              />
            </label>
          ))}
        </div>
        <fieldset className="space-y-1.5">
          <legend className="mb-1 text-ink2">逐项核验</legend>
          {sc.conditions.map((condition, i) => (
            <div className="flex items-center gap-1" key={i}>
              <label className={css.field + " grow"}>
                <input
                  value={condition}
                  aria-label={"核验条件 " + (i + 1)}
                  placeholder="到价后还需要确认什么？"
                  maxLength={120}
                  onChange={(e) =>
                    patch({ conditions: sc.conditions.map((c, j) => (i === j ? e.target.value : c)) })
                  }
                />
              </label>
              {sc.conditions.length > 1 && (
                <button
                  className="desk-button"
                  aria-label={"移除核验条件 " + (i + 1)}
                  onClick={() => patch({ conditions: sc.conditions.filter((_, j) => i !== j) })}
                >
                  <X size={14} />
                </button>
              )}
            </div>
          ))}
          {sc.conditions.length < 6 && (
            <button
              className="desk-button !text-optic"
              onClick={() => patch({ conditions: [...sc.conditions, ""] })}
            >
              <Plus size={13} />
              添加条件
            </button>
          )}
        </fieldset>
        <label className={css.field}>
          应对方式
          <textarea
            rows={2}
            maxLength={300}
            value={sc.response}
            placeholder="条件满足后如何处理？"
            onChange={(e) => patch({ response: e.target.value })}
          />
        </label>
      </div>
    </div>
  );
}

export function TermsView({ terms }: { terms: Terms }) {
  return (
    <div className="space-y-3 break-words leading-5">
      <p>
        <span className="font-mono-num mr-2 text-optic">{terms.symbol}</span>
        {horizonLabel[terms.horizon ?? "general"]}
      </p>
      <p>{terms.goal}</p>
      <p>
        <span className="mr-2 text-gold">失效条件</span>
        {terms.invalidation}
      </p>
      {terms.scenarios.map((s, i) => (
        <div className="space-y-2 rounded-subtle bg-subtle p-3" key={i}>
          <div className="flex items-center gap-3">
            <b>{s.label}</b>
            {terms.primary === i && <span className="text-optic">跟踪情景</span>}
          </div>
          <div className="flex flex-wrap gap-x-3 text-ink2">
            {levels.map(
              (k) =>
                s[k] != null && (
                  <span key={k}>
                    {levelLabel[k]} <b className="font-mono-num text-ink1">{fmtPrice(s[k], 4)}</b>
                  </span>
                )
            )}
          </div>
          <ol className="list-inside list-decimal text-ink2">
            {s.conditions.map((item, j) => (
              <li key={j}>{item}</li>
            ))}
          </ol>
          <p>应对　{s.response}</p>
        </div>
      ))}
    </div>
  );
}
