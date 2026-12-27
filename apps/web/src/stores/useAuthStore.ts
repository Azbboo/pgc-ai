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
export const PGC_AUTH_SYNC_KEY = "pgc_auth_sync";

export interface AuthSyncPayload {
  uid: string | null;
  role: string | null;
  ts: number;
}

interface PeerAuthIdentity {
  uid: string;
  role: string;
}

let peerAuthIdentity: PeerAuthIdentity | null = null;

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
      if (localStorage.getItem(PGC_SESSION_HINT_KEY) !== "1") {
        localStorage.setItem(PGC_SESSION_HINT_KEY, "1");
      }
    } else if (localStorage.getItem(PGC_SESSION_HINT_KEY) !== null) {
      localStorage.removeItem(PGC_SESSION_HINT_KEY);
    }
  } catch {
    // ignore storage access errors in restricted environments
  }
}

function parseAuthSyncMarker(raw: string | null): AuthSyncPayload | null {
  if (!raw) return null;
  try {
    const parsed = JSON.parse(raw) as Partial<AuthSyncPayload>;
    if (typeof parsed !== "object" || parsed === null) return null;
    return {
      uid: typeof parsed.uid === "string" ? parsed.uid : null,
      role: typeof parsed.role === "string" ? parsed.role : null,
      ts: typeof parsed.ts === "number" ? parsed.ts : 0,
    };
  } catch {
    return null;
  }
}

function writeAuthSyncMarker(user: AuthUser | null, active: boolean): void {
  try {
    if (typeof localStorage === "undefined") return;
    if (active && user) {
      const existing = parseAuthSyncMarker(localStorage.getItem(PGC_AUTH_SYNC_KEY));
      if (existing && existing.uid === user.user_id && existing.role === user.role) {
        return;
      }
      const payload: AuthSyncPayload = {
        uid: user.user_id,
        role: user.role,
        ts: Date.now(),
      };
      localStorage.setItem(PGC_AUTH_SYNC_KEY, JSON.stringify(payload));
    } else if (localStorage.getItem(PGC_AUTH_SYNC_KEY) !== null) {
      localStorage.removeItem(PGC_AUTH_SYNC_KEY);
    }
  } catch {
    // ignore storage access errors in restricted environments
  }
}

function invalidateLocalAuthMemory(nextPeer: PeerAuthIdentity | null = null): void {
  peerAuthIdentity = nextPeer;
  useAuthStore.setState((prev) => ({
    authUser: null,
    accessToken: null,
    generation: prev.generation + 1,
  }));
}

export function isPeerAuthCompatible(user: Pick<AuthUser, "user_id" | "role"> | null | undefined): boolean {
  if (!peerAuthIdentity) return true;
  if (!user) return false;
  return user.user_id === peerAuthIdentity.uid && user.role === peerAuthIdentity.role;
}

export function invalidateRestoredAuth(): void {
  invalidateLocalAuthMemory(peerAuthIdentity);
}

/**
 * Commit an asynchronously hydrated session only if auth generation did not advance
 * and the restored user does not conflict with a cross-tab identity switch/downgrade.
 */
export function applyRestoredAuth(
  user: AuthUser | null | undefined,
  token: string | null | undefined,
  capturedGeneration: number
): boolean {
  const current = useAuthStore.getState();
  if (!user?.user_id || !token) return false;
  if (capturedGeneration !== current.generation) return false;
  if (!isPeerAuthCompatible(user)) {
    invalidateLocalAuthMemory(peerAuthIdentity);
    return false;
  }
  current.setAuth(user, token);
  return true;
}

/**
 * Reconcile this tab's in-memory auth state when another tab logs out, clears storage,
 * or switches to a different user/role. Never writes back to localStorage to avoid loops.
 * - Logout / storage clear unconditionally bumps `generation` even during initial hydration.
 * - Cross-tab authenticated sync during initial hydration records `peerAuthIdentity`
 *   without falsely kicking same-user same-role tabs, while rejecting mismatched stale responses.
 */
export function reconcileAuthFromStorageEvent(
  event: Pick<StorageEvent, "key" | "newValue">
): void {
  const { key, newValue } = event;
  if (key !== null && key !== PGC_SESSION_HINT_KEY && key !== PGC_AUTH_SYNC_KEY) return;

  const current = useAuthStore.getState();

  if (key === null) {
    invalidateLocalAuthMemory(null);
    return;
  }
  if (key === PGC_SESSION_HINT_KEY) {
    if (newValue !== "1") invalidateLocalAuthMemory(null);
    return;
  }
  const next = parseAuthSyncMarker(newValue);
  if (!next || !next.uid) {
    invalidateLocalAuthMemory(null);
    return;
  }
  const nextPeer: PeerAuthIdentity = { uid: next.uid, role: next.role ?? "" };
  if (!current.authUser) {
    peerAuthIdentity = nextPeer;
    return;
  }
  if (next.uid !== current.authUser.user_id || next.role !== current.authUser.role) {
    invalidateLocalAuthMemory(nextPeer);
  }
}

export function subscribeCrossTabAuthSync(): () => void {
  if (typeof window === "undefined" || typeof window.addEventListener !== "function") {
    return () => {};
  }
  const onStorage = (event: StorageEvent) => {
    reconcileAuthFromStorageEvent(event);
  };
  window.addEventListener("storage", onStorage);
  return () => {
    window.removeEventListener("storage", onStorage);
  };
}

/**
 * Strictly in-memory authentication session store (never persisted to localStorage).
 * Persistent sessions are hydrated via HttpOnly Refresh Token cookie (/api/v1/auth/refresh).
 * Only non-sensitive session/role change hints are stored for cross-tab logout & downgrade sync.
 */
export const useAuthStore = create<AuthStore>()((set) => ({
  authUser: null,
  generation: 0,
  accessToken: null,
  setAuth: (user, token) => {
    peerAuthIdentity = null;
    const active = Boolean(user && token);
    setSessionHint(active);
    writeAuthSyncMarker(user, active);
    set((prev) => ({
      authUser: user,
      accessToken: token,
      generation:
        prev.generation +
        Number(prev.authUser?.user_id !== user?.user_id || prev.authUser?.role !== user?.role),
    }));
  },
  clearAuth: () => {
    peerAuthIdentity = null;
    setSessionHint(false);
    writeAuthSyncMarker(null, false);
    set((prev) => ({ authUser: null, accessToken: null, generation: prev.generation + 1 }));
  },
}));
