"use client";

import { useQuery } from "@tanstack/react-query";
import type { ApiDisciplinePreview } from "@pgc-ai/api-contract";
import { useAlertSummary, useMember } from "@/components/alerts/memberAlerts";
import { request } from "@/lib/httpClient";

export function useDisciplinePreview(revision?: number) {
  const { user, token, enabled } = useMember();
  const state = useAlertSummary("CN_A");
  const settings = state.data?.policy.settings;
  const policy = state.data?.policy.revision;
  const configured = !!(settings?.single_limit || settings?.industry_limit || settings?.check_thesis);
  const ready = enabled && configured && revision !== undefined;
  const preview = useQuery({
    queryKey: ["trade-journal", user, "actual", "discipline", revision, policy],
    queryFn: ({ signal }) =>
      request<ApiDisciplinePreview>("/monitor/discipline?revision=" + revision, { token, signal }),
    enabled: ready,
    retry: false,
    gcTime: 0,
    staleTime: 15_000,
  });
  const current = ready && preview.data?.revision === revision && preview.data.settings_revision === policy;
  const refresh = async () => {
    const latest = await state.refetch();
    if (latest.data?.policy.revision === policy && ready) await preview.refetch();
  };
  return {
    settings,
    configured,
    refresh,
    loading: state.isPending || (ready && preview.isPending),
    error: state.isError || (ready && (preview.isError || (preview.isSuccess && !current))),
    notices: current ? (preview.data?.notices ?? []) : [],
  };
}
