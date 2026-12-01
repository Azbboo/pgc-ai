"use client";

import { create } from "zustand";
import type { AuthUser } from "@/types/core";

export interface AuthStore {
  authUser: AuthUser | null;
  accessToken: string | null;
  setAuth: (user: AuthUser | null, token: string | null) => void;
  clearAuth: () => void;
}

/**
 * Strictly in-memory authentication session store (never persisted to localStorage).
 * Persistent sessions are hydrated via HttpOnly Refresh Token cookie (/api/v1/auth/refresh).
 */
export const useAuthStore = create<AuthStore>()((set) => ({
  authUser: null,
  accessToken: null,
  setAuth: (user, token) => set({ authUser: user, accessToken: token }),
  clearAuth: () => set({ authUser: null, accessToken: null }),
}));
