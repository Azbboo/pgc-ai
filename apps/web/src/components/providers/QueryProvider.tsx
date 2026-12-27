"use client";

import { useEffect, useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { subscribeCrossTabAuthSync, useAuthStore } from "@/stores/useAuthStore";

export function clearQueriesOnUserChange(client: QueryClient) {
  const unsubscribeAuth = useAuthStore.subscribe((next, previous) => {
    const userChanged = next.authUser?.user_id !== previous.authUser?.user_id;
    const roleChanged = next.authUser?.role !== previous.authUser?.role;
    const generationChanged = next.generation !== previous.generation;
    if (userChanged || roleChanged || generationChanged) client.clear();
  });
  const unsubscribeStorage = subscribeCrossTabAuthSync();
  return () => {
    unsubscribeAuth();
    unsubscribeStorage();
  };
}

/**
 * Application-wide TanStack Query provider tuned for A-share trading terminal ergonomics:
 * - Short staleTime keeps switching across views instantaneous while deduplicating parallel requests.
 * - Disables aggressive window-focus refetching so chart overlays / selection state never jitters.
 */
export function QueryProvider({ children }: { children: React.ReactNode }) {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 15_000,
            gcTime: 5 * 60_000,
            retry: 1,
            refetchOnWindowFocus: false,
          },
          mutations: {
            retry: 0,
          },
        },
      })
  );

  useEffect(() => clearQueriesOnUserChange(queryClient), [queryClient]);

  return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
}
