"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { ApiAccountMembershipResponse } from "@pgc-ai/api-contract";
import { AlertTriangle, Bell, Check, Crown, Loader2, Megaphone } from "lucide-react";
import { accountApi } from "@/lib/accountApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

function fmtDateTime(raw: string | null | undefined): string {
  if (!raw) return "--";
  const d = new Date(raw);
  if (Number.isNaN(d.getTime())) return String(raw).slice(0, 16);
  return d.toLocaleString("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  });
}

export function NotificationsTab({
  membership,
  onGoMembership,
}: {
  membership: ApiAccountMembershipResponse | undefined;
  onGoMembership: () => void;
}) {
  const queryClient = useQueryClient();
  const accessToken = useAuthStore((s) => s.accessToken);
  const authUserId = useAuthStore((s) => s.authUser?.user_id ?? "guest");
  const pushToast = useTerminalStore((s) => s.pushToast);

  const { data, isLoading } = useQuery({
    queryKey: ["announcements", "active", "all", authUserId],
    queryFn: () => accountApi.getActiveAnnouncements(accessToken),
    enabled: Boolean(accessToken),
  });

  const items = data?.items ?? data?.announcements ?? [];
  const unreadCount = data?.unread_count ?? items.filter((i) => !i.is_read).length;

  const handleMarkRead = async (announcementId: string) => {
    if (!accessToken) return;
    try {
      await accountApi.markAnnouncementRead(accessToken, announcementId);
      await queryClient.invalidateQueries({ queryKey: ["announcements", "active"] });
      pushToast({ title: "已标记为已读", tone: "info" });
    } catch (err) {
      pushToast({
        title: "标记失败",
        description: err instanceof Error ? err.message : "请稍后重试",
        tone: "danger",
      });
    }
  };

  return (
    <div className="space-y-4">
      {membership?.is_expiring_soon && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-subtle border border-gold/50 bg-gold/10 px-4 py-3 text-xs">
          <div className="flex items-start gap-2.5">
            <Crown className="mt-0.5 h-4 w-4 shrink-0 text-gold" />
            <div>
              <div className="font-bold text-gold">会员权益即将到期提醒</div>
              <div className="mt-0.5 text-ink1">
                您的「{membership.plan_name}」将于{" "}
                <span className="font-mono-num font-semibold">
                  {fmtDateTime(membership.expires_at)}
                </span>{" "}
                到期，请及时续期以免影响盯盘规则与AI调用额度。
              </div>
            </div>
          </div>
          <button
            type="button"
            onClick={onGoMembership}
            className="rounded-subtle bg-gold px-3 py-1.5 font-bold text-[var(--gold-ink)] hover:brightness-105"
          >
            前往续费/兑换
          </button>
        </div>
      )}

      <section className="panel-card p-4">
        <div className="mb-3 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <Bell className="h-4 w-4 text-optic" />
            <h3 className="text-sm font-bold text-ink1">平台公告与站内通知</h3>
          </div>
          <span className="font-mono-num text-xs text-ink2">
            未读 <b className={unreadCount > 0 ? "text-up" : "text-ink1"}>{unreadCount}</b> 条
          </span>
        </div>

        {isLoading ? (
          <div className="flex items-center justify-center gap-2 py-12 text-xs text-ink2">
            <Loader2 className="h-4 w-4 animate-spin text-optic" />
            正在读取通知列表...
          </div>
        ) : items.length === 0 ? (
          <div className="rounded-subtle border border-dashed border-hairline bg-subtle/40 py-10 text-center text-xs text-ink2">
            当前暂无有效站内通知
          </div>
        ) : (
          <div className="space-y-2.5">
            {items.map((item) => {
              const sev = item.severity || "INFO";
              const sevBadge =
                sev === "IMPORTANT"
                  ? "bg-up/15 text-up"
                  : sev === "WARN"
                  ? "bg-gold/15 text-gold"
                  : "bg-optic/15 text-optic";
              const sevText = sev === "IMPORTANT" ? "重要通知" : sev === "WARN" ? "预警提示" : "系统公告";

              return (
                <div
                  key={item.announcement_id}
                  className={`rounded-subtle border p-3.5 transition-colors ${
                    item.is_read
                      ? "border-hairline bg-subtle/40"
                      : "border-optic/45 bg-panel shadow-sm"
                  }`}
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="flex flex-wrap items-center gap-2">
                      {sev === "IMPORTANT" ? (
                        <AlertTriangle className="h-3.5 w-3.5 text-up" />
                      ) : (
                        <Megaphone className="h-3.5 w-3.5 text-optic" />
                      )}
                      <span className={`rounded-subtle px-1.5 py-0.5 text-[10px] font-bold ${sevBadge}`}>
                        {sevText}
                      </span>
                      <span className="rounded-subtle bg-subtle px-1.5 py-0.5 text-[10px] text-ink2">
                        {item.kind === "BANNER" ? "顶栏公告" : "站内通知"}
                      </span>
                      <span className="text-xs font-bold text-ink1">{item.title}</span>
                      {!item.is_read && (
                        <span className="rounded-full bg-up px-1.5 py-0.5 text-[11px] font-bold text-white">
                          未读
                        </span>
                      )}
                    </div>

                    {!item.is_read ? (
                      <button
                        type="button"
                        onClick={() => void handleMarkRead(item.announcement_id)}
                        className="inline-flex items-center gap-1 rounded-subtle border border-optic/50 bg-optic/10 px-2.5 py-1 text-[11px] font-semibold text-optic hover:bg-optic hover:text-[var(--control-ink)]"
                      >
                        <Check className="h-3 w-3" />
                        标记已读
                      </button>
                    ) : (
                      <span className="text-[11px] text-ink2">已读</span>
                    )}
                  </div>

                  <p className="mt-2 whitespace-pre-line text-xs leading-relaxed text-ink1">
                    {item.content}
                  </p>
                  <div className="font-mono-num mt-2 text-[11px] text-ink2">
                    发布时间：{fmtDateTime(item.created_at)}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </section>
    </div>
  );
}
