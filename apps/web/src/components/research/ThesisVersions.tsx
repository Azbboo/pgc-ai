"use client";

import { useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { ArrowUpRight, GitCompareArrows, History, X } from "lucide-react";
import { useQuery, useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { publishMemberChange } from "@/hooks/useMemberChanges";
import { ApiError } from "@/lib/httpClient";
import {
  researchNotesApi as api,
  type ResearchEvent,
  type ResearchNote,
  type ResearchNoteDraft,
  type ThesisChange,
  type ThesisState,
  type ThesisVersion,
} from "@/lib/researchNotesApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { checkTime, periods } from "./notebookModel";
import css from "@/components/trade/TradeDesk.module.css";

export const labels: Record<ThesisState, string> = {
  new: "新发现",
  supported: "有证据支持",
  stronger: "持续强化",
  diverged: "出现分歧",
  weaker: "证据减弱",
  refuted: "已被证伪",
  unresolved: "暂时无法判断",
};
const fields = {
  title: "研究标题",
  thesis: "我的判断",
  evidence: "研究依据",
  opposing: "已知反证",
  counter: "失效条件",
  deadline: "复核日期",
};
const keys = Object.keys(fields) as (keyof typeof fields)[];
function fromNote(n: ResearchNote): ResearchNoteDraft {
  return {
    symbol: n.symbol,
    horizon: n.horizon ?? "general",
    title: n.title,
    thesis: n.thesis,
    counter: n.counter,
    evidence: n.evidence,
    deadline: n.deadline,
    opposing: n.opposing ?? "",
    references: n.references ?? [],
  };
}

export function EventSource({ item, onRemove }: { item: ResearchEvent; onRemove?: () => void }) {
  return (
    <div className="rounded-lg bg-subtle p-2 text-xs leading-5">
      <p className="flex flex-wrap items-center gap-x-2 text-ink2">
        {item.kind} · {item.source} <time className="font-mono-num">{checkTime(item.first_seen)}</time>
        {onRemove && (
          <button type="button" className="ml-auto text-optic" onClick={onRemove}>
            移除
          </button>
        )}
      </p>
      {item.url ? (
        <a className="break-words text-optic" href={item.url} target="_blank" rel="noreferrer">
          {item.title}
          <ArrowUpRight className="inline" size={12} />
        </a>
      ) : (
        <p className="break-words">{item.title}</p>
      )}
      {item.detail && <p className="whitespace-pre-wrap break-words text-ink2">{item.detail}</p>}
      {item.released_at && (
        <p className="text-ink2">
          公开于 <time className="font-mono-num">{checkTime(item.released_at)}</time>
        </p>
      )}
    </div>
  );
}

function Compare({
  old,
  next,
  mark,
  after,
}: {
  old: ResearchNoteDraft;
  next: ResearchNoteDraft;
  mark: ThesisState;
  after: ThesisState;
}) {
  return (
    <div className="space-y-2">
      <p>
        <span className="text-ink2">{labels[mark]}　→　</span>
        <b className="text-optic">{labels[after]}</b>
      </p>
      {keys.map((k) =>
        old[k] === next[k] ? null : (
          <section className="rounded-lg bg-app/70 p-3" key={k}>
            <b>{fields[k]}</b>
            <p className="mt-1 whitespace-pre-wrap break-words text-ink2">原　{old[k] || "未填"}</p>
            <p className="mt-1 whitespace-pre-wrap break-words">新　{next[k] || "清空"}</p>
          </section>
        )
      )}
    </div>
  );
}

function SourceChanges({ previous, current }: { previous: ResearchEvent[]; current: ResearchEvent[] }) {
  const before = new Set(previous.map((e) => e.id));
  const after = new Set(current.map((e) => e.id));
  const added = current.filter((e) => !before.has(e.id));
  const removed = previous.filter((e) => !after.has(e.id));
  const kept = current.filter((e) => before.has(e.id));
  return (
    <>
      {added.length > 0 && (
        <section className="space-y-1">
          <h4 className="font-medium text-optic">新增来源 · {added.length}</h4>
          {added.map((item) => (
            <EventSource key={item.id} item={item} />
          ))}
        </section>
      )}
      {removed.length > 0 && (
        <section className="space-y-1">
          <h4 className="font-medium text-gold">移除来源 · {removed.length}</h4>
          {removed.map((item) => (
            <EventSource key={item.id} item={item} />
          ))}
        </section>
      )}
      {kept.length > 0 && (
        <details className="space-y-1">
          <summary className="cursor-pointer text-ink2">沿用来源 · {kept.length}</summary>
          {kept.map((item) => (
            <EventSource key={item.id} item={item} />
          ))}
        </details>
      )}
    </>
  );
}

export function ThesisVersions({ note }: { note: ResearchNote }) {
  const [open, setOpen] = useState<ResearchNote | null>(null);
  const hidden = useTerminalStore((s) => s.hideResearch || s.hideSymbols || s.privacyMode);
  return (
    <Dialog.Root open={!!open && !hidden} onOpenChange={(v) => setOpen(v ? note : null)}>
      <Dialog.Trigger className="desk-button !text-optic">
        <History size={14} />
        修订与对照
      </Dialog.Trigger>
      {open && !hidden && <Versions note={open} close={() => setOpen(null)} />}
    </Dialog.Root>
  );
}

function MoreSources({ symbol, sources, add }: { symbol: string; sources: ResearchEvent[]; add: (e: ResearchEvent) => void }) {
  const [open, setOpen] = useState(false),
    [term, setTerm] = useState("");
  const owner = useAuthStore((s) => s.authUser?.user_id),
    token = useAuthStore((s) => s.accessToken);
  const since = new Date(Date.now() - 364 * 86400_000).toISOString().slice(0, 10);
  const events = useQuery({
    queryKey: ["research-events", owner, symbol, since, "now"],
    enabled: open && !!token,
    gcTime: 0,
    retry: false,
    queryFn: ({ signal }) => api.events(token, symbol, since, signal),
  });
  const list =
    events.data?.events.filter(
      (e) =>
        e.symbol === symbol &&
        !sources.some((r) => r.id === e.id) &&
        (e.title + " " + e.source + " " + e.kind).toLowerCase().includes(term.trim().toLowerCase())
    ) ?? [];
  return (
    <div className="grid gap-2">
      <button type="button" className="desk-button justify-self-start !text-optic" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? "收起检索" : "补充事件来源"} · {sources.length}/12
      </button>
      {open && (
        <>
          <label className={css.field}>
            近一年内的同股来源
            <input type="search" value={term} onChange={(e) => setTerm(e.target.value)} placeholder="标题、类型或出处" />
          </label>
          <div className="grid max-h-56 gap-1 overflow-y-auto">
            {events.isPending ? (
              "正在核对…"
            ) : events.isError ? (
              <button type="button" className="desk-button" onClick={() => void events.refetch()}>
                暂不可用，重试
              </button>
            ) : !list.length ? (
              "未找到可补充的来源"
            ) : (
              list.map((e) => (
                <button
                  key={e.id}
                  type="button"
                  className="rounded-lg bg-subtle p-2 text-left disabled:opacity-50"
                  disabled={sources.length >= 12}
                  onClick={() => add(e)}
                >
                  <span className="font-mono-num text-ink2">
                    {checkTime(e.first_seen)}　{e.kind}
                  </span>
                  　{e.title}
                </button>
              ))
            )}
            {events.data?.truncated && <p>仅列出最近收录的 500 条。</p>}
          </div>
        </>
      )}
    </div>
  );
}

function Versions({ note, close }: { note: ResearchNote; close: () => void }) {
  const owner = useAuthStore((s) => s.authUser?.user_id),
    token = useAuthStore((s) => s.accessToken);
  const client = useQueryClient(),
    revision = note.revision ?? 1;
  const [compose, setCompose] = useState<ThesisChange>({ draft: fromNote(note), state: note.state ?? "new", reason: "", revision });
  const [mode, setMode] = useState<"history" | "edit" | "preview">("history");
  const [selected, setSelected] = useState<ThesisVersion | null>(null);
  const [sources, setSources] = useState(note.sources ?? []);
  const query = useInfiniteQuery({
    enabled: !!token,
    queryKey: ["user", owner, "theses", note.id, revision],
    initialPageParam: undefined as number | undefined,
    gcTime: 0,
    queryFn: ({ signal, pageParam }) => api.versions(token!, note.id, signal, pageParam),
    getNextPageParam: (rows) => ((rows.at(-1)?.revision ?? 0) > 1 ? rows.at(-1)?.revision : undefined),
  });
  const records = query.data?.pages.flat() ?? [],
    first = records[0];
  const item = records.find((record) => record.revision === selected?.revision) ?? records[1] ?? first;
  const save = useMutation({
    mutationFn: () => api.update(token!, note.id, compose),
    onSuccess: (book) => {
      if (owner !== useAuthStore.getState().authUser?.user_id) return;
      client.setQueryData(["user", owner, "notebook"], book);
      void client.invalidateQueries({ queryKey: ["research-events", owner] });
      void client.invalidateQueries({ queryKey: ["user", owner, "tracking-updates"] });
      publishMemberChange(owner, "research");
      useTerminalStore.getState().pushToast({ tone: "success", title: "已保留原判断，新增第 " + (revision + 1) + " 版" });
      close();
    },
    onError: () => void client.invalidateQueries({ queryKey: ["user", owner, "notebook"] }),
  });
  const stale = (first && first.revision !== revision) || (save.error instanceof ApiError && save.error.status === 409);
  const draft = compose.draft;
  const patch = (values: Partial<ResearchNoteDraft>) => setCompose({ ...compose, draft: { ...draft, ...values } });
  const reuse = (entry: ThesisVersion) => {
    setCompose({
      draft: entry.draft,
      revision,
      state: entry.state,
      reason: "恢复第 " + entry.revision + " 版",
      from_revision: entry.revision,
    });
    setSources(entry.sources);
    setMode("edit");
  };
  return (
    <Dialog.Portal>
      <Dialog.Overlay className="fixed inset-0 z-[120] bg-black/50" />
      <Dialog.Content
        className="pgc-pop-in fixed left-1/2 top-1/2 z-[121] flex max-h-[94dvh] w-[min(680px,96vw)] -translate-x-1/2 -translate-y-1/2 flex-col rounded-2xl bg-panel text-xs leading-5 text-ink1 shadow-2xl"
        onInteractOutside={(e) => {
          if (mode !== "history" || save.isPending) e.preventDefault();
        }}
        onEscapeKeyDown={(e) => {
          if (save.isPending) e.preventDefault();
        }}
      >
        <header className="flex items-center gap-3 p-4">
          <div className="min-w-0 flex-1">
            <Dialog.Title className="truncate text-base font-semibold">{note.title}</Dialog.Title>
            <Dialog.Description className="mt-1 text-ink2">
              {periods[note.horizon ?? "general"]}　<span className="font-mono-num">{note.symbol.split(".")[0]}</span>　当前第{" "}
              {revision} 版 · 仅本人可见
            </Dialog.Description>
          </div>
          <Dialog.Close className="desk-button" disabled={save.isPending} aria-label="关闭对照">
            <X size={16} />
          </Dialog.Close>
        </header>
        {stale && (
          <p role="alert" className="px-4 pb-2 text-gold">
            版本或来源已更新，请保留修改文字，重新打开核对。
          </p>
        )}
        {mode === "history" ? (
          <>
            <div className="min-h-0 space-y-3 overflow-y-auto px-4 pb-2">
              {query.isLoading && <p>正在核对档案…</p>}
              {query.isError && (
                <button className="desk-button" onClick={() => void query.refetch()}>
                  重读档案
                </button>
              )}
              {item && first && (
                <>
                  <div className="flex flex-wrap gap-1">
                    {records.map((v) => (
                      <button
                        key={v.revision}
                        className="desk-button"
                        aria-pressed={v.revision === item.revision}
                        onClick={() => setSelected(v)}
                      >
                        第 {v.revision} 版
                      </button>
                    ))}
                    {query.hasNextPage && (
                      <button className="desk-button" disabled={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
                        更早版本
                      </button>
                    )}
                  </div>
                  <div className="rounded-xl bg-subtle p-3">
                    <p className="mb-1 flex flex-wrap gap-x-3 text-ink2">
                      <b className="text-optic">{labels[item.state]}</b>第 {item.revision} 版{" "}
                      <time className="font-mono-num">{checkTime(item.recorded_at)}</time>
                    </p>
                    <p className="break-words">{item.reason}</p>
                    <details className="mt-2">
                      <summary className="cursor-pointer text-optic">查看这一版原文</summary>
                      {keys.map(
                        (k) =>
                          item.draft[k] && (
                            <p key={k} className="mt-2 whitespace-pre-wrap break-words">
                              <b className="text-ink2">{fields[k]}　</b>
                              {item.draft[k]}
                            </p>
                          )
                      )}
                      {item.sources.map((e) => (
                        <EventSource key={e.id} item={e} />
                      ))}
                    </details>
                  </div>
                  {item !== first && (
                    <>
                      <p className="flex items-center gap-2">
                        <GitCompareArrows size={14} />第 {item.revision} 版到当前版
                      </p>
                      <p className="break-words text-ink2">本次修订　{first.reason}</p>
                      <Compare old={item.draft} next={first.draft} mark={item.state} after={first.state} />
                      <SourceChanges previous={item.sources} current={first.sources} />
                    </>
                  )}
                </>
              )}
            </div>
            <div className="flex gap-2 p-4">
              {item && item !== first && (
                <button className="desk-button" disabled={!!stale} onClick={() => reuse(item)}>
                  恢复第 {item.revision} 版…
                </button>
              )}
              <button className={css.primary} disabled={!first || !!stale} onClick={() => setMode("edit")}>
                修订判断
              </button>
            </div>
          </>
        ) : mode === "edit" ? (
          <form
            className="min-h-0 overflow-y-auto px-4"
            onSubmit={(e) => {
              e.preventDefault();
              save.reset();
              setMode("preview");
            }}
          >
            <div className="grid gap-3 pb-4">
              <label className={css.field}>
                我的判断状态
                <select value={compose.state} onChange={(e) => setCompose({ ...compose, state: e.target.value as ThesisState })}>
                  {Object.entries(labels).map(([k, v]) => (
                    <option key={k} value={k}>
                      {v}
                    </option>
                  ))}
                </select>
              </label>
              <label className={css.field}>
                为什么修订
                <input
                  required
                  maxLength={500}
                  placeholder="哪条新证据改变了判断"
                  value={compose.reason}
                  onChange={(e) => setCompose({ ...compose, reason: e.target.value })}
                />
              </label>
              {keys.map((k) => (
                <label className={css.field} key={k}>
                  {fields[k]}
                  {k === "title" || k === "deadline" ? (
                    <input
                      type={k === "title" ? "text" : "date"}
                      value={draft[k] ?? ""}
                      required={k === "title"}
                      maxLength={80}
                      onChange={(e) => patch({ [k]: e.target.value || (k === "title" ? "" : null) })}
                    />
                  ) : (
                    <textarea
                      required={k === "thesis"}
                      rows={k === "thesis" ? 3 : 2}
                      maxLength={2000}
                      value={draft[k] ?? ""}
                      onChange={(e) => patch({ [k]: e.target.value })}
                    />
                  )}
                </label>
              ))}
              <MoreSources
                symbol={note.symbol}
                sources={sources}
                add={(e) => {
                  const next = [...sources, e];
                  setSources(next);
                  patch({ references: next.map((r) => r.id) });
                }}
              />
              {sources.map((item) => (
                <EventSource
                  key={item.id}
                  item={item}
                  onRemove={() => {
                    const next = sources.filter((s) => s.id !== item.id);
                    setSources(next);
                    patch({ references: next.map((s) => s.id) });
                  }}
                />
              ))}
              <div className="flex gap-2">
                <button className="desk-button" type="button" onClick={() => setMode("history")}>
                  返回对照
                </button>
                <button
                  className={css.primary}
                  disabled={!compose.reason.trim() || !draft.title.trim() || !draft.thesis.trim() || !!stale}
                >
                  核对变更
                </button>
              </div>
            </div>
          </form>
        ) : (
          <>
            <div className="min-h-0 space-y-3 overflow-y-auto px-4">
              <p className="break-words">修订原因　{compose.reason}</p>
              <Compare old={fromNote(note)} next={draft} mark={note.state ?? "new"} after={compose.state} />
              <SourceChanges previous={note.sources ?? []} current={sources} />
              <p className="rounded-lg bg-subtle p-3 text-ink2">原文和核验记录完整保留。既有交易预案和已分享的摘要保持原样。</p>
              {save.isError && !stale && (
                <p role="alert" className="text-gold">
                  未能保存，请检查内容后重试。
                </p>
              )}
            </div>
            <div className="flex gap-2 p-4">
              <button className="desk-button" disabled={save.isPending} onClick={() => setMode("edit")}>
                继续编辑
              </button>
              <button className={css.primary} disabled={!!stale || save.isPending} onClick={() => save.mutate()}>
                确认保存第 {revision + 1} 版
              </button>
            </div>
          </>
        )}
      </Dialog.Content>
    </Dialog.Portal>
  );
}
