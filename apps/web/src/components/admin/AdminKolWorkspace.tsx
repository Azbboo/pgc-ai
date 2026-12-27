"use client";

import { useEffect, useRef } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { KolAdminPanel } from "@/components/kol/KolAdminPanel";
import { kolApi } from "@/lib/kolApi";
import { useAuthStore } from "@/stores/useTerminalStore";

export function AdminKolWorkspace() {
  const user = useAuthStore((s) => s.authUser);
  const token = useAuthStore((s) => s.accessToken);
  const allowed = user?.role === "admin" && !!token;
  const client = useQueryClient();
  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);
  const authors = useQuery({
    queryKey: ["admin", "kol", user?.user_id],
    queryFn: () => kolApi.listAuthors(false, token, false),
    enabled: allowed,
    retry: false,
  });

  if (!allowed) return <p role="status">仅管理员可维护实盘选手。</p>;
  return (
    <section data-kol-admin className="min-w-0 space-y-3 text-xs text-ink1" aria-label="选手维护">
      {authors.isLoading && <p role="status">正在读取选手名单…</p>}
      {authors.isError && (
        <button className="desk-button" onClick={() => void authors.refetch()}>选手名单读取失败，点击重试</button>
      )}
      <KolAdminPanel
        key={user.user_id}
        authors={authors.data?.authors ?? []}
        onChanged={() => {
          if (!mountedRef.current) return;
          void authors.refetch();
          void client.invalidateQueries({ queryKey: ["intel", "kol"] });
        }}
      />
    </section>
  );
}
