"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Gift, RefreshCw } from "lucide-react";
import type { ApiTrialPolicy, ApiTrialStatus } from "@pgc-ai/api-contract";
import { adminRequest } from "@/lib/adminApi";
import { useAuthStore } from "@/stores/useAuthStore";

const endpoint = "/admin/membership/trial";

export function TrialControl() {
  const user = useAuthStore((s) => s.authUser?.user_id);
  const cache = useQueryClient();
  const key = ["admin", "registration-gift", user];
  const data = useQuery({
    queryKey: key,
    queryFn: ({ signal }) => adminRequest<ApiTrialStatus>(endpoint, { signal }),
    enabled: !!user,
  });
  const [draft, setDraft] = useState<ApiTrialPolicy>();
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState("");
  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);
  const policy = data.data;
  const days = draft?.days ?? policy?.days ?? 7;
  const enabled = draft?.enabled ?? policy?.enabled ?? false;
  const stale = draft && draft.revision !== policy?.revision;

  function update(changes: ApiTrialPolicy) {
    setDraft({ days, enabled, revision: draft?.revision ?? policy?.revision, ...changes });
    setMessage("");
  }

  async function save() {
    if (!draft || saving || stale) return;
    setSaving(true);
    try {
      const result = await adminRequest<ApiTrialStatus>(endpoint, {
        method: "PUT",
        body: JSON.stringify(draft),
      });
      if (!mountedRef.current) return;
      cache.setQueryData(key, result);
      setDraft(undefined);
      setMessage(result.enabled ? "已开启注册赠送" : "已关闭注册赠送");
    } catch (err) {
      if (!mountedRef.current) return;
      setMessage(err instanceof Error ? err.message : "未保存，请刷新后重试");
      void data.refetch();
    } finally {
      if (mountedRef.current) setSaving(false);
    }
  }

  return (
    <section className="panel-card flex flex-wrap items-center justify-between gap-3 p-4 text-xs">
      <div className="space-y-1">
        <div className="flex items-center gap-2 font-bold text-ink1">
          <Gift className="h-4 w-4 text-gold" />
          注册赠送
          <span className="font-medium text-optic">
            {policy
              ? policy.enabled && policy.available
                ? policy.plan_name + " · " + policy.days + " 天"
                : "未赠送"
              : "读取中…"}
          </span>
        </div>
        <p className="text-ink2">仅新成员注册时赠送一次。邀请资格单独管理，体验到期不扣费。</p>
        <p role="status" className="text-gold">
          {data.isError
            ? "读取失败，请刷新"
            : stale
              ? "配置有变化，请刷新后重新选择"
              : policy && !policy.available
                ? "专业套餐已停用，暂停赠送。"
                : message}
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-3 text-ink1">
        <label className="flex items-center gap-1.5">
          <input
            type="checkbox"
            checked={enabled}
            disabled={!policy || saving || (!policy.available && !enabled)}
            onChange={(e) => update({ enabled: e.target.checked })}
          />
          赠送体验
        </label>
        <PrecisionSelect
          variant="field"
          aria-label="注册赠送时长"
          disabled={!policy || !enabled || saving}
          value={days}
          className="!w-auto"
          onChange={(nextValue) => update({ days: Number(nextValue) as 7 | 14 | 30 })}
          options={[7, 14, 30].map((d) => [d, `${d} 天`] as const)}
        />
        <button
          type="button"
          disabled={!draft || saving || stale || (enabled && !policy?.available)}
          onClick={save}
          className="rounded-[5px] bg-optic px-3 py-2 font-semibold text-[var(--control-ink)] disabled:opacity-50"
        >
          保存赠送设置
        </button>
        <button
          type="button"
          aria-label="刷新赠送设置"
          className="rounded-lg p-2 hover:bg-subtle"
          disabled={saving}
          onClick={() => {
            setMessage("");
            setDraft(undefined);
            void data.refetch();
          }}
        >
          <RefreshCw className="h-4 w-4" />
        </button>
      </div>
    </section>
  );
}
