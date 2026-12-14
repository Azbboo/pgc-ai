"use client";

import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import type { ApiSearchResults } from "@pgc-ai/api-contract";
import { request } from "@/lib/httpClient";

export function useDirectory(input: string, offset = 0, limit = 30, enabled = true) {
  const q = input.trim().slice(0, 80);
  const [debounced, setDebounced] = useState(q);
  useEffect(() => {
    const timer = window.setTimeout(() => setDebounced(q), 140);
    return () => window.clearTimeout(timer);
  }, [q]);
  const matches = useQuery({
    queryKey: ["us", "directory", debounced, offset, limit],
    queryFn: ({ signal }) =>
      request<ApiSearchResults>(
        "/us/directory?" +
          new URLSearchParams({
            q: debounced,
            offset: String(offset),
            limit: String(limit),
          }),
        { signal }
      ),
    retry: false,
    enabled: enabled && debounced === q,
    staleTime: 60_000,
  });
  return {
    ...matches,
    data: enabled && debounced === q ? matches.data : undefined,
    waiting: enabled && (debounced !== q || matches.isPending),
  };
}
