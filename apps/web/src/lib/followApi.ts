import { request } from "./httpClient";

export type IntelFollowTargetType = "STOCK" | "SEAT" | "KOL";

export interface IntelFollowItem {
  follow_id: string;
  user_id: string;
  target_type: IntelFollowTargetType;
  target_key: string;
  target_name: string;
  note: string;
  last_seen_at: string;
  created_at: string;
  unread_count?: number;
  created?: boolean;
}

export interface IntelFollowEventItem {
  event_id: string;
  event_kind: "KOL_REVIEW" | "CATALYST_NEWS" | "LHB_SEAT";
  follow_id: string;
  target_type: IntelFollowTargetType;
  target_key: string;
  target_name: string;
  symbol: string;
  stock_name: string;
  title: string;
  summary: string;
  source: string;
  source_url: string;
  stance: string;
  event_time: string;
  is_unread: boolean;
}

export interface IntelFollowFeedPayload {
  follows: IntelFollowItem[];
  events: IntelFollowEventItem[];
  unread_count: number;
  unread_by_follow: Record<string, number>;
}

export const followApi = {
  listFollows: (token: string, targetType?: IntelFollowTargetType) => {
    const qs = targetType ? `?target_type=${encodeURIComponent(targetType)}` : "";
    return request<IntelFollowItem[]>(`/intel/follows${qs}`, { token });
  },

  createFollow: (
    token: string,
    payload: {
      target_type: IntelFollowTargetType;
      target_key: string;
      target_name?: string;
      note?: string;
    }
  ) =>
    request<IntelFollowItem>("/intel/follows", {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    }),

  deleteFollow: (token: string, followId: string) =>
    request<{ deleted: boolean; follow_id: string }>(
      `/intel/follows/${encodeURIComponent(followId)}`,
      {
        method: "DELETE",
        token,
      }
    ),

  getFeed: (
    token: string,
    params?: {
      days?: number;
      limit?: number;
      target_type?: IntelFollowTargetType;
      unread_only?: boolean;
    }
  ) => {
    const sp = new URLSearchParams();
    if (params?.days) sp.set("days", String(params.days));
    if (params?.limit) sp.set("limit", String(params.limit));
    if (params?.target_type) sp.set("target_type", params.target_type);
    if (params?.unread_only) sp.set("unread_only", "true");
    const qs = sp.toString();
    return request<IntelFollowFeedPayload>(`/intel/follows/feed${qs ? `?${qs}` : ""}`, {
      token,
    });
  },

  markRead: (token: string, followId?: string | null) =>
    request<{ updated: boolean; follow_id: string | null; last_seen_at: string }>(
      "/intel/follows/mark-read",
      {
        method: "POST",
        token,
        body: JSON.stringify({ follow_id: followId ?? null }),
      }
    ),
};
