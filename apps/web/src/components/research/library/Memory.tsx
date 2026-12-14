"use client";

import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Edit3, Trash2 } from "lucide-react";
import { useResearchPreferences } from "@/hooks/useResearchPreferences";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { fail } from "@/components/screener/studyModel";
import { checkTime } from "../notebookModel";
import { library, basis, layers, exact, uid, useWrite, type Layer, type Memory } from "./client";
import s from "./Library.module.css";

const keyFor = (owner: string) => ["user", owner, "library", "memory"];
export function useMemories(owner: string, enabled = true) {
  return useQuery({
    queryKey: keyFor(owner),
    enabled: !!owner && enabled,
    gcTime: 0,
    retry: 1,
    staleTime: 0,
    queryFn: ({ signal }) => library.memory(signal),
  });
}
const blank = {
  category: "preference" as Layer,
  content: "",
  evidence_kind: "member" as keyof typeof basis,
  symbol: "",
};
type Edit = typeof blank & { key?: string; revision?: number };
type Action = "confirm" | "delete" | "disable";

export function MemoryDesk({ owner }: { owner: string }) {
  const { prefs, change, retry } = useResearchPreferences();
  const active = useTerminalStore((state) => state.activeSymbol);
  const client = useQueryClient();
  const memory = useMemories(owner);
  const [draft, setDraft] = useState<Edit>(blank);
  const [category, setCategory] = useState<Layer>();
  const [check, setCheck] = useState<{ row: Memory; action: Action }>();
  const actions = useRef<HTMLDivElement>(null);
  const form = useRef<HTMLFormElement>(null);
  useEffect(() => {
    if (check) actions.current?.scrollIntoView({ block: "nearest" });
  }, [check]);
  const save = useWrite(library.updateMemory, (rows) => {
    client.setQueryData(keyFor(owner), rows);
    if (!check) {
      setCategory(draft.category);
      setDraft(blank);
    }
    if (check?.row.key === draft.key && check?.action === "delete") setDraft(blank);
    setCheck(undefined);
  });
  const rows = memory.data?.filter((m) => !category || m.category === category) ?? [];
  const scoped = draft.category === "stock";
  return (
    <div className={s.space}>
      <aside className={s.index}>
        {prefs ? (
          <fieldset className="space-y-2 rounded-xl bg-subtle p-3" disabled={change.isPending}>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={change.isPending ? (change.variables.memory ?? prefs.memory) : prefs.memory}
                onChange={(e) => change.mutate({ memory: e.target.checked })}
              />
              允许任务选用已确认记忆
            </label>
            <label className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={
                  change.isPending ? (change.variables.discipline ?? prefs.discipline) : prefs.discipline
                }
                onChange={(e) => change.mutate({ discipline: e.target.checked })}
              />
              核对计划时提醒已确认纪律
            </label>
          </fieldset>
        ) : (
          <button className="desk-button" onClick={() => void retry()}>
            读取记忆偏好
          </button>
        )}
        <form
          ref={form}
          className="space-y-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (!draft.content.trim() || save.isPending) return;
            save.mutate({
              ...draft,
              key: draft.key ?? uid(),
              revision: draft.revision ?? 0,
              symbol: draft.symbol || null,
            });
          }}
        >
          <strong>{draft.key ? "更正记录" : "记一条"}</strong>
          <label className={s.field}>
            类别
            <select
              value={draft.category}
              onChange={(e) => {
                const next = e.target.value as Layer;
                setDraft({
                  ...draft,
                  category: next,
                  evidence_kind: next === "principle" ? "member" : draft.evidence_kind,
                  symbol: next === "stock" && !draft.symbol ? active : draft.symbol,
                });
              }}
            >
              {Object.entries(layers).map(([key, label]) => (
                <option value={key} key={key}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label className={s.field}>
            依据
            <select
              value={draft.evidence_kind}
              disabled={draft.category === "principle"}
              onChange={(e) => setDraft({ ...draft, evidence_kind: e.target.value as Edit["evidence_kind"] })}
            >
              {Object.entries(basis).map(([key, label]) => (
                <option value={key} key={key}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label className={s.field}>
            适用范围
            <select value={draft.symbol} onChange={(e) => setDraft({ ...draft, symbol: e.target.value })}>
              {!scoped && <option value="">所有股票</option>}
              {[...new Set([active, draft.symbol])].filter(Boolean).map((x) => (
                <option key={x} value={x}>
                  仅 {x.slice(0, 6)}
                </option>
              ))}
            </select>
          </label>
          <label className={s.field}>
            原文
            <textarea
              value={draft.content}
              rows={5}
              required
              maxLength={1200}
              onChange={(e) => setDraft({ ...draft, content: e.target.value })}
              placeholder="写清当时的前提、事实和判断"
            />
          </label>
          <p className="text-ink2">保存后先待确认。更正已启用的内容会立即停用原文。待核实推测只供回看。</p>
          <div className={s.head}>
            <button
              className={s.primary}
              disabled={!draft.content.trim() || save.isPending || !!check || (scoped && !draft.symbol)}
            >
              {draft.key ? "保存更正" : "保存待确认"}
            </button>
            {draft.key && (
              <button className="desk-button" type="button" onClick={() => setDraft(blank)}>
                取消更正
              </button>
            )}
          </div>
        </form>
      </aside>
      <div className={s.page}>
        <div className={s.measure + " space-y-3"}>
          <div className={s.head}>
            <button className="desk-button" aria-pressed={!category} onClick={() => setCategory(undefined)}>
              全部
            </button>
            {Object.entries(layers).map(([k, label]) => (
              <button
                className="desk-button"
                key={k}
                aria-pressed={category === k}
                onClick={() => setCategory(k as Layer)}
              >
                {label}
              </button>
            ))}
          </div>
          {save.isError && (
            <p className="text-gold" role="alert">
              {fail(save.error)}
            </p>
          )}
          {check && (
            <div ref={actions} className="space-y-3 rounded-xl bg-subtle p-4">
              <p className="font-semibold">
                {check.action === "confirm"
                  ? "核对这条原文及适用范围"
                  : check.action === "delete"
                    ? "永久删除这条记录"
                    : "停止后续引用"}
              </p>
              <p className="whitespace-pre-wrap">
                {check.row.symbol?.slice(0, 6) ?? "所有股票"} · {check.row.content}
              </p>
              <p className="text-ink2">
                {check.action === "confirm"
                  ? "只在对应开关开启时生效。研究任务需另行勾选记忆。"
                  : "后续研究将停止选用，已交付的报告和本人另存的副本保留。"}
                {check.action === "delete" && "删除后无法撤销。"}
              </p>
              <div className={s.head}>
                <button
                  className={s.primary}
                  disabled={save.isPending}
                  onClick={() => save.mutate({ ...exact(check.row), action: check.action, confirmed: true })}
                >
                  {check.action === "confirm"
                    ? "确认启用"
                    : check.action === "delete"
                      ? "确认删除"
                      : "确认停用"}
                </button>
                <button disabled={save.isPending} className="desk-button" onClick={() => setCheck(undefined)}>
                  取消
                </button>
              </div>
            </div>
          )}
          {memory.isError ? (
            <button className="desk-button" onClick={() => void memory.refetch()}>
              重读记忆
            </button>
          ) : (
            !rows.length && (
              <p className="py-12 text-center text-ink2">
                {memory.isLoading ? "正在读取…" : "暂无这类记录。浏览和搜索不会自动写入记忆。"}
              </p>
            )
          )}
          {rows.map((m) => (
            <article key={m.key} className="space-y-2 rounded-2xl bg-subtle p-4">
              <div className="flex flex-wrap items-center gap-2 text-ink2">
                <b className="text-ink1">{layers[m.category]}</b>
                {basis[m.evidence_kind]} · {m.symbol?.slice(0, 6) ?? "所有股票"}
                <span className="ml-auto text-optic">
                  {m.enabled
                    ? (m.category === "principle" ? prefs?.discipline : prefs?.memory)
                      ? "已启用"
                      : "已确认 · 总开关关闭"
                    : m.confirmed_at
                      ? "已停用"
                      : "待确认"}
                </span>
              </div>
              <p className="whitespace-pre-wrap text-sm leading-7">{m.content}</p>
              <div className={s.head}>
                <span className="mr-auto text-ink2">
                  {m.confirmed_at ? "确认于" : "记录于"}{" "}
                  <time className="font-mono-num">{checkTime(m.confirmed_at || m.recorded_at)}</time>
                </span>
                {m.evidence_kind !== "hypothesis" && (
                  <button
                    className="desk-button"
                    onClick={() => {
                      setCheck({ row: m, action: m.enabled ? "disable" : "confirm" });
                    }}
                  >
                    {m.enabled ? "停用" : "核对原文"}
                  </button>
                )}
                <button
                  className="desk-button"
                  onClick={() => {
                    setDraft({
                      ...exact(m),
                      category: m.category,
                      content: m.content,
                      evidence_kind: m.evidence_kind,
                      symbol: m.symbol ?? "",
                    });
                    setCheck(undefined);
                    form.current?.scrollIntoView({ block: "nearest" });
                  }}
                >
                  <Edit3 size={13} />
                  更正
                </button>
                <button
                  className="desk-button"
                  aria-label="删除记录"
                  onClick={() => setCheck({ row: m, action: "delete" })}
                >
                  <Trash2 size={14} />
                </button>
              </div>
            </article>
          ))}
        </div>
      </div>
    </div>
  );
}

export function Principles({ symbol }: { symbol: string }) {
  const owner = useAuthStore((s) => s.authUser?.user_id) ?? "";
  const { prefs } = useResearchPreferences();
  const [hidden, setHidden] = useState<string[]>([]);
  const memory = useMemories(owner, !!prefs?.discipline);
  const reminders = memory.data?.filter(
    (m) =>
      m.enabled &&
      m.confirmed_at &&
      m.category === "principle" &&
      m.evidence_kind === "member" &&
      (!m.symbol || m.symbol === symbol) &&
      !hidden.includes(m.key + "-" + m.revision)
  );
  if (!prefs?.discipline || !reminders?.length || memory.isError || memory.isFetching) return null;
  return (
    <div className="my-3 space-y-2">
      {reminders.map((m) => (
        <p key={m.key} className="rounded-lg bg-gold/10 p-3 text-gold">
          已确认纪律 · <time className="font-mono-num">{checkTime(m.confirmed_at)}</time>
          <button className="ml-2 text-ink2" onClick={() => setHidden([...hidden, m.key + "-" + m.revision])}>
            本次忽略
          </button>
          <span className="mt-1 block whitespace-pre-wrap break-words text-ink1">{m.content}</span>
        </p>
      ))}
    </div>
  );
}
