"use client";

import { useState } from "react";
import Link from "next/link";
import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { ApiError, request } from "@/lib/httpClient";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { withFilters } from "./discoveryRoute";
import {
  caseUrl,
  detailHref,
  formatTime,
  outcomeNames,
  reasonNames,
  scopeOf,
  type Assessment,
  type CaseForm,
  type Entry,
} from "./decisionFacts";
import { SectorFacts } from "./SectorFacts";

const field =
  "min-h-9 rounded-xl bg-subtle px-3 py-2 text-ink1 focus:outline focus:outline-1 focus:outline-optic";
const button = "desk-button min-h-8 rounded-xl bg-subtle px-3 text-ink1 disabled:opacity-50";

function RecordCard({ item, jump }: { item: Entry; jump?: boolean }) {
  return (
    <article className="space-y-2 rounded-2xl bg-subtle/50 p-3">
      <div className="flex flex-wrap items-center gap-2">
        <b>{item.snapshot.sector_name}</b>
        <span className="font-mono-num text-ink2">{item.trade_date}</span>
        <span className="text-optic">
          {outcomeNames[item.outcome]} · {reasonNames[item.reason]}
        </span>
        <span className="ml-auto text-[11px] text-ink2">第 {item.revision} 次</span>
      </div>
      {item.note && <p className="whitespace-pre-wrap break-words leading-5">{item.note}</p>}
      <div className="flex flex-wrap gap-x-3 text-[11px] text-ink2">
        <span>记录于 {formatTime(item.recorded_at)}</span>
        {jump && (
          <Link className="text-optic" href={detailHref(item.level, item.sector_code, item.trade_date)}>
            回到该交易日 ↗
          </Link>
        )}
      </div>
      <details>
        <summary className="cursor-pointer py-1 text-optic">核对当时依据</summary>
        <p className="mb-2 text-ink2">
          {item.snapshot.archived ? "收盘归档" : "按当日资料复算"} · 记录后保留原值
        </p>
        <SectorFacts data={item.snapshot} />
      </details>
    </article>
  );
}

export function SectorCases({ data, refresh }: { data?: Assessment; refresh: () => void }) {
  const token = useAuthStore((s) => s.accessToken);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const hidden = useTerminalStore((s) => s.hideSymbols || s.hideResearch || s.privacyMode);
  if (!token || !owner)
    return (
      <p className="py-6 text-ink2">
        登录后可保存观察、漏判和误判记录。
        <Link
          className="ml-2 text-optic"
          href={withFilters("/login", {
            next: data ? detailHref(data.level, data.sector_code, data.trade_date) : "/theme",
          })}
        >
          去登录
        </Link>
      </p>
    );
  if (hidden) return <p className="py-4 text-ink2">已隐藏个人复核记录。</p>;
  return <History key={owner} {...{ data, refresh, token, owner }} />;
}

type Props = { owner: string; token: string; data?: Assessment; refresh: () => void };

function History({ data, token, owner, refresh }: Props) {
  const [all, setAll] = useState(!data);
  const [kind, setKind] = useState("");
  const scope = !all && data ? scopeOf(data) : {};
  const history = useInfiniteQuery({
    queryKey: ["sector-cases", owner, scope],
    queryFn: ({ signal, pageParam }) =>
      request<Entry[]>(withFilters(caseUrl, { ...scope, offset: pageParam }), { token, signal }),
    initialPageParam: 0,
    getNextPageParam: (last, pages) => (last.length < 20 ? undefined : pages.length * 20),
    gcTime: 0,
    retry: false,
  });
  const rows = history.data?.pages.flat() ?? [];
  const visible = rows.filter((item) => !kind || kind === item.outcome);
  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        {data && (
          <button type="button" className={button} onClick={() => setAll(!all)}>
            {all ? "返回当前板块" : "全部复核记录"}
          </button>
        )}
        <select
          aria-label="筛选已载入的复核记录"
          className={field}
          value={kind}
          onChange={(e) => setKind(e.target.value)}
        >
          <option value="">全部结果</option>
          {Object.entries(outcomeNames).map(([k, v]) => (
            <option key={k} value={k}>
              {v}
            </option>
          ))}
        </select>
      </div>
      {history.isPending ? (
        <p>正在读取复核记录…</p>
      ) : history.isError ? (
        <button type="button" onClick={() => void history.refetch()} className={button}>
          无法读取，点击重试
        </button>
      ) : (
        <>
          {data && !all && (
            <Form
              data={data}
              owner={owner}
              token={token}
              initial={rows[0]}
              refresh={() => {
                void history.refetch();
                refresh();
              }}
            />
          )}
          {!visible.length && (
            <p className="py-2 text-ink2">{rows.length ? "已载入的记录中暂无此结果。" : "尚无复核记录。"}</p>
          )}
          {visible.map((item) => (
            <RecordCard
              key={[item.trade_date, item.sector_code, item.level, item.revision].join(":")}
              item={item}
              jump={all}
            />
          ))}
          {history.hasNextPage && (
            <button
              className={button}
              disabled={history.isFetchingNextPage}
              onClick={() => void history.fetchNextPage()}
            >
              继续载入
            </button>
          )}
        </>
      )}
    </div>
  );
}

function Form({ data, initial, owner, token, refresh }: Props & { data: Assessment; initial?: Entry }) {
  const client = useQueryClient();
  const [revision, setRevision] = useState(initial?.revision ?? 0);
  const [form, setForm] = useState<CaseForm>({ outcome: "follow", reason: "evidence", note: "" });
  const update = <K extends keyof CaseForm>(key: K, value: CaseForm[K]) =>
    setForm((f) => ({ ...f, [key]: value }));
  const save = useMutation({
    mutationFn: () =>
      request<{ revision: number }>(caseUrl, {
        token,
        method: "POST",
        body: JSON.stringify({ ...scopeOf(data), revision, digest: data.digest, ...form }),
      }),
    onSuccess: async (result) => {
      if (useAuthStore.getState().authUser?.user_id !== owner) return;
      setRevision(result.revision);
      update("note", "");
      await client.invalidateQueries({ queryKey: ["sector-cases", owner] });
      useTerminalStore.getState().pushToast({ tone: "success", title: "已保存复核和当时依据" });
    },
    retry: false,
  });
  const conflict = save.error instanceof ApiError && save.error.status === 409;
  return (
    <form
      className="grid grid-cols-2 gap-2"
      onSubmit={(e) => {
        e.preventDefault();
        if (!save.isPending && !conflict) save.mutate();
      }}
    >
      <select
        className={field}
        aria-label="复核结论"
        value={form.outcome}
        onChange={(e) => update("outcome", e.target.value as CaseForm["outcome"])}
      >
        {Object.entries(outcomeNames).map(([k, v]) => (
          <option value={k} key={k}>
            {v}
          </option>
        ))}
      </select>
      <select
        className={field}
        aria-label="复核原因"
        value={form.reason}
        onChange={(e) => update("reason", e.target.value as CaseForm["reason"])}
      >
        {Object.entries(reasonNames).map(([k, v]) => (
          <option value={k} key={k}>
            {v}
          </option>
        ))}
      </select>
      {form.outcome === "follow" && (
        <p className="col-span-2 text-[11px] leading-5 text-ink2">
          加入观察后，连续两个收盘日有归档时，阶段或核心变化会进入提醒中心。保存其他结论可停止观察。
        </p>
      )}
      <textarea
        rows={3}
        className={field + " col-span-2 resize-y"}
        required={form.outcome !== "follow"}
        maxLength={600}
        aria-label="核对依据"
        value={form.note}
        placeholder={
          form.outcome === "follow" ? "写下下一步要验证的信号（选填）" : "记录原判断和新证据的差异"
        }
        onChange={(e) => update("note", e.target.value)}
      />
      {save.error && (
        <p role="alert" className="col-span-2 text-gold">
          {conflict ? "记录或行情已有更新，请重新核对。" : "暂时无法保存，请核对输入后重试。"}
        </p>
      )}
      <span className="self-center text-[11px] text-ink2">保存当前依据，保留过往记录</span>
      {conflict ? (
        <button
          type="button"
          className={button}
          onClick={() => {
            save.reset();
            refresh();
          }}
        >
          刷新并核对
        </button>
      ) : (
        <button
          type="submit"
          className="min-h-9 rounded-xl bg-optic/15 font-semibold text-optic disabled:opacity-50"
          disabled={
            save.isPending ||
            (!!initial && initial.revision !== revision) ||
            (form.outcome !== "follow" && !form.note.trim())
          }
        >
          {save.isPending ? "保存中…" : "保存复核"}
        </button>
      )}
      {!conflict && initial && initial.revision !== revision && (
        <button
          type="button"
          onClick={() => setRevision(initial.revision)}
          className={button + " col-span-2"}
        >
          已核对第 {initial.revision} 次记录，继续填写
        </button>
      )}
    </form>
  );
}
