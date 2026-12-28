import { useCallback, useEffect, useRef, useState } from "react";
import { readTheme, setFilters } from "./discoveryRoute";

const listFilters = { pick: null, sector: null, name: null, panel: "list" };

function readSearchContext(pathname: string, search: string): string {
  const params = new URLSearchParams(search);
  const theme = readTheme(params);
  return JSON.stringify([
    pathname,
    params.get("panel") ?? "",
    params.get("pick") ?? "",
    params.get("sector") ?? "",
    params.get("name") ?? "",
    params.get("tab") ?? "",
    params.get("subtheme") ?? "",
    params.get("day") ?? "",
    params.get("level") ?? "",
    theme.keyword,
  ]);
}

export function useThemeSearch(keyword: string, renderedSearch?: string) {
  const [searchQ, setSearchQ] = useState(keyword);
  const timer = useRef<number | undefined>(undefined);
  const generation = useRef(0);
  const committedRef = useRef(keyword);
  committedRef.current = keyword;

  // Bind the handler's expected context strictly to THIS render's pathname + search params.
  const renderedPathname = typeof window !== "undefined" ? window.location.pathname : "";
  const renderedContext =
    typeof window !== "undefined"
      ? readSearchContext(renderedPathname, renderedSearch ?? window.location.search)
      : "";

  const clearTimer = useCallback(() => {
    generation.current += 1;
    if (timer.current !== undefined && typeof window !== "undefined") {
      window.clearTimeout(timer.current);
    }
    timer.current = undefined;
  }, []);

  const cancelPendingSearch = useCallback(() => {
    clearTimer();
    setSearchQ(committedRef.current);
  }, [clearTimer]);

  // Route changes only update the input and invalidate any pending debounce.
  useEffect(() => {
    setSearchQ(keyword);
    return clearTimer;
  }, [keyword, renderedContext, clearTimer]);

  const onChangeSearchQ = (value: string) => {
    if (typeof window !== "undefined") {
      const liveContext = readSearchContext(window.location.pathname, window.location.search);
      if (liveContext !== renderedContext) return;
    }
    clearTimer();
    setSearchQ(value);
    const q = value.trim();
    if (q === keyword) return;
    const token = generation.current;
    timer.current = window.setTimeout(() => {
      timer.current = undefined;
      if (generation.current !== token) return;
      if (typeof window === "undefined") return;
      const currentContext = readSearchContext(window.location.pathname, window.location.search);
      if (currentContext !== renderedContext) return;
      if (readTheme(new URLSearchParams(window.location.search)).keyword !== keyword) return;
      setFilters({ ...listFilters, q });
    }, value ? 240 : 0);
  };

  const onSelectHotTheme = (q: string) => {
    clearTimer();
    setSearchQ(q);
    setFilters({ ...listFilters, level: "CONCEPT", track: null, subtheme: null, q });
  };

  const resetSearch = (extra?: Record<string, string | null>) => {
    clearTimer();
    setSearchQ("");
    setFilters({ ...listFilters, q: null, ...extra });
  };

  return { searchQ, onChangeSearchQ, onSelectHotTheme, resetSearch, cancelPendingSearch };
}
