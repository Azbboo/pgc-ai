"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowUpRight, ChevronLeft, ChevronRight, Plus, RefreshCw } from "lucide-react";
import type {
  ApiIssuer,
  ApiRelation,
  ApiStudyPlan,
  ApiStudyReview,
  ApiTarget,
  ApiWindow,
} from "@pgc-ai/api-contract";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { publishMemberChange } from "@/hooks/useMemberChanges";
import { request, ApiError } from "@/lib/httpClient";
import { StudyComposer, directions, type Draft } from "./StudyComposer";
import { WindowFacts, DomesticResponse } from "./WindowFacts";
import { beijing, filingPage, stocks } from "./links";
import css from "./StockResearch.module.css";

type Sample = { cn: ApiTarget | null; us: (ApiWindow & { retrospective: boolean }) | null };
type Judgement = NonNullable<ApiStudyReview["result"]>;
type Study = {
  study_id: string;
  revision: number;
  archived: boolean;
  saved: string;
  observation: Sample;
  original: ApiStudyPlan & {
    baseline?: Sample;
    issuer: ApiIssuer;
    caption: string;
    at: string;
    name: string;
    relation?: ApiRelation | null;
  };
  trail: Array<{
    action: ApiStudyReview["action"];
    recorded_at: string;
    revision: number;
    data: { result: Judgement; note: string; observation: Sample };
  }>;
};
type Page = { rows: Study[]; more: boolean };
type Location = Omit<Draft, "kind">;
const route = "/user/market-studies";
const judgments = { consistent: "符合", different: "偏离", uncertain: "待核验" };
const labels = { filing: "财报", event: "事件", plan: "计划" };

function Record({
  row,
  pending,
  send,
}: {
  row: Study;
  pending: boolean;
  send: (body: ApiStudyReview) => void;
}) {
  const { original: r, study_id, revision, observation } = row;
  const [note, setNote] = useState("");
  const [outcome, setOutcome] = useState<Judgement>("uncertain");
  const complete = r.cn ? observation.cn?.status === "closed" : observation.us?.pct != null;
  return (
    <section className="space-y-4 break-words">
      <div className="flex flex-wrap items-center gap-2">
        <b className="mr-auto text-base">{r.caption}</b>
        {r.url && (
          <a className={css.quiet} target="_blank" rel="noreferrer" href={r.url}>
            原文 <ArrowUpRight size={13} />
          </a>
        )}
        <button
          className={css.tap}
          disabled={pending}
          onClick={() => send({ study_id, revision, action: row.archived ? "restore" : "archive" })}
        >
          {row.archived ? "恢复记录" : "归档"}
        </button>
      </div>
      <p className={css.caption}>
        {r.kind === "plan" ? "预计公布" : r.kind === "filing" ? "文件受理" : "个人标注的事件时间"}
        <span className="font-mono-num"> {beijing(r.at)} </span> · 北京时间
      </p>
      <div className="flex flex-wrap items-center gap-2">
        <Link
          className={css.tap}
          href={stocks(r.issuer.access === "core" ? "financials" : "directory", r.us)}
        >
          {r.us} {r.issuer.name_cn}
        </Link>
        {r.kind === "filing" && r.accession && r.issuer.access === "core" && (
          <Link className={css.quiet} href={filingPage(r.us, row.saved, r.accession)}>
            回看记录时的财报
          </Link>
        )}
        {r.cn && (
          <>
            <Link className={css.tap} href={"/?symbol=" + r.cn}>
              → {r.name} {r.cn}
            </Link>
            <Link className={css.quiet} href={stocks("world", r.us, r.cn)}>
              产业依据
            </Link>
          </>
        )}
      </div>
      {r.relation && (
        <a
          className="block text-ink2 hover:text-optic"
          target="_blank"
          rel="noreferrer"
          href={r.relation.url}
        >
          {r.relation.fact} {r.relation.source} ↗
        </a>
      )}
      <div className={css.soft + " space-y-2"}>
        <div className="flex flex-wrap justify-between gap-1">
          <b>原判断 · {directions[r.direction]}</b>
          <span className="font-mono-num text-ink2">{beijing(row.saved)} 记录</span>
        </div>
        {r.propagation && <p className="text-ink2">个人推测 · {r.propagation}</p>}
        <p className="whitespace-pre-wrap">{r.thesis}</p>
        <p className="whitespace-pre-wrap text-ink2">失效条件 · {r.risk}</p>
        {r.baseline && (r.baseline.cn || r.baseline.us) && (
          <details>
            <summary className="cursor-pointer text-ink2">保存判断时的行情</summary>
            {r.baseline.cn && <DomesticResponse value={r.baseline.cn} />}
            {r.baseline.us && <WindowFacts sample={r.baseline.us} />}
          </details>
        )}
      </div>
      {r.kind === "plan" && <p className="text-gold">按原先预计时间对照。实际披露时刻需另行查证。</p>}
      {observation.cn && (
        <div>
          <b>{r.name} · 目标交易日</b>
          <DomesticResponse value={observation.cn} />
        </div>
      )}
      {observation.us ? (
        <details open={!r.cn}>
          <summary className="mb-3 cursor-pointer font-semibold">
            {r.us} · 美东收盘窗口 {observation.us.retrospective ? " · 事后记录" : ""}
          </summary>
          <WindowFacts sample={observation.us} />
        </details>
      ) : (
        <p className="text-ink2">暂无已授权、可对应主体的美股收盘资料。</p>
      )}
      {row.trail.map((log) => (
        <div className={css.stream} key={log.revision}>
          <i />
          <div>
            <span className="font-mono-num text-ink2">{beijing(log.recorded_at)} · </span>
            {log.action !== "review" ? (
              log.action === "archive" ? (
                "已归档"
              ) : (
                "已恢复"
              )
            ) : (
              <>
                <b>个人核验 · {judgments[log.data.result]}</b>
                <p className="mt-1 whitespace-pre-wrap">{log.data.note}</p>
                <details className="mt-1">
                  <summary className="cursor-pointer text-ink2">当时留存的行情</summary>
                  {log.data.observation.cn && <DomesticResponse value={log.data.observation.cn} />}
                  {log.data.observation.us && <WindowFacts sample={log.data.observation.us} />}
                  {!log.data.observation.cn && !log.data.observation.us && <p>当时未取得可查行情。</p>}
                </details>
              </>
            )}
          </div>
        </div>
      ))}
      {!row.archived && (
        <form
          className="space-y-2"
          onSubmit={(e) => {
            e.preventDefault();
            if (!pending && note.trim())
              send({ study_id, revision, action: "review", result: complete ? outcome : "uncertain", note });
          }}
        >
          <div className="flex flex-wrap gap-1">
            {(Object.keys(judgments) as Judgement[]).map((key) => (
              <button
                key={key}
                type="button"
                className={css.quiet}
                disabled={!complete && key !== "uncertain"}
                aria-pressed={(complete ? outcome : "uncertain") === key}
                onClick={() => setOutcome(key)}
              >
                {judgments[key]}
              </button>
            ))}
          </div>
          {!complete && <p className={css.caption}>收盘资料不足，仅保存待核验笔记。</p>}
          <textarea
            aria-label="核验依据"
            className={css.field}
            required
            maxLength={1000}
            rows={3}
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder="对照最初的判断和价格反应，写下证据和仍需确认的部分"
          />
          <button disabled={pending || !note.trim()} className={css.action}>
            追加核验
          </button>
        </form>
      )}
    </section>
  );
}

export function StudiesView(props: Location) {
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const login = useGuestAuthGate();
  if (hidden) return <div className={css.surface}>隐私模式已隐藏个人计划和核验记录。</div>;
  if (!token || !owner || owner === "user-demo-trader")
    return (
      <div className={css.surface}>
        <button className={css.tap} onClick={() => login("登录后可写下判断、核对目标收盘与追加复盘")}>
          登录后查看个人计划与核验
        </button>
      </div>
    );
  return <PrivateShelf key={owner} {...props} owner={owner} token={token} />;
}

function PrivateShelf({ owner, token, us, cn, filing }: Location & { owner: string; token: string }) {
  const router = useRouter();
  const create = useSearchParams().get("new");
  const compose = !!filing || create === "event" || create === "plan";
  const cache = useQueryClient();
  const [offset, setOffset] = useState(0);
  const [focus, setFocus] = useState("");
  const [status, setStatus] = useState("");
  const base = stocks("studies", us, cn);
  const prefix = ["user", owner, "market-studies"];
  const shelf = useQuery({
    queryKey: [...prefix, us, cn, offset],
    gcTime: 0,
    retry: false,
    queryFn: ({ signal }) =>
      request<Page>(route + "?" + new URLSearchParams({ us, cn, offset: String(offset) }), { signal, token }),
  });
  const rows = shelf.data?.rows ?? [];
  const current = rows.find((r) => r.study_id === focus) ?? rows[0];
  const write = useMutation({
    mutationFn: (body: ApiStudyPlan | ApiStudyReview) => {
      if (owner !== useAuthStore.getState().authUser?.user_id) throw Error();
      return request<{ study_id: string; revision: number }>(route, {
        token,
        method: "POST",
        body: JSON.stringify(body),
      });
    },
    retry: false,
    onSuccess: (data, body) => {
      if (owner !== useAuthStore.getState().authUser?.user_id) return;
      setFocus(data.study_id);
      setOffset(0);
      publishMemberChange(owner, "research");
      if (body.action === "record") router.replace(stocks("studies", body.us, body.cn), { scroll: false });
      setStatus(
        body.action === "record" ? "已保存原判断" : body.action === "review" ? "已留存这次核验" : "记录已更新"
      );
    },
    onSettled: () => cache.invalidateQueries({ queryKey: prefix }),
  });
  const error =
    write.error instanceof ApiError && write.error.status === 409
      ? "记录有更新，请刷新后核对。"
      : write.error instanceof ApiError &&
          write.error.status === 422 &&
          !write.error.message.includes("input") &&
          write.error.message.length < 90
        ? write.error.message
        : "未能保存，请核对输入与登录状态。";
  function jump(v: string) {
    setStatus("");
    write.reset();
    router.push(v, { scroll: false });
  }
  return (
    <div className={css.body}>
      <aside className={css.stack + " " + css.compact + (compose ? " max-md:!hidden" : "")}>
        <div className="flex flex-wrap items-center gap-2 p-3">
          <button className={css.tap} onClick={() => jump(base + "&new=event")}>
            <Plus size={14} />
            事件
          </button>
          <button className={css.tap} onClick={() => jump(base + "&new=plan")}>
            <Plus size={14} />
            计划
          </button>
          <button
            disabled={shelf.isFetching}
            className={css.quiet + " ml-auto"}
            aria-label="刷新核验列表"
            onClick={() => void shelf.refetch()}
          >
            <RefreshCw size={14} />
          </button>
        </div>
        {(us || cn) && (
          <div className="flex flex-wrap items-center justify-between gap-1 px-3">
            <span className="font-mono-num text-optic">
              {us} {cn}
            </span>
            <Link href={stocks("studies")} className={css.quiet}>
              全部记录
            </Link>
          </div>
        )}
        <div className="desk-scroll min-h-0 flex-1 overflow-auto p-2">
          {shelf.isError ? (
            <p className="p-2 text-gold">未能读取本人记录，请重试。</p>
          ) : (
            !rows.length && (
              <p className="p-2 text-ink2">
                {shelf.isPending ? "正在核对本人记录…" : "暂无匹配记录。可先记一条计划或事件。"}
              </p>
            )
          )}
          {rows.map((r) => (
            <button
              className={css.pick}
              key={r.study_id}
              disabled={write.isPending}
              aria-pressed={!compose && current === r}
              onClick={() => {
                setFocus(r.study_id);
                jump(base);
              }}
            >
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center justify-between gap-1">
                  <b className="font-mono-num">
                    {r.original.us} {r.original.name}
                  </b>
                  <span className={css.caption}>{r.archived ? "已归档" : labels[r.original.kind]}</span>
                </div>
                <div className="truncate">{r.original.caption}</div>
                <p className="font-mono-num text-ink2">
                  {beijing(r.saved).slice(0, 16)} · 第 {r.revision} 版
                </p>
              </div>
            </button>
          ))}
        </div>
        {(offset > 0 || shelf.data?.more) && (
          <div className="flex justify-end p-2">
            <button
              className={css.quiet}
              aria-label="上一页"
              disabled={!offset}
              onClick={() => setOffset(offset - 20)}
            >
              <ChevronLeft size={14} />
            </button>
            <button
              className={css.quiet}
              aria-label="下一页"
              disabled={!shelf.data?.more}
              onClick={() => setOffset(offset + 20)}
            >
              <ChevronRight size={14} />
            </button>
          </div>
        )}
      </aside>
      <div className={css.surface}>
        {status && (
          <p className="mb-2 text-optic" role="status">
            {status}
          </p>
        )}
        {compose ? (
          <StudyComposer
            key={filing + create}
            draft={{ us, cn, filing, kind: filing ? "filing" : create === "plan" ? "plan" : "event" }}
            cancel={() => jump(base)}
            send={(v) => write.mutate(v)}
            pending={write.isPending}
          />
        ) : current ? (
          <Record
            key={current.study_id + current.revision}
            row={current}
            pending={write.isPending}
            send={(v) => write.mutate(v)}
          />
        ) : (
          <div className="flex flex-wrap items-center gap-3">
            <button className={css.action} onClick={() => jump(base + "&new=plan")}>
              写下下一次预期
            </button>
            <Link href={stocks("world", us, cn)} className={css.tap}>
              从产业关联开始
            </Link>
          </div>
        )}
        {write.isError && (
          <p className="mt-2 text-gold" role="alert">
            {error}
          </p>
        )}
      </div>
    </div>
  );
}
