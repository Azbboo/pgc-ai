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

export function useThemeSearch(keyword: string, routeContextKey = "") {
  const [searchQ, setSearchQ] = useState(keyword);
  const timer = useRef<number | undefined>(undefined);
  const generation = useRef(0);
  const committedRef = useRef(keyword);
  committedRef.current = keyword;

  const clearTimer = useCallback(() => {
    generation.current += 1;
    if (timer.current !== undefined) window.clearTimeout(timer.current);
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
  }, [keyword, routeContextKey, clearTimer]);

  const onChangeSearchQ = (value: string) => {
    clearTimer();
    setSearchQ(value);
    const q = value.trim();
    if (q === keyword) return;
    const token = generation.current;
    const expectedContext =
      typeof window !== "undefined"
        ? readSearchContext(window.location.pathname, window.location.search)
        : "";
    timer.current = window.setTimeout(() => {
      timer.current = undefined;
      if (generation.current !== token) return;
      if (typeof window === "undefined") return;
      const currentContext = readSearchContext(window.location.pathname, window.location.search);
      if (currentContext !== expectedContext) return;
      if (readTheme(new URLSearchParams(window.location.search)).keyword !== keyword) return;
      setFilters({ ...listFilters, q });
    }, value ? 240 : 0);
  };

  const onSelectHotTheme = (q: string) => {
    clearTimer();
    setSearchQ(q);
    setFilters({ ...listFilters, level: "CONCEPT", track: null, subtheme: null, q });
  };

  const resetSearch = () => {
    clearTimer();
    setSearchQ("");
    setFilters({ ...listFilters, q: null });
  };

  return { searchQ, onChangeSearchQ, onSelectHotTheme, resetSearch, cancelPendingSearch };
}
