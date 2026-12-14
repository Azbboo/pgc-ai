"use client";

import * as Dialog from "@/components/shared/ControlledDialog";
import Link from "next/link";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Bell, CheckCheck, Megaphone, Radar, Trash2, X } from "lucide-react";
import { AlertInbox } from "@/components/alerts/AlertInbox";
import { useAlertSummary } from "@/components/alerts/memberAlerts";
import tray from "@/components/alerts/Tray.module.css";
import { useTrackingCount } from "@/hooks/useTrackingAlerts";
import { useIntelFollows } from "@/hooks/useIntelFollows";
import { accountApi } from "@/lib/accountApi";
import { useAuthStore, useRealtimeTickStore, useTerminalStore } from "@/stores/useTerminalStore";

export function UnifiedNotificationDrawer() {
  const open = useTerminalStore((s) => s.notificationDrawerOpen);
  const requestedTab = useTerminalStore((s) => s.notificationDrawerTab);
  const setTab = useTerminalStore((s) => s.setNotificationDrawerTab);
  const close = useTerminalStore((s) => s.closeNotificationDrawer);
  const marketMode = useTerminalStore((s) => s.marketMode);
  const openFullWatch = useTerminalStore((s) => s.openFullWatch);
  const setActiveView = useTerminalStore((s) => s.setActiveView);
  const setUsRightTab = useTerminalStore((s) => s.setUsRightTab);
  const openQuickView = useTerminalStore((s) => s.openQuickView);
  const openSeatDossier = useTerminalStore((s) => s.openSeatDossier);
  const openGuestAuthGate = useTerminalStore((s) => s.openGuestAuthGate);

  const authUser = useAuthStore((s) => s.authUser);
  const accessToken = useAuthStore((s) => s.accessToken);
  const ruleAlerts = useRealtimeTickStore((s) => s.ruleAlerts);
  const usRuleAlerts = useRealtimeTickStore((s) => s.usRuleAlerts);
  const clearRuleAlerts = useRealtimeTickStore((s) => s.clearRuleAlerts);
  const clearUsRuleAlerts = useRealtimeTickStore((s) => s.clearUsRuleAlerts);

  const updates = useTrackingCount();
  const queryClient = useQueryClient();
  const isUs = marketMode === "US";
  const tab = isUs && requestedTab === "follows" ? "alerts" : requestedTab;
  const activeAlerts = isUs ? usRuleAlerts : ruleAlerts;
  const privacy = useTerminalStore((s) => s.privacyMode || s.hideResearch || s.hideSymbols);
  const hideFollows = useTerminalStore((s) => s.hideResearch || s.hideSymbols);
  const saved = !!authUser && !!accessToken && authUser.user_id !== "user-demo-trader";
  const personal = useAlertSummary(isUs ? "US" : "CN_A");
  const count = privacy
    ? 0
    : (saved ? (personal.data?.unread ?? activeAlerts.length) : activeAlerts.length) + (isUs ? 0 : updates);

  const { events: followEvents, unreadCount: followUnread, markRead: markFollowsRead } = useIntelFollows();

  const { data: annData } = useQuery({
    queryKey: ["announcements", "active", "all", authUser?.user_id ?? "guest"],
    queryFn: () => accountApi.getActiveAnnouncements(accessToken),
    enabled: Boolean(authUser && accessToken),
    staleTime: 60_000,
  });
  const announcements = annData?.items ?? [];
  const annUnread = annData?.unread_count ?? 0;

  const handleMarkAnnRead = async (id: string) => {
    if (!accessToken) return;
    try {
      await accountApi.markAnnouncementRead(accessToken, id);
      await queryClient.invalidateQueries({ queryKey: ["announcements"] });
    } catch {
      // ignore transient error
    }
  };

  return (
    <Dialog.Root open={open} onOpenChange={(next) => !next && close()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/50 backdrop-blur-[1px]" />
        <Dialog.Content
          aria-describedby={undefined}
          className={tray.tray + " glass-surface fixed z-50 flex flex-col text-ink1 outline-none"}
        >
          <div className={tray.header}>
            <div className="flex items-center gap-2">
              <Bell className="h-4 w-4 text-optic" />
              <Dialog.Title className="text-sm font-bold text-ink1">消息中心</Dialog.Title>
              <span className={tray.short + " rounded-full bg-subtle px-2 py-0.5 text-xs text-ink2"}>
                {isUs ? "美股" : "A股"}
              </span>
            </div>
            {tab === "alerts" && !privacy && (
              <>
                <button
                  type="button"
                  onClick={() => {
                    close();
                    if (isUs) {
                      setActiveView("us_options");
                      setUsRightTab("rules");
                      const desk = useTerminalStore.getState();
                      desk.prefillUsRuleSymbol(desk.usSelectedSymbol);
                    } else {
                      openFullWatch(undefined, { rightTab: "rules" });
                    }
                  }}
                  className={tray.manage}
                >
                  管理规则
                </button>
                {!saved && activeAlerts.length > 0 && (
                  <button
                    type="button"
                    onClick={() => (isUs ? clearUsRuleAlerts() : clearRuleAlerts())}
                    className="inline-flex items-center gap-0.5 text-ink2 hover:text-statusDanger"
                  >
                    <Trash2 className="h-3 w-3" />
                    清空
                  </button>
                )}
              </>
            )}
            <Dialog.Close asChild>
              <button
                type="button"
                aria-label="关闭消息中心"
                className={tab !== "alerts" || privacy ? "ml-auto" : undefined}
              >
                <X className="h-4 w-4" />
              </button>
            </Dialog.Close>
          </div>

          <div
            className={
              "mx-3 grid gap-1 rounded-2xl bg-rail/60 p-1 text-xs " + (isUs ? "grid-cols-2" : "grid-cols-3")
            }
          >
            {[
              { key: "alerts" as const, label: "盯盘提醒", count, Icon: Bell },
              { key: "follows" as const, label: "关注动态", count: followUnread, Icon: Radar },
              { key: "announcements" as const, label: "平台公告", count: annUnread, Icon: Megaphone },
            ]
              .filter((item) => !isUs || item.key !== "follows")
              .map((item) => {
                const active = tab === item.key;
                return (
                  <button
                    key={item.key}
                    type="button"
                    onClick={() => setTab(item.key)}
                    aria-pressed={active}
                    className={`flex min-h-8 items-center justify-center gap-1 rounded-xl px-1 font-semibold transition-colors ${
                      active ? "bg-panel text-optic shadow-sm" : "text-ink2 hover:text-ink1"
                    }`}
                  >
                    <item.Icon className="h-3.5 w-3.5 shrink-0 max-[400px]:hidden" />
                    <span>{item.label}</span>
                    {item.count > 0 && (
                      <span className="font-mono-num rounded-full bg-statusDanger px-1.5 text-[10px] font-bold text-white">
                        {item.count > 99 ? "99+" : item.count}
                      </span>
                    )}
                  </button>
                );
              })}
          </div>

          <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-3">
            {tab === "alerts" && privacy && (
              <p className="rounded-xl bg-subtle p-4 text-xs text-ink2">当前隐私偏好已隐藏个人提醒。</p>
            )}
            {tab === "alerts" && !privacy && (
              <div className="space-y-2.5">
                {saved ? (
                  <AlertInbox key={marketMode + authUser?.user_id} market={isUs ? "US" : "CN_A"} />
                ) : activeAlerts.length === 0 ? (
                  <div className="rounded-xl border border-dashed border-hairline bg-subtle/35 p-6 text-center text-xs text-ink2">
                    <p className="font-medium text-ink1">暂无触发中的盯盘告警</p>
                    <p className="mt-1 text-[11px]">
                      在看盘右栏「盯盘规则」配置到价、止损或放量条件后，收到有效行情并触发后会显示在这里。
                    </p>
                  </div>
                ) : (
                  activeAlerts.map((a, idx) => {
                    const sym = "symbol" in a ? a.symbol : "";
                    const title = "name" in a ? a.name || sym : sym;
                    const msg = "message" in a ? a.message : "";
                    const ts = "ts" in a ? a.ts : "";
                    return (
                      <button
                        key={`${sym}-${idx}`}
                        type="button"
                        onClick={() => {
                          close();
                          if (isUs) {
                            setActiveView("us_options");
                            setUsRightTab("rules");
                          } else if (sym) {
                            openFullWatch(sym, { rightTab: "rules" });
                          }
                        }}
                        className="w-full rounded-lg border border-gold/35 bg-gold/5 p-3 text-left transition-colors hover:border-gold/60"
                      >
                        <div className="flex items-center justify-between gap-2 text-xs font-bold text-ink1">
                          <span>{title}</span>
                          <span className="font-mono-num text-[10px] font-normal text-ink2">{ts}</span>
                        </div>
                        <p className="mt-1 text-[11.5px] leading-relaxed text-ink2">{msg}</p>
                      </button>
                    );
                  })
                )}
              </div>
            )}

            {tab === "follows" && hideFollows && (
              <p className="p-4 text-xs text-ink2">当前隐私偏好已隐藏关注动态。</p>
            )}
            {tab === "follows" && !hideFollows && (
              <div className="space-y-2.5">
                {!authUser ? (
                  <div className="rounded-xl border border-dashed border-hairline bg-subtle/35 p-6 text-center text-xs text-ink2">
                    <p className="font-medium text-ink1">登录后可追踪个股、游资席位与实盘选手</p>
                    <button
                      type="button"
                      onClick={() => {
                        close();
                        openGuestAuthGate("登录后即可接收你关注的个股、龙虎榜游资与选手动态提醒");
                      }}
                      className="mt-3 inline-flex items-center gap-1 rounded-[5px] bg-optic px-3 py-1.5 text-xs font-bold text-[var(--control-ink)]"
                    >
                      立即登录
                      <ArrowRight className="h-3.5 w-3.5" />
                    </button>
                  </div>
                ) : (
                  <>
                    <div className="flex items-center justify-between text-[11px] text-ink2">
                      <span>近 7 日关注动态（{followEvents.length} 条）</span>
                      {followUnread > 0 && (
                        <button
                          type="button"
                          onClick={() => void markFollowsRead()}
                          className="inline-flex items-center gap-1 text-optic hover:underline"
                        >
                          <CheckCheck className="h-3.5 w-3.5" />
                          全部标为已读
                        </button>
                      )}
                    </div>
                    {followEvents.length === 0 ? (
                      <div className="rounded-xl border border-dashed border-hairline bg-subtle/35 p-6 text-center text-xs text-ink2">
                        <p className="font-medium text-ink1">暂无关注对象的新动态</p>
                        <p className="mt-1 text-[11px]">
                          在情报作战室或龙虎榜点击「关注」后，新点评与上榜动态会自动汇总于此。
                        </p>
                      </div>
                    ) : (
                      followEvents.slice(0, 30).map((ev) => (
                        <button
                          key={ev.event_id}
                          type="button"
                          onClick={() => {
                            close();
                            if (ev.symbol) {
                              openQuickView(ev.symbol);
                            } else if (ev.target_type === "SEAT" && ev.target_name) {
                              openSeatDossier(ev.target_name);
                            }
                          }}
                          className={`w-full rounded-lg border p-2.5 text-left transition-colors hover:border-optic/50 ${
                            ev.is_unread ? "border-optic/40 bg-optic/5" : "border-hairline bg-subtle/40"
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2 text-[11px]">
                            <span className="font-semibold text-ink1">{ev.target_name}</span>
                            <span className="font-mono-num text-[10px] text-ink2">
                              {ev.event_time?.slice(5, 16) || ""}
                            </span>
                          </div>
                          <p className="mt-1 line-clamp-2 text-[11.5px] leading-relaxed text-ink2">
                            {ev.title || ev.summary}
                          </p>
                        </button>
                      ))
                    )}
                  </>
                )}
              </div>
            )}

            {tab === "announcements" && (
              <div className="space-y-2.5">
                {!authUser ? (
                  <div className="rounded-xl border border-dashed border-hairline bg-subtle/35 p-6 text-center text-xs text-ink2">
                    <p className="font-medium text-ink1">登录后查看账号专属通知与系统更新公告</p>
                  </div>
                ) : announcements.length === 0 ? (
                  <div className="rounded-xl border border-dashed border-hairline bg-subtle/35 p-6 text-center text-xs text-ink2">
                    暂无最新平台公告
                  </div>
                ) : (
                  <>
                    {announcements.map((ann) => (
                      <div
                        key={ann.announcement_id}
                        className={`rounded-lg border p-3 text-xs ${
                          ann.is_read ? "border-hairline bg-subtle/35" : "border-optic/40 bg-optic/5"
                        }`}
                      >
                        <div className="flex items-start justify-between gap-2">
                          <span className="font-bold text-ink1">{ann.title}</span>
                          {!ann.is_read && (
                            <button
                              type="button"
                              onClick={() => void handleMarkAnnRead(ann.announcement_id)}
                              className="shrink-0 text-[10.5px] text-optic hover:underline"
                            >
                              标为已读
                            </button>
                          )}
                        </div>
                        <p className="mt-1 text-[11.5px] leading-relaxed text-ink2">{ann.content}</p>
                      </div>
                    ))}
                    <Link
                      href="/account?tab=notifications"
                      onClick={close}
                      className="inline-flex items-center gap-1 pt-1 text-xs font-semibold text-optic hover:underline"
                    >
                      <span>查看全部历史公告</span>
                      <ArrowRight className="h-3.5 w-3.5" />
                    </Link>
                  </>
                )}
              </div>
            )}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
