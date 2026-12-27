"use client";

import { useEffect, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ApiAssessmentCatalog, ApiAssessmentReport, ApiStartAssessment } from "@pgc-ai/api-contract";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { adminRequest } from "@/lib/adminApi";
import { active } from "./model";

const base = "/admin/research/evaluations";

export function useEvaluation() {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const toast = useTerminalStore((s) => s.pushToast);
  const client = useQueryClient();
  const [key, setKey] = useState<string>();
  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);
  const root = ["admin-evaluations", owner];
  const catalog = useQuery({
    queryKey: root,
    enabled: !!owner,
    retry: false,
    queryFn: () => adminRequest<ApiAssessmentCatalog>(base),
    refetchInterval: (q) => (q.state.data?.recent.some(active) ? 6000 : false),
  });
  const id = key ?? catalog.data?.recent[0]?.run_id ?? "";
  const report = useQuery({
    queryKey: [...root, id],
    enabled: !!owner && !!id,
    retry: false,
    queryFn: () => adminRequest<ApiAssessmentReport>(base + "/" + id),
    refetchInterval: (q) => (active(q.state.data) ? 3500 : false),
  });
  const act = useMutation({
    mutationFn: (command: ApiStartAssessment | string) =>
      typeof command === "string"
        ? adminRequest<ApiAssessmentReport>(base + "/" + command + "/cancel", { method: "POST" })
        : adminRequest<ApiAssessmentReport>(base, { method: "POST", body: JSON.stringify(command) }),
    retry: false,
    onSuccess: (r) => {
      if (!mountedRef.current || useAuthStore.getState().authUser?.user_id !== owner) return;
      client.setQueryData([...root, r.run_id], r);
      setKey(r.run_id);
      toast({
        title: r.state === "cancelled" ? "已停止后续评测" : active(r) ? "已提交评测" : "已保存对照结果",
        tone: "success",
      });
    },
    onSettled: () => {
      if (!mountedRef.current) return;
      return client.invalidateQueries({ queryKey: root });
    },
  });
  return { catalog, report, id, select: setKey, act };
}
