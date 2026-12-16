"use client";

import { createContext } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@/lib/api";
import { useAuthStore } from "@/stores/useAuthStore";

export const publicConfigQuery = {
  queryKey: ["public-config"],
  queryFn: () => api.publicConfig(),
  staleTime: 60_000,
  retry: 1,
};

export function usePublicConfig() {
  return useQuery(publicConfigQuery);
}

export function useUsMarketAccess() {
  const isAdmin = useAuthStore((s) => s.authUser?.role === "admin");
  const { data, isLoading } = usePublicConfig();
  const usMarketEnabled = Boolean(data?.us_market_enabled);
  return { usMarketEnabled, canAccessUsMarket: isAdmin || usMarketEnabled, isLoading };
}

// Share the workspace decision with nested links and high-volume ticker chips.
export const UsMarketAccessContext = createContext(false);
