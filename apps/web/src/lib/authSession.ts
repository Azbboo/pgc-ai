import type { AuthUser } from "@/types/core";

const READ_ONLY_DEMO_USER_ID = "user-demo-trader";

type SessionSubject = Pick<AuthUser, "user_id"> | string | null | undefined;

function resolveUserId(subject: SessionSubject): string {
  if (typeof subject === "string") return subject.trim();
  return subject?.user_id?.trim() ?? "";
}

/**
 * Returns true for unauthenticated guests or the legacy read-only demo identity.
 * When `accessToken` is supplied (2-arg form), a missing token also forces read-only.
 */
export function isReadOnlySession(user: SessionSubject, accessToken?: string | null): boolean {
  if (arguments.length >= 2 && !accessToken) return true;
  const uid = resolveUserId(user);
  return !uid || uid === READ_ONLY_DEMO_USER_ID;
}

/**
 * Returns the authenticated member user_id, or empty string for guest / read-only sessions.
 */
export function memberUserId(user: SessionSubject, accessToken?: string | null): string {
  if (arguments.length >= 2 && !accessToken) return "";
  const uid = resolveUserId(user);
  return uid && uid !== READ_ONLY_DEMO_USER_ID ? uid : "";
}
