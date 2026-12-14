"use client";

import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { ApiQualityHistory, ApiQualityReport } from "@pgc-ai/api-contract";
import { adminRequest } from "@/lib/adminApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { needsAttention, type Case } from "./model";

type Action = { kind: "capture" } | { kind: "track"; key: string } | { kind: "review"; row: Case };
const root = "/admin/quality";
const post = <T>(path: string, body?: unknown) =>
  adminRequest<T>(root + path, {
    method: "POST",
    body: body ? JSON.stringify(body) : undefined,
  });
const fetchReport = (id: string) => adminRequest<ApiQualityReport>(root + (id ? "/runs/" + id : ""));

export function useInspections() {
  const client = useQueryClient();
  const toast = useTerminalStore((s) => s.pushToast);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const [run, setRun] = useState("");
  const key = ["quality", owner];
  const history = useQuery({
    queryKey: [...key, "history"],
    queryFn: () => adminRequest<ApiQualityHistory>(root + "/history"),
    gcTime: 0,
  });
  const report = useQuery({ queryKey: [...key, "report", run], queryFn: () => fetchReport(run), gcTime: 0 });
  const request = useMutation({
    mutationFn: async (cmd: Action) => {
      if (cmd.kind === "review") {
        const row = await post<Case>("/cases/" + cmd.row.case_id + "/recheck", {
          revision: cmd.row.revision,
        });
        return {
          item: await fetchReport(row.last_run),
          note: row.state === "resolved" ? "本次检查通过，已记录恢复" : "复查已保存，仍需跟踪",
        };
      }
      const item =
        cmd.kind === "track" && report.data?.run_id ? report.data : await post<ApiQualityReport>("/runs");
      if (cmd.kind === "track") {
        const current = item.checks.find((x) => x.key === cmd.key);
        if (!current || !needsAttention(current)) return { item, note: "本次检查已无该异常，报告已保存" };
        await post<Case>("/cases", { run_id: item.run_id, check_key: cmd.key });
        return { item, note: "已记录异常，补采后可复查" };
      }
      return { item, note: "检查报告已保存" };
    },
    onSuccess: ({ item, note }) => {
      if (item.run_id) client.setQueryData([...key, "report", item.run_id], item);
      client.setQueryData([...key, "report", ""], item);
      setRun("");
      toast({ title: note, tone: "success" });
    },
    onError: (e) => toast({ title: "操作未完成", description: e.message, tone: "warn" }),
    onSettled: () => history.refetch().then(() => undefined),
  });
  return { history, report, run, setRun, request };
}
