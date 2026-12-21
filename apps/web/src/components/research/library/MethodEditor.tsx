"use client";

import { useState, useRef, useEffect } from "react";
import { useMutation, useQuery } from "@tanstack/react-query";
import { StudyEditor } from "@/components/screener/StudyEditor";
import { StudyResults } from "@/components/screener/StudyResults";
import {
  beginStudy,
  describe,
  fail,
  invalid,
  lab,
  parseStudy,
  type Study,
  type StudyResult,
} from "@/components/screener/studyModel";
import { library, useWrite, type Material, type Method } from "./client";
import s from "./Library.module.css";

type Props = { owner: string; source: Material; previous?: Method; done: () => void; cancel: () => void };

export function extractLines(body: string) {
  const parts = body
    .normalize("NFKC")
    .split(/[\n。]+/)
    .map((x) => x.replace(/^(?:[-*#\s]+|\d+[.、]\s*|(?:选股|观察)?条件[: ]*)+/, "").trim())
    .filter(Boolean);
  const found = parts.flatMap((text) => {
    if (text.length > 360) return [];
    try {
      return [{ text, groups: parseStudy(text) }];
    } catch {
      return [];
    }
  });
  return { found: found.slice(0, 20), total: parts.length };
}

export function MethodEditor(props: Props) {
  const calendar = useQuery({ queryKey: ["lab-days"], queryFn: ({ signal }) => lab.days(signal) });
  if (!calendar.data?.length)
    return (
      <div className={s.head}>
        <button className="desk-button" onClick={props.cancel}>
          返回
        </button>
        {calendar.isLoading ? "正在核对收盘样本…" : "没有可供验证的收盘数据。资料已保留。"}
      </div>
    );
  return <Editor {...props} days={calendar.data} />;
}

function Editor({ source, previous, done, cancel, days }: Props & { days: string[] }) {
  const [{ found, total }] = useState(() => extractLines(source.body));
  const [spec, setSpec] = useState<Study>(
    () => previous?.study ?? { ...beginStudy(days), groups: found[0]?.groups ?? [] }
  );
  const [draft, setDraft] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [title, setTitle] = useState(previous?.title ?? source.title);
  const [accept, setAccept] = useState(false);
  const check = useMutation({ mutationFn: (study: Study) => library.verify(source, study), gcTime: 0 });
  const results = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (check.data) results.current?.scrollIntoView({ block: "start" });
  }, [check.data]);
  const adopt = useWrite((result: StudyResult) => library.adopt(title, source, result, previous), done);
  const reset = () => {
    setAccept(false);
    setError("");
    check.reset();
    adopt.reset();
  };
  const change = (next: Study) => {
    reset();
    setSpec(next);
  };
  const busy = check.isPending || adopt.isPending;
  const issues =
    error ||
    (!spec.groups.length
      ? "请先选择原文中的条件，或输入可核对的量价规则。"
      : draft !== null
        ? "请先将文字生成条件。"
        : invalid(spec, days));
  return (
    <div className="space-y-4">
      <div className={s.head}>
        <strong>{previous ? "修订个人方法" : "从资料提炼方法"}</strong>
        <button className="desk-button" onClick={cancel} disabled={busy}>
          取消
        </button>
      </div>
      <p className="break-words text-ink2">
        {source.title} · 第 {source.revision} 版　共 {total} 段，从中提取 {found.length}{" "}
        条可识别条件。其余内容请逐条检查。
      </p>
      <details>
        <summary className="cursor-pointer text-optic">核对原文</summary>
        <p className="mt-2 max-h-56 overflow-auto whitespace-pre-wrap rounded-subtle bg-subtle p-3">
          {source.body}
        </p>
      </details>
      <div className="flex flex-wrap gap-1.5">
        {found.map((p, i) => (
          <button
            className="max-w-full break-words rounded-subtle bg-subtle px-3 py-2 text-left hover:text-optic"
            key={i}
            disabled={busy}
            onClick={() => {
              change({ ...spec, groups: p.groups });
              setDraft(null);
            }}
          >
            {p.text}
          </button>
        ))}
      </div>
      <div className={s.body}>
        <section className="min-w-0 space-y-3">
          <label className={s.field}>
            方法名称
            <input
              maxLength={140}
              required
              value={title}
              onChange={(e) => {
                setTitle(e.target.value);
                setAccept(false);
              }}
            />
          </label>
          <StudyEditor
            days={days}
            busy={busy}
            draft={draft}
            setDraft={(v) => {
              reset();
              setDraft(v);
            }}
            spec={spec}
            update={change}
            warn={setError}
          />
          {issues && <p className="text-gold">{issues}</p>}
          {check.isError && (
            <p role="alert" className="text-gold">
              {fail(check.error)}
            </p>
          )}
          <button
            className={s.primary + " w-full"}
            disabled={busy || !!issues}
            onClick={() => {
              setAccept(false);
              check.mutate(spec);
            }}
          >
            {check.isPending ? "正在逐日验证…" : "确认规则并验证样本"}
          </button>
        </section>
        <div ref={results} className="min-w-0 scroll-mt-14">
          {check.data ? (
            <div className="space-y-3">
              <p className="rounded-subtle bg-subtle p-3">{describe(check.data.study.groups)}</p>
              {check.data.summary.samples ? (
                <div className="space-y-3">
                  <label className="flex items-start gap-2 leading-5">
                    <input
                      type="checkbox"
                      className="mt-1"
                      checked={accept}
                      onChange={() => setAccept(!accept)}
                    />
                    已复核样本和缺口。此版本仅供本人主动选用，历史表现不能推断未来。
                  </label>
                  <button
                    className={s.primary}
                    disabled={busy || !accept || !title.trim()}
                    onClick={() => adopt.mutate(check.data!)}
                  >
                    确认启用第 {(previous?.revision ?? 0) + 1} 版
                  </button>
                  {adopt.isError && (
                    <p role="alert" className="text-gold">
                      {fail(adopt.error)}
                    </p>
                  )}
                </div>
              ) : (
                <p className="text-gold">没有可核对的完成样本，请修改条件或日期后再验证。</p>
              )}
              <StudyResults result={check.data} />
            </div>
          ) : (
            <p className="rounded-subtle bg-subtle p-4 leading-6 text-ink2">
              先确认条件和观察窗口，再逐个收盘日验证。缺少价格、停牌或尚未走完观察期的样本分开列出。验证完成前仅保留为草稿。
            </p>
          )}
        </div>
      </div>
    </div>
  );
}
