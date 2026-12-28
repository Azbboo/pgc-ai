import { useCallback, useEffect, useRef, useState } from "react";
import { readTheme, setFilters } from "./discoveryRoute";

const listFilters = { pick: null, sector: null, name: null, panel: "list" };

export function useThemeSearch(keyword: string) {
  const [searchQ, setSearchQ] = useState(keyword);
  const timer = useRef<number | undefined>(undefined);
  const cancel = useCallback(() => {
    if (timer.current !== undefined) window.clearTimeout(timer.current);
    timer.current = undefined;
  }, []);

  // Route changes only update the input. Only typing can schedule a URL write.
  useEffect(() => {
    setSearchQ(keyword);
    return cancel;
  }, [keyword, cancel]);

  const onChangeSearchQ = (value: string) => {
    cancel();
    setSearchQ(value);
    const q = value.trim();
    if (q === keyword) return;
    timer.current = window.setTimeout(() => {
      // The browser URL can change before the router commits the next render.
      if (readTheme(new URLSearchParams(window.location.search)).keyword === keyword) {
        setFilters({ ...listFilters, q });
      }
    }, value ? 240 : 0);
  };

  const onSelectHotTheme = (q: string) => {
    cancel();
    setSearchQ(q);
    setFilters({ ...listFilters, level: "CONCEPT", track: null, subtheme: null, q });
  };

  const resetSearch = () => {
    cancel();
    setSearchQ("");
    setFilters({ ...listFilters, q: null });
  };

  return { searchQ, onChangeSearchQ, onSelectHotTheme, resetSearch };
}
