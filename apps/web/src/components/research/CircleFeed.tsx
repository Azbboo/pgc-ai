"use client";

import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ChevronLeft, ChevronRight, RefreshCw, ShieldCheck } from "lucide-react";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { researchNotesApi } from "@/lib/researchNotesApi";
import { checkTime } from "./notebookModel";

const tabs = { all: "全部", direct: "指定给我", circle: "全圈可见" };
type Audience = keyof typeof tabs;

function FeedPage({
  owner,
  token,
  mine,
  audience,
  choose,
  page,
  turn,
}: {
  owner: string;
  token: string;
  mine: () => void;
  audience: Audience;
  choose: (tab: Audience) => void;
  page: number;
  turn: (n: number) => void;
}) {
  const query = useQuery({
    queryKey: ["user", owner, "summary-feed", audience, page],
    queryFn: ({ signal }) => researchNotesApi.feed(token, audience, page, signal),
    retry: false,
    gcTime: 0,
    refetchOnMount: "always",
    refetchOnWindowFocus: "always",
    refetchInterval: 15000,
  });
  const data = query.isSuccess && query.isFetchedAfterMount ? query.data : null;
  return (
    <>
      <div className="mb-3 flex flex-wrap items-center gap-1" role="group" aria-label="筛选分享范围">
        {(Object.keys(tabs) as Audience[]).map((key) => (
          <button
            key={key}
            className="desk-button"
            aria-pressed={audience === key}
            onClick={() => {
              turn(0);
              choose(key);
            }}
          >
            {tabs[key]}
          </button>
        ))}
        <button
          aria-label="刷新圈内动态"
          className="desk-button ml-auto"
          disabled={query.isFetching}
          onClick={() => void query.refetch()}
        >
          <RefreshCw size={14} className={query.isFetching ? "animate-spin" : ""} />
        </button>
      </div>
      {query.isError ? (
        <p role="alert" className="text-gold">
          暂时无法核对可见范围，已隐藏摘要。请刷新重试。
        </p>
      ) : !data ? (
        <p role="status" className="text-ink2">
          正在核对分享范围…
        </p>
      ) : (
        <>
          {!data.items.length && (
            <div className="flex flex-col items-center gap-2 py-12 text-ink2">
              <ShieldCheck size={24} />
              <p>
                {page
                  ? "这一页的内容已变化，请返回上一页。"
                  : audience === "direct"
                    ? "暂时没有指定给你的摘要。"
                    : "这里还没有可见的摘要。"}
              </p>
              <p>成员只分享另写的副本，原笔记保持私密。</p>
            </div>
          )}
          {data.items.map((item) => (
            <article data-no-study className="mb-3 space-y-2 rounded-2xl bg-subtle p-4" key={item.id}>
              <div className="flex flex-wrap items-center justify-between gap-2 text-ink2">
                <span className={item.direct ? "text-optic" : ""}>
                  {item.mine ? "我分享的 · " : ""}
                  {item.direct ? "指定成员" : "全圈可见"}
                </span>
                <time className="font-mono-num">{checkTime(item.shared_at)}</time>
              </div>
              <h3 className="break-words text-sm font-semibold">{item.title}</h3>
              <p className="whitespace-pre-wrap break-words text-[13px] leading-6">{item.summary}</p>
              {item.mine && (
                <button className="desk-button" onClick={mine}>
                  核对范围与撤回
                </button>
              )}
            </article>
          ))}
          {(page > 0 || data.more) && (
            <div className="flex items-center justify-between gap-2">
              <button className="desk-button" disabled={!page} onClick={() => turn(page - 1)}>
                <ChevronLeft size={13} />
                上一页
              </button>
              <span className="font-mono-num text-ink2">第 {page + 1} 页</span>
              <button className="desk-button" disabled={!data.more} onClick={() => turn(page + 1)}>
                下一页
                <ChevronRight size={13} />
              </button>
            </div>
          )}
        </>
      )}
    </>
  );
}

export function CircleFeed({ mine }: { mine: () => void }) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideIdentity || s.hideSymbols || s.hideResearch);
  const [audience, setAudience] = useState<Audience>("all");
  const [page, setPage] = useState(0);
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const change = () => setVisible(!document.hidden && navigator.onLine);
    const clear = () => setVisible(false);
    change();
    document.addEventListener("visibilitychange", change);
    window.addEventListener("pageshow", change);
    window.addEventListener("pagehide", clear);
    window.addEventListener("offline", clear);
    window.addEventListener("online", change);
    return () => {
      document.removeEventListener("visibilitychange", change);
      window.removeEventListener("pageshow", change);
      window.removeEventListener("pagehide", clear);
      window.removeEventListener("offline", clear);
      window.removeEventListener("online", change);
    };
  }, []);
  if (!owner || !token || hidden) return <p className="text-ink2">隐私遮挡已开启，暂不显示圈内动态。</p>;
  if (!visible) return <p className="text-ink2">返回页面并联网后会重新确认可见范围。</p>;
  return (
    <FeedPage
      key={owner}
      owner={owner}
      token={token}
      mine={mine}
      audience={audience}
      choose={setAudience}
      page={page}
      turn={setPage}
    />
  );
}
