"use client";

import { create } from "zustand";
import { isReadOnlySession, memberUserId } from "@/lib/authSession";
import { useAuthStore } from "./useAuthStore";

export type CopilotPinKind = "vpvr" | "range" | "risk" | "lhb";

export const LIVE_PIN_CONTEXT_DAY = "live";
export const MAX_COPILOT_PINS_PER_SYMBOL = 4;

export interface CopilotPinItem {
  id: string;
  symbol: string;
  kind: CopilotPinKind;
  label: string;
  factText: string;
  pinnedAt: number;
  asOfDay: string | null;
  contextDay: string;
}

export interface CopilotPinInput {
  id: string;
  symbol: string;
  kind: CopilotPinKind;
  label: string;
  factText: string;
  pinnedAt?: number;
  asOfDay?: string | null;
}

export type PinAddResult =
  | { ok: true; replaced: boolean; item: CopilotPinItem }
  | { ok: false; reason: "limit" | "invalid" | "readonly" };

export const COPILOT_PIN_KIND_LABEL: Record<CopilotPinKind, string> = {
  vpvr: "筹码",
  range: "测距",
  risk: "风控",
  lhb: "龙虎",
};

const EMPTY_PINS: CopilotPinItem[] = [];

export function normalizePinSymbol(symbol: string): string {
  return (symbol || "").trim().toUpperCase();
}

export function normalizePinContextDay(asOfDay?: string | null): string {
  const raw = (asOfDay || "").trim();
  if (!raw || raw.toLowerCase() === LIVE_PIN_CONTEXT_DAY) return LIVE_PIN_CONTEXT_DAY;
  return raw.slice(0, 10);
}

export function pinBucketKey(symbol: string, asOfDay?: string | null): string {
  const sym = normalizePinSymbol(symbol);
  if (!sym) return "";
  return `${sym}@@${normalizePinContextDay(asOfDay)}`;
}

function pinIdentityKey(kind: CopilotPinKind, id: string): string {
  return `${kind}::${id.trim()}`;
}

function questionContextKey(symbol: string, question: string): string {
  const sym = normalizePinSymbol(symbol);
  const q = (question || "").trim();
  return sym && q ? `${sym}@@${q}` : "";
}

interface CopilotPinStoreState {
  ownerKey: string | null;
  byBucket: Record<string, CopilotPinItem[]>;
  questionContextDays: Record<string, string>;
  syncOwner: (nextOwner: string | null) => void;
  getPins: (symbol: string, asOfDay?: string | null) => CopilotPinItem[];
  hasPin: (symbol: string, kind: CopilotPinKind, id: string, asOfDay?: string | null) => boolean;
  pinItem: (
    input: CopilotPinInput,
    options?: { ownerKey?: string | null }
  ) => PinAddResult;
  unpinItem: (symbol: string, kind: CopilotPinKind, id: string, asOfDay?: string | null) => void;
  clearSymbol: (symbol: string, asOfDay?: string | null) => void;
  clearAll: () => void;
  registerQuestionContextDay: (symbol: string, question: string, asOfDay?: string | null) => void;
  lookupQuestionContextDay: (symbol: string, question: string) => string | null;
  clearQuestionContextDay: (symbol: string, question: string) => void;
}

function resolveActiveOwner(explicitOwner?: string | null): string | null {
  if (explicitOwner !== undefined) {
    const trimmed = explicitOwner?.trim() ?? "";
    return trimmed && !isReadOnlySession(trimmed) ? trimmed : null;
  }
  const auth = useAuthStore.getState();
  return memberUserId(auth.authUser, auth.accessToken) || null;
}

export const useCopilotPinStore = create<CopilotPinStoreState>()((set, get) => ({
  ownerKey: resolveActiveOwner(),
  byBucket: {},
  questionContextDays: {},

  syncOwner: (nextOwner) => {
    const normalized = nextOwner && !isReadOnlySession(nextOwner) ? nextOwner.trim() : null;
    const prev = get().ownerKey;
    if (normalized === null) {
      if (
        prev !== null ||
        Object.keys(get().byBucket).length > 0 ||
        Object.keys(get().questionContextDays).length > 0
      ) {
        set({ ownerKey: null, byBucket: {}, questionContextDays: {} });
      }
      return;
    }
    if (prev !== normalized) {
      set({ ownerKey: normalized, byBucket: {}, questionContextDays: {} });
    }
  },

  getPins: (symbol, asOfDay) => {
    const bucket = pinBucketKey(symbol, asOfDay);
    if (!bucket) return EMPTY_PINS;
    return get().byBucket[bucket] ?? EMPTY_PINS;
  },

  hasPin: (symbol, kind, id, asOfDay) => {
    const bucket = pinBucketKey(symbol, asOfDay);
    if (!bucket) return false;
    const list = get().byBucket[bucket];
    if (!list?.length) return false;
    const targetKey = pinIdentityKey(kind, id);
    return list.some((item) => pinIdentityKey(item.kind, item.id) === targetKey);
  },

  pinItem: (input, options) => {
    const owner = resolveActiveOwner(options?.ownerKey);
    if (!owner) {
      get().syncOwner(null);
      return { ok: false, reason: "readonly" };
    }
    if (get().ownerKey !== owner) {
      set({ ownerKey: owner, byBucket: {}, questionContextDays: {} });
    }

    const symbol = normalizePinSymbol(input.symbol);
    const contextDay = normalizePinContextDay(input.asOfDay);
    const bucket = pinBucketKey(symbol, contextDay);
    const id = (input.id || "").trim();
    const label = (input.label || "").trim();
    const factText = (input.factText || "").trim();
    if (!symbol || !bucket || !id || !label || !factText) {
      return { ok: false, reason: "invalid" };
    }

    const current = get().byBucket[bucket] ?? [];
    const targetKey = pinIdentityKey(input.kind, id);
    const existingIdx = current.findIndex(
      (item) => pinIdentityKey(item.kind, item.id) === targetKey
    );

    const nextItem: CopilotPinItem = {
      id,
      symbol,
      kind: input.kind,
      label,
      factText,
      pinnedAt:
        typeof input.pinnedAt === "number" && Number.isFinite(input.pinnedAt)
          ? input.pinnedAt
          : Date.now(),
      asOfDay: contextDay === LIVE_PIN_CONTEXT_DAY ? null : contextDay,
      contextDay,
    };

    if (existingIdx >= 0) {
      const nextList = current.slice();
      nextList[existingIdx] = nextItem;
      set((state) => ({
        byBucket: { ...state.byBucket, [bucket]: nextList },
      }));
      return { ok: true, replaced: true, item: nextItem };
    }

    if (current.length >= MAX_COPILOT_PINS_PER_SYMBOL) {
      return { ok: false, reason: "limit" };
    }

    set((state) => ({
      byBucket: { ...state.byBucket, [bucket]: [...current, nextItem] },
    }));
    return { ok: true, replaced: false, item: nextItem };
  },

  unpinItem: (symbol, kind, id, asOfDay) => {
    const bucket = pinBucketKey(symbol, asOfDay);
    if (!bucket) return;
    const current = get().byBucket[bucket];
    if (!current?.length) return;
    const targetKey = pinIdentityKey(kind, id);
    const filtered = current.filter(
      (item) => pinIdentityKey(item.kind, item.id) !== targetKey
    );
    if (filtered.length === current.length) return;
    set((state) => {
      const next = { ...state.byBucket };
      if (filtered.length === 0) delete next[bucket];
      else next[bucket] = filtered;
      return { byBucket: next };
    });
  },

  clearSymbol: (symbol, asOfDay) => {
    const bucket = pinBucketKey(symbol, asOfDay);
    if (!bucket || !get().byBucket[bucket]) return;
    set((state) => {
      const next = { ...state.byBucket };
      delete next[bucket];
      return { byBucket: next };
    });
  },

  clearAll: () => {
    if (
      Object.keys(get().byBucket).length === 0 &&
      Object.keys(get().questionContextDays).length === 0
    ) {
      return;
    }
    set({ byBucket: {}, questionContextDays: {} });
  },

  registerQuestionContextDay: (symbol, question, asOfDay) => {
    const key = questionContextKey(symbol, question);
    if (!key) return;
    const day = normalizePinContextDay(asOfDay);
    set((state) => ({
      questionContextDays: { ...state.questionContextDays, [key]: day },
    }));
  },

  lookupQuestionContextDay: (symbol, question) => {
    const key = questionContextKey(symbol, question);
    if (!key) return null;
    return get().questionContextDays[key] ?? null;
  },

  clearQuestionContextDay: (symbol, question) => {
    const key = questionContextKey(symbol, question);
    if (!key || !(key in get().questionContextDays)) return;
    set((state) => {
      const next = { ...state.questionContextDays };
      delete next[key];
      return { questionContextDays: next };
    });
  },
}));

useAuthStore.subscribe((state) => {
  const nextOwner = memberUserId(state.authUser, state.accessToken) || null;
  useCopilotPinStore.getState().syncOwner(nextOwner);
});

export function formatPinnedFactsPrefix(
  pins: readonly CopilotPinItem[],
  maxLineChars = 72
): string {
  const safePins = pins.slice(0, MAX_COPILOT_PINS_PER_SYMBOL);
  if (safePins.length === 0) return "";
  const cap = Math.max(16, Math.floor(maxLineChars));
  const lines = safePins.map((pin) => {
    const clean = pin.factText.replace(/\s+/g, " ").trim();
    const tag = COPILOT_PIN_KIND_LABEL[pin.kind] ?? "盘面";
    const body = clean.length > cap ? `${clean.slice(0, cap - 1)}…` : clean;
    return `- [${tag}] ${body}`;
  });
  return `[已挂载盘面事实]\n${lines.join("\n")}`;
}

/**
 * Composes a structured fact prefix + user question while respecting the backend
 * 400-character limit and remaining idempotent on retry.
 */
export function composeQuestionWithPins(
  question: string,
  pins: readonly CopilotPinItem[],
  maxLength = 400
): string {
  const q = (question || "").trim();
  if (!q) return "";
  if (!pins.length || q.startsWith("[已挂载盘面事实]")) {
    return q.length > maxLength ? q.slice(0, maxLength) : q;
  }

  const safePins = pins.slice(0, MAX_COPILOT_PINS_PER_SYMBOL);
  const fullPrefix = formatPinnedFactsPrefix(safePins, 72);
  const full = `${fullPrefix}\n\n${q}`;
  if (full.length <= maxLength) return full;

  const headerAndSep = "[已挂载盘面事实]\n".length + "\n\n".length;
  const overheadPerLine = "- [筹码] \n".length;
  const avail = maxLength - q.length - headerAndSep - safePins.length * overheadPerLine;
  if (avail >= safePins.length * 10) {
    const perLine = Math.max(10, Math.floor(avail / safePins.length));
    const trimmed = `${formatPinnedFactsPrefix(safePins, perLine)}\n\n${q}`;
    if (trimmed.length <= maxLength) return trimmed;
  }

  const prefixBudget = maxLength - q.length - 2;
  if (prefixBudget < 28) return q.slice(0, maxLength);
  const kept: string[] = ["[已挂载盘面事实]"];
  let used = kept[0].length;
  for (const pin of safePins) {
    const tag = COPILOT_PIN_KIND_LABEL[pin.kind] ?? "盘面";
    const clean = pin.factText.replace(/\s+/g, " ").trim();
    const lineHead = `\n- [${tag}] `;
    const remain = prefixBudget - used - lineHead.length;
    if (remain < 8) break;
    const text = clean.length > remain ? `${clean.slice(0, remain - 1)}…` : clean;
    kept.push(`- [${tag}] ${text}`);
    used += lineHead.length + text.length;
  }
  return kept.length > 1 ? `${kept.join("\n")}\n\n${q}` : q.slice(0, maxLength);
}
