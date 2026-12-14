"use client";

import { create } from "zustand";
import type { AuthUser } from "@/types/core";

export interface AuthStore {
  authUser: AuthUser | null;
  generation: number;
  accessToken: string | null;
  setAuth: (user: AuthUser | null, token: string | null) => void;
  clearAuth: () => void;
}

export const PGC_SESSION_HINT_KEY = "pgc_session_hint";

export function hasSessionHint(): boolean {
  try {
    if (typeof localStorage === "undefined") return false;
    return localStorage.getItem(PGC_SESSION_HINT_KEY) === "1";
  } catch {
    return false;
  }
}

export function setSessionHint(active: boolean): void {
  try {
    if (typeof localStorage === "undefined") return;
    if (active) {
      localStorage.setItem(PGC_SESSION_HINT_KEY, "1");
    } else {
      localStorage.removeItem(PGC_SESSION_HINT_KEY);
    }
  } catch {
    // ignore storage access errors in restricted environments
  }
}

/**
 * Strictly in-memory authentication session store (never persisted to localStorage).
 * Persistent sessions are hydrated via HttpOnly Refresh Token cookie (/api/v1/auth/refresh).
 * Only a non-sensitive boolean hint ("1") is tracked to avoid unauthenticated guest 401 refresh calls.
 */
export const useAuthStore = create<AuthStore>()((set) => ({
  authUser: null,
  generation: 0,
  accessToken: null,
  setAuth: (user, token) => {
    setSessionHint(Boolean(user && token));
    set((prev) => ({
      authUser: user,
      accessToken: token,
      generation: prev.generation + Number(prev.authUser?.user_id !== user?.user_id),
    }));
  },
  clearAuth: () => {
    setSessionHint(false);
    set((prev) => ({ authUser: null, accessToken: null, generation: prev.generation + 1 }));
  },
}));
