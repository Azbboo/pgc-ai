"use client";

import type { ApiUsLabSimulateRequest, ApiUsLabSimulateResponse } from "@pgc-ai/api-contract";
import { useEffect, useState } from "react";
import { usApi } from "@/lib/usApi";
import { isSimResultRenderable } from "@/lib/usLabHelpers";

interface Run {
  request: ApiUsLabSimulateRequest;
  response: ApiUsLabSimulateResponse | null;
}

export function useLabSimulation(request: ApiUsLabSimulateRequest | null) {
  const [run, setRun] = useState<Run | null>(null);
  const [count, setCount] = useState(0);
  useEffect(() => {
    if (!request) return;
    let alive = true;
    const timer = window.setTimeout(() => {
      usApi
        .simulateLab(request)
        .then((response) => {
          if (!alive) return;
          const matches = response.underlying === request.underlying && isSimResultRenderable(response);
          setRun({ request, response: matches ? response : null });
        })
        .catch(() => {
          if (alive) setRun({ request, response: null });
        });
    }, 110);
    return () => {
      alive = false;
      window.clearTimeout(timer);
    };
  }, [request, count]);

  // Always invalidate the displayed chart and greeks synchronously with edits.
  const match = run?.request === request;
  return {
    result: match ? run.response : null,
    loading: request != null && !match,
    retry:
      match && !run.response
        ? () => {
            setRun(null);
            setCount((n) => n + 1);
          }
        : undefined,
  };
}
