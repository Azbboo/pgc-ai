"use client";

import { useMemo, useState } from "react";
import * as Dialog from "@/components/shared/ControlledDialog";
import {
  Award,
  BellRing,
  CheckCheck,
  ExternalLink,
  Flame,
  LineChart,
  Trash2,
  TrendingUp,
  UserCheck,
  X,
} from "lucide-react";
import { useIntelFollows } from "@/hooks/useIntelFollows";
import type { IntelFollowTargetType } from "@/lib/followApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import { formatShortReviewTime } from "@/components/kol/kolFeedHelpers";

interface IntelFollowsDrawerProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onInspectKolAuthor?: (authorId: string) => void;
}

type DrawerTab = "feed" | "manage";
type TypeFilter = "ALL" | IntelFollowTargetType;

function targetBadge(tt: IntelFollowTargetType) {
  if (tt === "STOCK") return { label: "个股", cls: "border-optic/45 bg-optic/15 text-optic" };
  if (tt === "SEAT") return { label: "游资席位", cls: "border-gold/45 bg-gold/15 text-gold" };
  return { label: "实盘选手", cls: "border-up/45 bg-up/15 text-up" };
}

function eventKindLabel(kind: string) {
  if (kind === "LHB_SEAT") return { label: "龙虎榜", cls: "bg-gold/15 text-gold" };
  if (kind === "CATALYST_NEWS") return { label: "快讯研报", cls: "bg-up/15 text-up" };
  return { label: "实盘点评", cls: "bg-optic/15 text-optic" };
}

function safeHttpUrl(url: string): string | null {
  const clean = String(url || "").trim();
  return clean.startsWith("https://") || clean.startsWith("http://") ? clean : null;
}

export function IntelFollowsDrawer({
  open,
  onOpenChange,
  onInspectKolAuthor,
}: IntelFollowsDrawerProps) {
  const authUser = useAuthStore((s) => s.authUser);
  const openQuickView = useTerminalStore((s) => s.openQuickView);
  const openSeatDossier = useTerminalStore((s) => s.openSeatDossier);
  const redirectToLogin = useAuthRedirect();

  const {
    follows,
    events,
    unreadCount,
    isLoading,
    markRead,
    removeFollow,
  } = useIntelFollows();

  const [tab, setTab] = useState<DrawerTab>("feed");
  const [typeFilter, setTypeFilter] = useState<TypeFilter>("ALL");

  const filteredEvents = useMemo(
    () =>
      typeFilter === "ALL" ? events : events.filter((ev) => ev.target_type === typeFilter),
    [events, typeFilter]
  );

  const filteredFollows = useMemo(
    () =>
      typeFilter === "ALL" ? follows : follows.filter((f) => f.target_type === typeFilter),
    [follows, typeFilter]
  );

  const stockQueue = useMemo(
    () => ({
      title: "我的关注动态个股",
      items: filteredEvents
        .filter((e) => e.symbol)
        .map((e) => ({
          symbol: e.symbol,
          name: e.stock_name || e.symbol,
          tag: e.source || undefined,
        })),
    }),
    [filteredEvents]
  );

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/55 backdrop-blur-sm" />
        <Dialog.Content
          aria-describedby={undefined}
          className="glass-surface pgc-pop-in fixed right-0 top-0 z-50 flex h-full w-[min(520px,95vw)] flex-col overflow-hidden border-l border-line-strong shadow-2xl outline-none"
        >
          {/* Header */}
          <div className="flex shrink-0 items-center justify-between gap-2 border-b border-hairline bg-panel px-4 py-3">
            <div className="flex items-center gap-2">
              <span className="flex h-7 w-7 items-center justify-center rounded-lg border border-gold/40 bg-gold/15 text-gold">
                <BellRing className="h-4 w-4" />
              </span>
              <div>
                <Dialog.Title className="text-sm font-extrabold text-ink1">
                  我的关注与动态提醒
                </Dialog.Title>
                <p className="text-[10.5px] text-ink2">
                  已关注 {follows.length} 项 · 未读新动态 {unreadCount} 条
                </p>
              </div>
            </div>

            <div className="flex items-center gap-1.5">
              {authUser && unreadCount > 0 && (
                <button
                  type="button"
                  onClick={() => void markRead(null)}
                  className="inline-flex items-center gap-1 rounded-md border border-optic/45 bg-optic/10 px-2.5 py-1 text-[11px] font-semibold text-optic hover:bg-optic hover:text-[var(--control-ink)]"
                >
                  <CheckCheck className="h-3.5 w-3.5" />
                  全部已读
                </button>
              )}
              <Dialog.Close
                aria-label="关闭关注抽屉"
                className="rounded-md border border-hairline p-1.5 text-ink2 hover:bg-subtle hover:text-ink1"
              >
                <X className="h-4 w-4" />
              </Dialog.Close>
            </div>
          </div>

          {!authUser ? (
            <div className="flex flex-1 flex-col items-center justify-center gap-3 p-6 text-center">
              <BellRing className="h-8 w-8 text-gold" />
              <div className="text-sm font-bold text-ink1">登录后即可开启关注提醒</div>
              <p className="max-w-xs text-xs leading-relaxed text-ink2">
                关注自选标的、热门龙虎榜游资席位或高胜率实盘选手后，系统每分钟自动同步新点评、新快讯与新上榜流水并弹窗提醒。
              </p>
              <button
                type="button"
                onClick={() => {
                  onOpenChange(false);
                  redirectToLogin("登录后可关注个股、游资席位与实盘选手");
                }}
                className="rounded-[5px] bg-optic px-4 py-2 text-xs font-bold text-[var(--control-ink)] hover:opacity-90"
              >
                立即登录
              </button>
            </div>
          ) : (
            <>
              {/* Tabs & Type Filter */}
              <div className="flex shrink-0 flex-wrap items-center justify-between gap-2 border-b border-hairline bg-panel/70 px-4 py-2 text-xs">
                <div className="flex items-center gap-1 rounded-lg border border-hairline bg-subtle p-0.5 text-[11px]">
                  <button
                    type="button"
                    onClick={() => setTab("feed")}
                    className={`rounded-md px-2.5 py-1 font-semibold transition-colors ${
                      tab === "feed" ? "bg-panel text-optic" : "text-ink2 hover:text-ink1"
                    }`}
                  >
                    最新动态 {unreadCount > 0 ? `(${unreadCount})` : ""}
                  </button>
                  <button
                    type="button"
                    onClick={() => setTab("manage")}
                    className={`rounded-md px-2.5 py-1 font-semibold transition-colors ${
                      tab === "manage" ? "bg-panel text-gold" : "text-ink2 hover:text-ink1"
                    }`}
                  >
                    关注清单 ({follows.length})
                  </button>
                </div>

                <div className="flex items-center gap-1 text-[10.5px]">
                  {(
                    [
                      { id: "ALL", label: "全部" },
                      { id: "STOCK", label: "个股" },
                      { id: "SEAT", label: "席位" },
                      { id: "KOL", label: "选手" },
                    ] as const
                  ).map((f) => (
                    <button
                      key={f.id}
                      type="button"
                      onClick={() => setTypeFilter(f.id)}
                      className={`rounded border px-2 py-0.5 font-medium transition-colors ${
                        typeFilter === f.id
                          ? "border-optic/55 bg-optic/15 text-optic"
                          : "border-hairline bg-subtle text-ink2 hover:text-ink1"
                      }`}
                    >
                      {f.label}
                    </button>
                  ))}
                </div>
              </div>

              {/* Body */}
              <div className="min-h-0 flex-1 overflow-y-auto p-3.5">
                {isLoading ? (
                  <div className="py-12 text-center text-xs text-ink2">
                    正在同步关注对象最新动态...
                  </div>
                ) : tab === "feed" ? (
                  filteredEvents.length === 0 ? (
                    <div className="space-y-2 rounded-xl border border-hairline bg-panel p-6 text-center text-xs text-ink2">
                      <Flame className="mx-auto h-6 w-6 text-gold/80" />
                      <div className="font-semibold text-ink1">
                        {follows.length === 0 ? "暂未关注任何对象" : "近 7 日暂无新动态"}
                      </div>
                      <p>
                        在情报页的个股卡、龙虎榜游资榜单或实盘选手档案中点击「关注」，有新消息会第一时间汇总到这里。
                      </p>
                    </div>
                  ) : (
                    <div className="space-y-2.5">
                      {filteredEvents.map((ev) => {
                        const tb = targetBadge(ev.target_type);
                        const kb = eventKindLabel(ev.event_kind);
                        const extUrl = safeHttpUrl(ev.source_url);
                        return (
                          <article
                            key={`${ev.follow_id}-${ev.event_id}`}
                            className={`space-y-1.5 rounded-xl border p-3 transition-colors ${
                              ev.is_unread
                                ? "border-gold/55 bg-gold/8"
                                : "border-hairline bg-panel/80"
                            }`}
                          >
                            <div className="flex items-center justify-between gap-2">
                              <div className="flex flex-wrap items-center gap-1.5">
                                {ev.is_unread && (
                                  <span className="h-2 w-2 rounded-full bg-up" title="未读新动态" />
                                )}
                                <span
                                  className={`rounded border px-1.5 py-0.5 text-[9.5px] font-bold ${tb.cls}`}
                                >
                                  {tb.label} · {ev.target_name}
                                </span>
                                <span
                                  className={`rounded px-1.5 py-0.5 text-[9.5px] font-semibold ${kb.cls}`}
                                >
                                  {kb.label}
                                </span>
                              </div>
                              <span className="font-mono-num shrink-0 text-[10.5px] text-ink2">
                                {formatShortReviewTime(ev.event_time, ev.event_time.slice(0, 10))}
                              </span>
                            </div>

                            <h4 className="text-xs font-bold leading-snug text-ink1">{ev.title}</h4>
                            {ev.summary && (
                              <p className="line-clamp-3 text-[11px] leading-relaxed text-ink2">
                                {ev.summary}
                              </p>
                            )}

                            <div className="flex flex-wrap items-center justify-between gap-2 border-t border-hairline/60 pt-1.5 text-[10.5px]">
                              <div className="flex items-center gap-2">
                                {ev.symbol && (
                                  <button
                                    type="button"
                                    onClick={() => openQuickView(ev.symbol, stockQueue)}
                                    className="inline-flex items-center gap-1 rounded border border-optic/45 bg-optic/10 px-2 py-0.5 font-semibold text-optic hover:bg-optic hover:text-[var(--control-ink)]"
                                  >
                                    <LineChart className="h-3 w-3" />
                                    {ev.stock_name || ev.symbol} 详情
                                  </button>
                                )}
                                {ev.target_type === "SEAT" && (
                                  <button
                                    type="button"
                                    onClick={() => openSeatDossier(ev.target_name)}
                                    className="inline-flex items-center gap-1 rounded border border-gold/45 bg-gold/10 px-2 py-0.5 font-semibold text-gold hover:bg-gold/20"
                                  >
                                    <Award className="h-3 w-3" />
                                    席位档案
                                  </button>
                                )}
                                {extUrl && (
                                  <a
                                    href={extUrl}
                                    target="_blank"
                                    rel="noopener noreferrer"
                                    className="inline-flex items-center gap-0.5 text-ink2 hover:text-optic"
                                  >
                                    原文
                                    <ExternalLink className="h-2.5 w-2.5" />
                                  </a>
                                )}
                              </div>

                              {ev.is_unread && (
                                <button
                                  type="button"
                                  onClick={() => void markRead(ev.follow_id)}
                                  className="text-ink2 hover:text-optic"
                                >
                                  标为已读
                                </button>
                              )}
                            </div>
                          </article>
                        );
                      })}
                    </div>
                  )
                ) : filteredFollows.length === 0 ? (
                  <div className="py-12 text-center text-xs text-ink2">
                    当前分类下暂无关注对象
                  </div>
                ) : (
                  <div className="space-y-2">
                    {filteredFollows.map((f) => {
                      const tb = targetBadge(f.target_type);
                      const Icon =
                        f.target_type === "STOCK"
                          ? TrendingUp
                          : f.target_type === "SEAT"
                          ? Award
                          : UserCheck;
                      return (
                        <div
                          key={f.follow_id}
                          className="flex items-center justify-between gap-2 rounded-xl border border-hairline bg-panel px-3 py-2.5"
                        >
                          <div className="min-w-0 space-y-1">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <Icon className="h-3.5 w-3.5 shrink-0 text-gold" />
                              <button
                                type="button"
                                onClick={() => {
                                  if (f.target_type === "STOCK") {
                                    openQuickView(f.target_key);
                                  } else if (f.target_type === "SEAT") {
                                    openSeatDossier(f.target_name || f.target_key);
                                  } else if (onInspectKolAuthor) {
                                    onInspectKolAuthor(f.target_key);
                                    onOpenChange(false);
                                  }
                                }}
                                className="truncate text-xs font-bold text-ink1 hover:text-optic hover:underline"
                              >
                                {f.target_name}
                              </button>
                              <span
                                className={`rounded border px-1.5 py-0.5 text-[9.5px] font-bold ${tb.cls}`}
                              >
                                {tb.label}
                              </span>
                              {(f.unread_count ?? 0) > 0 && (
                                <span className="font-mono-num rounded-full bg-up px-1.5 py-0.5 text-[9.5px] font-bold text-white">
                                  {f.unread_count} 新
                                </span>
                              )}
                            </div>
                            <div className="font-mono-num text-[10px] text-ink2">
                              标识：{f.target_key} · 关注于 {f.created_at.slice(0, 10)}
                            </div>
                          </div>

                          <div className="flex shrink-0 items-center gap-1.5">
                            {(f.unread_count ?? 0) > 0 && (
                              <button
                                type="button"
                                onClick={() => void markRead(f.follow_id)}
                                className="rounded border border-hairline bg-subtle px-2 py-1 text-[10.5px] text-ink1 hover:border-optic"
                              >
                                已读
                              </button>
                            )}
                            <button
                              type="button"
                              onClick={() => void removeFollow(f.follow_id, f.target_name)}
                              title="取消关注"
                              className="rounded border border-hairline bg-subtle p-1.5 text-ink2 hover:border-down/60 hover:text-down"
                            >
                              <Trash2 className="h-3.5 w-3.5" />
                            </button>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            </>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
