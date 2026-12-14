import type {
  ApiAccountMembershipResponse,
  ApiAccountPasswordChangeRequest,
  ApiAccountPasswordChangeResponse,
  ApiAccountProfileResponse,
  ApiAccountProfileUpdateRequest,
  ApiAccountRedeemResponse,
  ApiCodePreview,
  ApiAccountSessionKickResponse,
  ApiAccountSessionsResponse,
  ApiActiveAnnouncementsResponse,
  ApiAnnouncementReadResponse,
} from "@pgc-ai/api-contract";
import { request } from "./httpClient";

export const accountApi = {
  getProfile: (token?: string | null) =>
    request<ApiAccountProfileResponse>("/account/profile", { token }),

  updateProfile: (token: string | null | undefined, payload: ApiAccountProfileUpdateRequest) =>
    request<ApiAccountProfileResponse>("/account/profile", {
      method: "PATCH",
      token,
      body: JSON.stringify(payload),
    }),

  changePassword: (token: string | null | undefined, payload: ApiAccountPasswordChangeRequest) =>
    request<ApiAccountPasswordChangeResponse>("/account/password", {
      method: "POST",
      token,
      body: JSON.stringify(payload),
    }),

  listSessions: (token?: string | null) =>
    request<ApiAccountSessionsResponse>("/account/sessions", { token }),

  kickSession: (token: string | null | undefined, sessionId: string) =>
    request<ApiAccountSessionKickResponse>(
      `/account/sessions/${encodeURIComponent(sessionId)}`,
      {
        method: "DELETE",
        token,
      }
    ),

  getMembership: (token?: string | null) =>
    request<ApiAccountMembershipResponse>("/account/membership", { token }),

  previewCode: (token: string, code: string) =>
    request<ApiCodePreview>("/account/redeem/preview", { method:"POST", token, body:JSON.stringify({code}) }),

  redeemCode: (token: string, code: string, offer: ApiCodePreview) =>
    request<ApiAccountRedeemResponse>("/account/redeem", {
      method: "POST",
      token,
      body: JSON.stringify({ code, receipt:offer.receipt, queue:offer.action==="QUEUE" }),
    }),

  getActiveAnnouncements: (token?: string | null, kind?: "BANNER" | "INBOX") => {
    const qs = kind ? `?kind=${encodeURIComponent(kind)}` : "";
    return request<ApiActiveAnnouncementsResponse>(`/announcements/active${qs}`, { token });
  },

  markAnnouncementRead: (token: string | null | undefined, announcementId: string) =>
    request<ApiAnnouncementReadResponse>(
      `/announcements/${encodeURIComponent(announcementId)}/read`,
      {
        method: "POST",
        token,
      }
    ),
};
