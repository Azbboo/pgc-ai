"use client";

import { useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { History, RefreshCw, X } from "lucide-react";
import { useAuthStore } from "@/stores/useTerminalStore";
import { researchNotesApi, type ShareDraft, type ShareScope } from "@/lib/researchNotesApi";
import { checkTime } from "./notebookModel";

const field =
  "w-full rounded-lg border border-line-strong bg-panel p-2.5 text-[13px] outline-none focus:border-optic";
const primary = "desk-button !bg-[var(--control-selected)] !text-optic disabled:opacity-50";

export function parseHandles(raw: string): string[] | null {
  const handles = raw
    .trim()
    .toLowerCase()
    .split(/[\s,，、]+/)
    .filter(Boolean);
  if (
    !handles.length ||
    handles.length > 20 ||
    new Set(handles).size !== handles.length ||
    handles.some((h) => !/^[a-z0-9_.-]{3,32}$/.test(h))
  )
    return null;
  return handles;
}

export function ShareEditor({
  busy,
  save,
  cancel,
}: {
  busy: boolean;
  save: (draft: ShareDraft, target: ShareScope) => void;
  cancel: () => void;
}) {
  const [scope, setScope] = useState<ShareScope["scope"]>("members");
  const [raw, setRaw] = useState("");
  const [title, setTitle] = useState("");
  const [summary, setSummary] = useState("");
  const [preview, setPreview] = useState(false);
  const names = scope === "circle" ? [] : parseHandles(raw);
  const target = scope === "circle" ? "所有圈内成员" : names?.join("、");
  const valid = !!names && !!title.trim() && !!summary.trim();
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (!valid || busy) return;
    setPreview(true);
  };
  return (
    <section className="space-y-3 rounded-xl bg-subtle p-3">
      <div className="flex items-center justify-between">
        <b>{preview ? "核对分享内容" : "撰写独立摘要"}</b>
        <button className="desk-button" type="button" disabled={busy} onClick={cancel} aria-label="取消分享">
          <X size={15} />
        </button>
      </div>
      {preview ? (
        <>
          <p className="break-words leading-5 text-ink2">
            分享给 <b className="text-optic">{target}</b>
          </p>
          <article className="space-y-1 rounded-lg bg-panel p-3">
            <h4 className="break-words text-sm font-semibold">{title.trim()}</h4>
            <p className="whitespace-pre-wrap break-words text-[13px] leading-6">{summary.trim()}</p>
          </article>
          <p className="leading-5 text-ink2">
            对方只看到上面的标题和摘要。撤回后将从对方的圈内动态中移除，已复制的内容无法收回。
          </p>
          <div className="flex flex-wrap justify-end gap-2">
            <button type="button" className="desk-button" disabled={busy} onClick={() => setPreview(false)}>
              返回修改
            </button>
            <button
              type="button"
              className={primary}
              disabled={busy || !valid}
              onClick={() => {
                if (names) save({ title: title.trim(), summary: summary.trim() }, { scope, members: names });
              }}
            >
              {scope === "members" ? "确认分享给指定成员" : "确认分享到圈内"}
            </button>
          </div>
        </>
      ) : (
        <form className="space-y-3" onSubmit={submit}>
          <div role="group" aria-label="分享范围" className="flex rounded-lg bg-app p-1">
            <button
              className="desk-button flex-1"
              type="button"
              aria-pressed={scope === "members"}
              onClick={() => setScope("members")}
            >
              指定成员
            </button>
            <button
              className="desk-button flex-1"
              type="button"
              aria-pressed={scope === "circle"}
              onClick={() => setScope("circle")}
            >
              全圈可见
            </button>
          </div>
          {scope === "members" && (
            <div className="space-y-1">
              <input
                className={field}
                value={raw}
                aria-label="成员用户名"
                placeholder="输入对方的用户名，多个用逗号分开"
                autoComplete="off"
                maxLength={700}
                required
                onChange={(e) => setRaw(e.target.value)}
              />
              <p className={raw && !names ? "text-gold" : "text-ink2"}>
                最多 20 人，请填写不重复的用户名，勿填昵称或邮箱。
              </p>
            </div>
          )}
          <input
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            required
            maxLength={80}
            className={field}
            placeholder="分享标题"
            aria-label="分享标题"
          />
          <textarea
            value={summary}
            onChange={(e) => setSummary(e.target.value)}
            required
            maxLength={300}
            rows={4}
            className={field}
            placeholder="撰写可供对方阅读的摘要"
            aria-label="分享摘要内容"
          />
          <div className="flex flex-wrap items-center gap-2">
            <span className="min-w-0 flex-1 basis-44 leading-5 text-ink2">
              请移除联系方式、账户、持仓和个人交易细节。
            </span>
            <button type="submit" className={primary} disabled={!valid || busy}>
              预览摘要
            </button>
          </div>
        </form>
      )}
    </section>
  );
}

export function MyShares({
  revoke,
  busy,
}: {
  revoke: (id: string, expected: string) => void;
  busy: boolean;
}) {
  const token = useAuthStore((s) => s.accessToken);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const query = useQuery({
    queryKey: ["user", owner, "my-shares"],
    queryFn: ({ signal }) => researchNotesApi.shares(token!, signal),
    enabled: Boolean(token && owner),
    gcTime: 0,
    retry: 1,
    refetchInterval: 60_000,
  });
  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between gap-2 text-ink2">
        <p>仅本人可见，含已撤回的摘要。</p>
        <button
          aria-label="刷新分享记录"
          className="desk-button"
          disabled={query.isFetching}
          onClick={() => void query.refetch()}
        >
          <RefreshCw size={14} />
        </button>
      </div>
      {query.isPending && <p>正在读取分享记录…</p>}
      {query.isError && (
        <button className="desk-button" onClick={() => void query.refetch()}>
          暂时无法读取，重试
        </button>
      )}
      {!query.data?.items.length && query.isSuccess && (
        <div className="grid justify-items-center gap-3 py-8 text-ink2">
          <History size={22} />
          你还没有分享过研究摘要
        </div>
      )}
      {query.isSuccess &&
        query.data.items.map((receipt) => (
          <article data-no-study key={receipt.id} className="space-y-2 rounded-xl bg-app/60 p-3.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className={receipt.revoked_at ? "text-ink2" : "text-optic"}>
                {receipt.revoked_at ? "已撤回" : "分享中"}
              </span>
              <time className="font-mono-num text-ink2">{checkTime(receipt.shared_at)}</time>
            </div>
            <p className="break-words leading-5 text-ink2">
              {receipt.scope === "members" ? "指定成员 · " + receipt.members.join("、") : "所有圈内成员"}
            </p>
            <h3 className="break-words text-sm font-semibold">{receipt.title}</h3>
            <p className="whitespace-pre-wrap break-words text-[13px] leading-6">{receipt.summary}</p>
            {receipt.revoked_at ? (
              <p className="text-ink2">
                撤回于 <time className="font-mono-num">{checkTime(receipt.revoked_at)}</time>
              </p>
            ) : (
              <button
                className="desk-button"
                disabled={busy}
                onClick={() => revoke(receipt.note_id, receipt.id)}
              >
                撤回分享
              </button>
            )}
          </article>
        ))}
    </div>
  );
}
