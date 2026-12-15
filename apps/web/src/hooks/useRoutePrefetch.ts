"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect, useMemo } from "react";
import { prefetchRouteData, routeIntent } from "@/lib/routePrefetch";

export function useRoutePrefetch(href: string) {
  const router = useRouter();
  const client = useQueryClient();
  const intent = useMemo(() => routeIntent(() => {
    router.prefetch(href);
    prefetchRouteData(client, href);
  }), [client, href, router]);
  useEffect(() => intent.onBlur, [intent]);
  return intent;
}
