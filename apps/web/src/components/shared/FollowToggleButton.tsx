"use client";

import { BellPlus, BellRing } from "lucide-react";
import { normalizeFollowTargetKey, useIntelFollows } from "@/hooks/useIntelFollows";
import type { IntelFollowTargetType } from "@/lib/followApi";

interface FollowToggleButtonProps {
  targetType: IntelFollowTargetType;
  targetKey: string;
  targetName?: string;
  size?: "xs" | "sm";
  stopPropagation?: boolean;
  className?: string;
  followedLabel?: string;
  unfollowedLabel?: string;
}

export function FollowToggleButton({
  targetType,
  targetKey,
  targetName,
  size = "xs",
  stopPropagation = false,
  className = "",
  followedLabel = "已关注",
  unfollowedLabel = "关注",
}: FollowToggleButtonProps) {
  const { isFollowed, toggleFollow, mutatingKey } = useIntelFollows();
  const normKey = normalizeFollowTargetKey(targetType, targetKey);
  if (!normKey) return null;

  const followed = isFollowed(targetType, normKey);
  const busy = mutatingKey === `${targetType}:${normKey}`;
  const padCls = size === "sm" ? "px-2.5 py-1.5 text-xs" : "px-2 py-1 text-[11px]";
  const iconCls = size === "sm" ? "h-3.5 w-3.5" : "h-3 w-3";

  return (
    <button
      type="button"
      disabled={busy}
      aria-pressed={followed}
      onClick={(e) => {
        if (stopPropagation) e.stopPropagation();
        void toggleFollow(targetType, normKey, targetName || targetKey);
      }}
      title={followed ? "已开启新动态提醒（点击取消关注）" : "关注该对象，有新动态自动提醒"}
      className={`inline-flex shrink-0 items-center gap-1 rounded-md border font-semibold transition-colors disabled:opacity-50 ${padCls} ${
        followed
          ? "border-gold/55 bg-gold/15 text-gold hover:bg-gold/25"
          : "border-hairline bg-subtle text-ink1 hover:border-gold/60 hover:text-gold"
      } ${className}`}
    >
      {followed ? (
        <>
          <BellRing className={iconCls} />
          <span>{followedLabel}</span>
        </>
      ) : (
        <>
          <BellPlus className={iconCls} />
          <span>{unfollowedLabel}</span>
        </>
      )}
    </button>
  );
}
