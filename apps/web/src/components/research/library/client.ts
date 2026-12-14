"use client";

import type { components } from "@pgc-ai/api-contract";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { publishMemberChange } from "@/hooks/useMemberChanges";
import { request } from "@/lib/httpClient";
import { useAuthStore } from "@/stores/useTerminalStore";
import type { Study, StudyResult } from "@/components/screener/studyModel";

export const kinds = {
  text: "文档",
  chart: "图表",
  note: "笔记",
  clip: "剪报",
  report: "报告",
  answer: "回答",
};
export const layers = {
  preference: "偏好",
  stock: "个股",
  plan: "计划",
  decision: "决策",
  outcome: "结果",
  mistake: "错误",
  learning: "学习",
  principle: "纪律原则",
};
export const basis = { member: "本人陈述", observation: "观察记录", hypothesis: "待核实推测" };
type Schema = components["schemas"];

export type Kind = keyof typeof kinds;
export type Layer = keyof typeof layers;
export type Ref = Schema["Ref"];
export type Brief = Schema["MaterialSummary"] & { kind: Kind };
export type Material = Schema["MaterialDetail"] & { kind: Kind };
export type Draft = {
  title: string;
  kind: Kind;
  body: string;
  source: string;
  source_id: string;
  symbol?: string | null;
  source_revision?: number;
};
export type Linked = Schema["ImportSource"];
export type Memory = Schema["MemoryEntry"] & { category: Layer; evidence_kind: keyof typeof basis };
export type Method = Schema["MethodSummary"] & { study: Study };
type Search = { term: string; kind?: Kind; symbol?: string; archived: boolean; offset: number };
const path = "/user/research";
export const uid = () => crypto.randomUUID().replaceAll("-", "");
export const exact = ({ key, revision }: Ref) => ({ key, revision });
export const get = <T>(endpoint: string, signal?: AbortSignal) => request<T>(path + endpoint, { signal });
export const post = <T>(endpoint: string, body: object, signal?: AbortSignal) =>
  request<T>(path + endpoint, { method: "POST", body: JSON.stringify(body), signal });
export const library = {
  find: (q: Search, signal?: AbortSignal) => post<Brief[]>("/search", q, signal),
  open: (ref: Ref, signal?: AbortSignal) =>
    get<Material>("/materials/" + ref.key + "?revision=" + ref.revision, signal),
  history: (key: string, signal?: AbortSignal, before?: number) =>
    get<Brief[]>("/materials/" + key + "/versions" + (before ? "?before=" + before : ""), signal),
  save: (draft: Draft, ref?: Ref) =>
    post<Material>("/materials", { ...draft, ...(ref ? exact(ref) : { key: uid() }), confirmed: true }),
  archive: (record: Brief) => post<Material>("/materials", { ...exact(record), archive: !record.archived }),
  listSources: (kind: Kind, offset: number, signal: AbortSignal) =>
    get<Linked[]>("/sources?kind=" + kind + "&offset=" + offset, signal),
  memory: (signal: AbortSignal) => get<Memory[]>("/memory", signal),
  updateMemory: (value: object) => post<Memory[]>("/memory", value),
  methods: (signal: AbortSignal, key?: string) =>
    get<Method[]>("/methods" + (key ? "?key=" + key : ""), signal),
  viewMethod: (ref: Ref, signal: AbortSignal) =>
    get<Method & { result: StudyResult }>("/methods/" + ref.key + "?revision=" + ref.revision, signal),
  verify: (source: Ref, study: Study) =>
    post<StudyResult>("/methods/check", { source: exact(source), study, confirmed: true }),
  adopt: (title: string, source: Ref, result: StudyResult, prev?: Ref) =>
    post<Method>("/methods", {
      ...(prev ? exact(prev) : { key: uid(), revision: 0 }),
      source: exact(source),
      study: result.study,
      title,
      digest: result.digest,
      accept: true,
      confirmed: true,
    }),
  disable: (ref: Ref) => post<Method>("/methods", { ...exact(ref), action: "disable", confirmed: true }),
};

export function useWrite<T, A>(fn: (data: A) => Promise<T>, done: (value: T) => void) {
  const user = useAuthStore((s) => s.authUser?.user_id);
  const cache = useQueryClient();
  return useMutation({
    mutationFn: fn,
    retry: 0,
    gcTime: 0,
    onSuccess: (value) => {
      if (!user || user !== useAuthStore.getState().authUser?.user_id) return;
      void cache.invalidateQueries({ queryKey: ["user", user, "library"] });
      publishMemberChange(user, "research");
      done(value);
    },
  });
}

export function download(materials: Material[]) {
  const contents = materials
    .map((m) =>
      [
        m.title + " · 第 " + m.revision + " 版",
        m.source,
        m.recorded_at,
        m.body,
        ...(m.chart
          ? m.chart.dates.map((day, i) => {
              const bar = m.chart!.bars[i];
              return (
                day +
                "　" +
                (bar
                  ? [
                      "开 " + (bar.open ?? "—"),
                      "高 " + (bar.high ?? "—"),
                      "低 " + (bar.low ?? "—"),
                      "收 " + (bar.close ?? "—"),
                    ].join("　")
                  : "当日缺价")
              );
            })
          : []),
      ].join("\n\n")
    )
    .join("\n\n────────────\n\n");
  const href = URL.createObjectURL(new Blob([contents], { type: "text/plain;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = href;
  a.download = "私人投研资料-" + new Date().toISOString().slice(0, 10) + ".txt";
  a.click();
  setTimeout(() => URL.revokeObjectURL(href), 1000);
}
