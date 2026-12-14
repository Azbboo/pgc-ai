"use client";

import { useEffect, useState } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Check, Plus, X } from "lucide-react";
import { api } from "@/lib/api";
import { useResearchBridge } from "@/stores/researchBridge";
import { library, kinds, layers, exact, type Ref } from "../library/client";
import type { Scope } from "./model";
import s from "../library/Library.module.css";
import t from "./Tasks.module.css";

type Patch = (changes: Partial<Scope>) => void;

function useSearch() {
  const [term, setTerm] = useState("");
  const [search, setSearch] = useState("");
  useEffect(() => {
    const id = setTimeout(() => setSearch(term.trim()), 155);
    return () => clearTimeout(id);
  }, [term]);
  return { term, type: setTerm, search };
}

export function Subjects({
  q,
  set,
  locked,
  unlock,
}: {
  q: Scope;
  set: Patch;
  locked: boolean;
  unlock: () => void;
}) {
  const { term, type, search } = useSearch();
  const [open, setOpen] = useState(!q.symbols.length);
  const hits = useQuery({
    queryKey: ["market", "stock-search", search.toLowerCase()],
    enabled: !!search && open,
    queryFn: () => api.marketSearch(search, 10),
    staleTime: 60_000,
    retry: false,
  });
  const [names, setNames] = useState<Record<string, string>>({});
  const remove = (symbol: string) => set({ symbols: q.symbols.filter((code) => code !== symbol) });
  if (q.follow)
    return (
      <div className={s.head}>
        <b>沿用原报告对象</b>
        <span className="font-mono-num">{q.symbols.map((c) => c.slice(0, 6)).join("、")}</span>
        <button className="desk-button" onClick={() => set({ follow: null, basis: "current" })}>
          取消关联，另选对象
        </button>
      </div>
    );
  return (
    <div className="grid gap-2">
      <div className={s.head}>
        <b>沪深京</b>
        {q.symbols.map((code) =>
          locked ? (
            <span key={code} className={t.chip + " font-mono-num"}>
              {code.slice(0, 6)}
            </span>
          ) : (
            <button
              key={code}
              className={t.chip}
              aria-label={"移除 " + code.slice(0, 6)}
              onClick={() => remove(code)}
            >
              {names[code]} <span className="font-mono-num">{code.slice(0, 6)}</span>
              {!locked && <X size={12} />}
            </button>
          )
        )}
        {locked ? (
          <button className="desk-button" onClick={unlock}>
            解锁并调整对象
          </button>
        ) : (
          <>
            {q.symbols.length < 12 && (
              <button className="desk-button !text-optic" onClick={() => setOpen(!open)}>
                <Plus size={14} />
                {open ? "收起搜索" : "添加股票"}
              </button>
            )}
            {!!q.symbols.length && (
              <button
                className="desk-button ml-auto"
                onClick={() => {
                  set({ symbols: [] });
                  setOpen(true);
                }}
              >
                清空对象
              </button>
            )}
          </>
        )}
      </div>
      {!locked && open && q.symbols.length < 12 && (
        <div>
          <input
            type="search"
            value={term}
            placeholder="名称、代码或拼音，最多 12 只"
            aria-label="添加研究股票"
            onChange={(e) => type(e.target.value)}
          />
          {!!term.trim() && (
            <div className={s.head + " mt-2"}>
              {search !== term.trim() || hits.isPending ? (
                "正在查找…"
              ) : hits.isError ? (
                <button className="desk-button" onClick={() => void hits.refetch()}>
                  查找失败，重试
                </button>
              ) : hits.data.length ? (
                hits.data.map((h) => (
                  <button
                    className="desk-button"
                    key={h.symbol}
                    disabled={q.symbols.includes(h.symbol)}
                    onClick={() => {
                      setNames({ ...names, [h.symbol]: h.name });
                      set({ symbols: [...q.symbols, h.symbol] });
                      type("");
                    }}
                  >
                    {h.name} <span className="font-mono-num">{h.code}</span>
                  </button>
                ))
              ) : (
                "没有匹配的股票"
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

function remove(list: Ref[], r: Ref) {
  return list.filter((m) => m.key !== r.key);
}
function toggle(list: Ref[], r: Ref) {
  const next = remove(list, r);
  return list.some((m) => m.key === r.key && m.revision === r.revision) ? next : [...next, exact(r)];
}

export function Sources({ owner, q, set, memory }: { owner: string; q: Scope; set: Patch; memory: boolean }) {
  const { term, type, search } = useSearch();
  const [section, setSection] = useState<"materials" | "memories" | "method" | null>(null);
  const linked = useResearchBridge((s) => s.sources);
  const study = useResearchBridge((s) => s.method);
  const key = ["user", owner, "library"];
  const docs = useInfiniteQuery({
    queryKey: [...key, "chooser", search],
    gcTime: 0,
    retry: false,
    initialPageParam: 0,
    enabled: section === "materials" || !!q.materials.length,
    queryFn: ({ signal, pageParam }) =>
      library.find({ term: search, archived: false, offset: pageParam }, signal),
    getNextPageParam: (page, _, offset) => (page.length === 30 ? offset + 30 : undefined),
  });
  const mem = useQuery({
    queryKey: [...key, "memory"],
    gcTime: 0,
    retry: false,
    enabled: memory && (section === "memories" || !!q.memories.length),
    queryFn: ({ signal }) => library.memory(signal),
  });
  const methods = useQuery({
    queryKey: [...key, "available-methods"],
    gcTime: 0,
    retry: false,
    enabled: section === "method" || !!q.method,
    queryFn: ({ signal }) => library.methods(signal),
  });
  const ready = methods.data?.filter((x) => x.active);
  const relevant =
    mem.isFetching || mem.isError
      ? undefined
      : mem.data?.filter(
          (m) =>
            m.enabled &&
            m.confirmed_at &&
            m.category !== "principle" &&
            m.evidence_kind !== "hypothesis" &&
            (!m.symbol || q.symbols.includes(m.symbol))
        );
  const all = docs.data?.pages.flat() ?? [];
  const query = section === "materials" ? docs : section === "memories" ? mem : methods;
  const [names, setNames] = useState<Record<string, string>>({});
  const total = q.materials.length + q.memories.length + Number(!!q.method);
  return (
    <div className="grid gap-2">
      <div className={s.head}>
        <span className="text-ink2">本次授权</span>
        {(
          [
            ["materials", "个人资料"],
            ["memories", "已确认记忆"],
            ["method", "研究方法"],
          ] as const
        ).map(([key, title]) => (
          <button
            key={key}
            className="desk-button"
            aria-pressed={section === key}
            onClick={() => setSection(section === key ? null : key)}
          >
            {title}
            <Plus size={12} />
          </button>
        ))}
        {!!total && (
          <button
            className="desk-button ml-auto"
            onClick={() => set({ materials: [], memories: [], method: null })}
          >
            全部移除
          </button>
        )}
      </div>
      {!!total && (
        <div className={s.head}>
          {q.materials.map((r, i) => (
            <button key={r.key} className={t.chip} onClick={() => set({ materials: remove(q.materials, r) })}>
              {names[r.key] ||
                [...all, ...linked].find((v) => v.key === r.key && v.revision === r.revision)?.title ||
                "资料 " + (i + 1)}{" "}
              · 第 {r.revision} 版 <X size={12} />
            </button>
          ))}
          {q.memories.map((r) => (
            <button key={r.key} className={t.chip} onClick={() => set({ memories: remove(q.memories, r) })}>
              {(memory &&
                relevant?.find((v) => v.key === r.key && v.revision === r.revision)?.content.slice(0, 60)) ||
                "记忆待重新确认"}{" "}
              · 第 {r.revision} 版 <X size={12} />
            </button>
          ))}
          {q.method && (
            <button className={t.chip} onClick={() => set({ method: null })}>
              {ready?.find((x) => x.key === q.method?.key && x.revision === q.method?.revision)?.title ||
                (study?.key === q.method.key && study.revision === q.method.revision
                  ? study.title
                  : "方法待核对")}{" "}
              · 第 {q.method.revision} 版 <X size={12} />
            </button>
          )}
        </div>
      )}
      {section && (
        <div className={t.details}>
          {section === "materials" && (
            <input
              aria-label="检索本人的资料"
              type="search"
              placeholder="输入标题或原文，最多引用六份"
              value={term}
              onChange={(e) => type(e.target.value)}
            />
          )}
          <div className="my-2 max-h-60 overflow-auto">
            {section === "memories" && !memory ? (
              <span>请先在「记忆与纪律」开启研究引用。</span>
            ) : query.isError ? (
              <button className="desk-button" onClick={() => void query.refetch()}>
                读取失败，重试
              </button>
            ) : query.isPending || (query.isFetching && section === "memories") ? (
              "正在读取…"
            ) : section === "materials" ? (
              <>
                {!all.length && "未找到资料，可前往资料库导入。"}
                {all.map((x) => {
                  const on = q.materials.some((r) => r.key === x.key && r.revision === x.revision);
                  const mismatch = x.symbol && !q.symbols.includes(x.symbol);
                  return (
                    <button
                      key={x.key}
                      className={t.choice}
                      aria-pressed={on}
                      disabled={
                        !on &&
                        (!!mismatch || (q.materials.length >= 6 && !q.materials.some((r) => r.key === x.key)))
                      }
                      onClick={() => {
                        set({ materials: toggle(q.materials, x) });
                        setNames({ ...names, [x.key]: x.title });
                      }}
                    >
                      {on ? <Check size={14} /> : <Plus size={14} />}
                      <span>
                        {kinds[x.kind]}　{x.title} · 第 {x.revision} 版
                        <span className="ml-2 text-ink2">
                          {mismatch ? "请先加入 " + x.symbol?.slice(0, 6) : x.symbol?.slice(0, 6)}
                        </span>
                      </span>
                    </button>
                  );
                })}
                {docs.hasNextPage && (
                  <button className="desk-button" onClick={() => void docs.fetchNextPage()}>
                    更多资料
                  </button>
                )}
              </>
            ) : section === "memories" ? (
              <>
                {!relevant?.length && "暂无对应的已确认记忆。"}
                {relevant?.map((x) => {
                  const on = q.memories.some((r) => r.key === x.key && r.revision === x.revision);
                  return (
                    <button
                      key={x.key}
                      className={t.choice}
                      aria-pressed={on}
                      disabled={!on && q.memories.length >= 12 && !q.memories.some((r) => r.key === x.key)}
                      onClick={() => set({ memories: toggle(q.memories, x) })}
                    >
                      {on ? <Check size={14} /> : <Plus size={14} />}
                      <span>
                        {layers[x.category]} · {x.symbol?.slice(0, 6) || "所有股票"} · 第 {x.revision} 版　
                        {x.content}
                      </span>
                    </button>
                  );
                })}
              </>
            ) : (
              <>
                {!ready?.length && "请先在个人方法中验证并启用。"}
                {ready?.map((x) => (
                  <button
                    key={x.key}
                    className={t.choice}
                    aria-pressed={q.method?.key === x.key && q.method.revision === x.revision}
                    onClick={() =>
                      set({
                        method: q.method?.key === x.key && q.method.revision === x.revision ? null : exact(x),
                      })
                    }
                  >
                    {x.title} · 第 {x.revision} 版
                  </button>
                ))}
              </>
            )}
          </div>
          <p className="text-ink2">
            仅引用你选中的版本。资料取前 1,200 字，记忆最多 12 条。停用或修改后，后续执行需重新确认。
          </p>
        </div>
      )}
    </div>
  );
}
