"use client";

import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";

export const publicConfigQuery = {
  queryKey: ["public-config"],
  queryFn: () => api.publicConfig(),
  staleTime: 60_000,
  retry: 1,
};

export function usePublicConfig() {
  return useQuery(publicConfigQuery);
}
