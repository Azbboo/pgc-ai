"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { CheckCheck } from "lucide-react";
import { normalizeFollowTargetKey, type useIntelFollows } from "@/hooks/useIntelFollows";
import type { IntelFollowItem, IntelFollowTargetType } from "@/lib/followApi";
import { useTerminalStore } from "@/stores/useTerminalStore";

type Category = "ALL" | IntelFollowTargetType;
type Target = Pick<IntelFollowItem, "target_type" | "target_name" | "target_key">;
const labels = { ALL: "全部", STOCK: "个股", SEAT: "游资席位", KOL: "实盘选手" };
const categories = Object.keys(labels) as Category[];
type FollowData = Pick<ReturnType<typeof useIntelFollows>,
  "events" | "follows" | "unreadCount" | "unreadByFollow" | "markRead" | "removeFollow" | "isLoading" | "isError" | "refetch">;

export function FollowsNotificationTab({ data }: { data: FollowData }) {
  const router = useRouter();
  const [view, setView] = useState<"feed" | "manage">("feed");
  const [category, setCategory] = useState<Category>("ALL");
  const [busy, setBusy] = useState(false);
  const matches = (row: Target) => category === "ALL" || row.target_type === category;
  const events = data.events.filter(matches);
  const follows = data.follows.filter(matches);
  const { markRead, removeFollow } = data;

  function inspect(target: Target) {
    const desk = useTerminalStore.getState();
    desk.closeNotificationDrawer();
    if (target.target_type === "KOL") router.push("/intel?tab=kol");
    else if (target.target_type === "SEAT") desk.openSeatDossier(target.target_name || target.target_key);
    else desk.openQuickView(normalizeFollowTargetKey("STOCK", target.target_key));
  }

  async function change(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    try {
      await action();
    } catch {
      useTerminalStore.getState().pushToast({ title: "关注状态未能更新，请重试", tone: "danger" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="space-y-3 text-xs text-ink2" aria-label="关注动态与管理">
      <div className="flex flex-wrap items-center justify-between gap-1 border-b border-hairline">
        <div className="flex gap-2" role="group" aria-label="关注视图">
          {([["feed", "最新动态", events.length], ["manage", "管理关注", follows.length]] as const)
            .map(([id, title, count]) => (
              <button key={id} aria-pressed={view === id} onClick={() => setView(id)}
                className={"h-9 border-b-2 font-semibold " + (view === id ? "border-optic text-ink1" : "border-transparent hover:text-ink1")}>
                {title} <span className="font-mono-num">({count})</span>
              </button>
            ))}
        </div>
        <button disabled={busy || !data.unreadCount} onClick={() => void change(() => markRead())}
          className="inline-flex h-8 items-center gap-1 text-[11px] text-optic hover:underline disabled:text-ink2">
          <CheckCheck size={13} />全部标为已读
        </button>
      </div>
      <div className="flex flex-wrap items-center gap-1" role="group" aria-label="关注类别">
        {categories.map((id) => (
          <button key={id} aria-pressed={category === id} onClick={() => setCategory(id)}
            className={"rounded-full border px-2.5 py-1 text-[11px] " + (category === id
              ? "border-optic/50 bg-[var(--control-selected)] font-semibold text-ink1" : "border-hairline hover:text-ink1")}>
            {labels[id]}
          </button>
        ))}
      </div>

      {data.isError && (
        <button className="desk-button" onClick={() => void data.refetch()}>暂时无法更新，点击重试</button>
      )}
      {data.isLoading ? <p role="status">正在读取关注记录…</p> : view === "feed" ? (
        <>
          <p className="text-[11px]">近 <span className="font-mono-num">7</span> 日动态</p>
          {!events.length && !data.isError && (
            <p className="bg-rail p-5 text-center leading-6">
              {data.follows.length ? "近期暂无这类动态" : "在市场情报或龙虎榜关注个股、席位和选手后，可在这里查看新动态。"}
            </p>
          )}
          {events.map((event) => (
            <article key={event.follow_id + "/" + event.event_id}
              className={"rounded-lg border p-3 " + (event.is_unread ? "border-optic/40 bg-optic/5" : "border-hairline")}>
              <button onClick={() => inspect(event)} className="block w-full text-left">
                <span className="flex items-center gap-2">
                  <span className="shrink-0 text-[10px]">{labels[event.target_type]}</span>
                  <strong className="truncate text-ink1">{event.target_name || event.target_key}</strong>
                  <time className="font-mono-num ml-auto shrink-0 text-[10px]">{event.event_time.slice(5, 16).replace("T", " ")}</time>
                </span>
                <span className="mt-1 block break-words leading-5 text-ink1">{event.title || event.summary}</span>
                {event.summary && event.title && event.summary !== event.title && (
                  <span className="mt-1 line-clamp-2 text-[11px] leading-5">{event.summary}</span>
                )}
              </button>
              <div className="flex flex-wrap items-center gap-2 text-[11px]">
                {event.symbol && event.target_type !== "STOCK" && (
                  <button className="font-mono-num mt-2 text-optic" onClick={() =>
                    inspect({ target_type: "STOCK", target_key: event.symbol, target_name: event.stock_name })}>
                    {event.stock_name || event.symbol} 详情
                  </button>
                )}
                {/^https?:\/\//i.test(event.source_url) && (
                  <a className="mt-2 hover:underline" href={event.source_url} target="_blank" rel="noopener noreferrer">原文</a>
                )}
                {event.is_unread && (
                  <button className="ml-auto mt-2 text-optic" disabled={busy}
                    title="将该关注的全部动态标为已读" onClick={() => void change(() => markRead(event.follow_id))}>标为已读</button>
                )}
              </div>
            </article>
          ))}
        </>
      ) : (
        <div className="divide-y divide-hairline">
          {!follows.length && !data.isError && <p className="p-5 text-center">暂无符合条件的关注对象</p>}
          {follows.map((item) => (
            <div key={item.follow_id} className="flex items-center gap-2 py-3">
              <button className="flex min-w-0 flex-1 items-center gap-2 text-left" onClick={() => inspect(item)}>
                <span className="shrink-0 rounded bg-subtle px-1.5 py-1 text-[10px]">{labels[item.target_type]}</span>
                <span className="min-w-0">
                  <strong className="block truncate text-ink1">{item.target_name || item.target_key}</strong>
                  {item.target_type === "STOCK" && <span className="font-mono-num text-[11px]">{item.target_key}</span>}
                </span>
              </button>
              {(data.unreadByFollow[item.follow_id] ?? item.unread_count ?? 0) > 0 && (
                <button className="text-[11px] text-optic" disabled={busy}
                  onClick={() => void change(() => markRead(item.follow_id))}>标为已读</button>
              )}
              <button className="desk-button" disabled={busy}
                onClick={() => void change(() => removeFollow(item.follow_id, item.target_name))}>取消关注</button>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
