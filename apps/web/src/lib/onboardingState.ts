export const ONBOARDING_STORAGE_PREFIX = "pgc_onboarding_v2:";

export function isOnboardingCompleted(userId: string): boolean {
  if (typeof window === "undefined" || !userId) return false;
  try {
    return window.localStorage.getItem(ONBOARDING_STORAGE_PREFIX + userId) === "1";
  } catch {
    return false;
  }
}

export function markOnboardingCompleted(userId: string): void {
  if (typeof window === "undefined" || !userId) return;
  try {
    window.localStorage.setItem(ONBOARDING_STORAGE_PREFIX + userId, "1");
  } catch {
    // The session guard still suppresses repeat prompts when storage is blocked.
  }
}

export function resetOnboardingCompleted(userId: string): void {
  if (typeof window === "undefined" || !userId) return;
  try {
    window.localStorage.removeItem(ONBOARDING_STORAGE_PREFIX + userId);
  } catch {
    // Manual replay never depends on persisted state.
  }
}
