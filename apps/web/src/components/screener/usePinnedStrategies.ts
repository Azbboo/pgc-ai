"use client";

import { useEffect, useState } from "react";
import { useSheetField } from "@/hooks/useSheetField";
import { memberUserId } from "@/lib/authSession";
import { useAuthStore } from "@/stores/useAuthStore";
import type { StrategyId } from "@/types/terminal";

function readPins(key: string): StrategyId[] {
  if (!key) return [];
  try {
    const ids: unknown = JSON.parse(localStorage.getItem(key) ?? "[]");
    return Array.isArray(ids) ? ids.filter((id): id is StrategyId => typeof id === "string") : [];
  } catch {
    return [];
  }
}

/**
 * No owner can be established for old browser-wide pins. Never adopt those on login.
 * An explicit click is the only write, including when the signed-in account changes.
 */
export function usePinnedStrategies() {
  const owner = memberUserId(useAuthStore(s => s.authUser?.user_id));
  const key = owner ? "pgc_screener_pinned_strategies:v2:" + owner : "";
  const [guest, setGuest] = useSheetField<StrategyId[]>("screener/guest-pins", []);
  const [saved, setSaved] = useState(() => ({ key, ids: readPins(key) }));
  useEffect(() => {
    if (!key) return;
    const refresh = () => setSaved({ key, ids: readPins(key) });
    function onStorage(event: StorageEvent) {
      if (event.key === key || event.key === null) refresh();
    }
    refresh();
    window.addEventListener("storage", onStorage);
    return () => window.removeEventListener("storage", onStorage);
  }, [key]);
  const pinnedIds = !key ? guest : key === saved.key ? saved.ids : [];
  function togglePin(id: StrategyId) {
    const ids = pinnedIds.includes(id) ? pinnedIds.filter(x => x !== id) : [...pinnedIds, id];
    if (!key) return setGuest(ids);
    setSaved({ key, ids });
    try {
      localStorage.setItem(key, JSON.stringify(ids));
    } catch {
      // In restricted browsing keep only the current in-memory selection.
    }
  }
  return { pinnedIds, togglePin };
}
