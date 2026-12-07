"use client";

import Link from "next/link";
import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Bell, Info, Megaphone, X } from "lucide-react";
import { accountApi } from "@/lib/accountApi";
import { useAuthStore } from "@/stores/useTerminalStore";

const SEVERITY_RANK: Record<string, number> = {
  IMPORTANT: 3,
  WARN: 2,
  INFO: 1,
};

export function AnnouncementBanner() {
  const queryClient = useQueryClient();
  const accessToken = useAuthStore((s) => s.accessToken);
  const authUserId = useAuthStore((s) => s.authUser?.user_id ?? "guest");
  const [guestDismissedIds, setGuestDismissedIds] = useState<string[]>([]);

  const { data } = useQuery({
    queryKey: ["announcements", "active", "banner", authUserId],
    queryFn: () => accountApi.getActiveAnnouncements(accessToken, "BANNER"),
    staleTime: 60_000,
  });

  const items = data?.items ?? data?.announcements ?? [];
  const unreadBanners = items
    .filter((item) => !item.is_read && !guestDismissedIds.includes(item.announcement_id))
    .sort((a, b) => {
      const rankDiff =
        (SEVERITY_RANK[b.severity || "INFO"] ?? 1) - (SEVERITY_RANK[a.severity || "INFO"] ?? 1);
      if (rankDiff !== 0) return rankDiff;
      return String(b.created_at || "").localeCompare(String(a.created_at || ""));
    });

  const activeBanner = unreadBanners[0];
  if (!activeBanner) return null;

  const severity = activeBanner.severity || "INFO";
  const toneClass =
    severity === "IMPORTANT"
      ? "border-up/40 bg-up/10 text-ink1"
      : severity === "WARN"
      ? "border-gold/40 bg-gold/10 text-ink1"
      : "border-optic/35 bg-optic/10 text-ink1";

  const Icon = severity === "IMPORTANT" ? AlertTriangle : severity === "WARN" ? Bell : Megaphone;
  const iconClass =
    severity === "IMPORTANT" ? "text-up" : severity === "WARN" ? "text-gold" : "text-optic";

  const handleDismiss = async () => {
    setGuestDismissedIds((prev) =>
      prev.includes(activeBanner.announcement_id) ? prev : [...prev, activeBanner.announcement_id]
    );
    if (accessToken) {
      try {
        await accountApi.markAnnouncementRead(accessToken, activeBanner.announcement_id);
        await queryClient.invalidateQueries({ queryKey: ["announcements", "active"] });
      } catch {
        // Keep local dismissal even if network fails
      }
    }
  };

  return (
    <div
      role="status"
      className={`flex shrink-0 items-center justify-between gap-3 border-b px-3 py-1.5 text-xs ${toneClass}`}
    >
      <div className="flex min-w-0 items-center gap-2">
        <Icon className={`h-3.5 w-3.5 shrink-0 ${iconClass}`} />
        <span className="shrink-0 font-semibold">{activeBanner.title}</span>
        <span className="truncate text-[11.5px] text-ink2">{activeBanner.content}</span>
      </div>

      <div className="flex shrink-0 items-center gap-2">
        {accessToken && (
          <Link
            href="/account?tab=notifications"
            className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px] font-medium text-optic hover:bg-panel/60"
          >
            <Info className="h-3 w-3" />
            查看全部
          </Link>
        )}
        <button
          type="button"
          onClick={() => void handleDismiss()}
          aria-label="关闭公告横幅"
          className="inline-flex items-center gap-1 rounded border border-hairline bg-panel/70 px-2 py-0.5 text-[11px] text-ink2 transition-colors hover:text-ink1"
        >
          <span>知道了</span>
          <X className="h-3 w-3" />
        </button>
      </div>
    </div>
  );
}
