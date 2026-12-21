"use client";

import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { ApiServiceAccess } from "@pgc-ai/api-contract";
import { RefreshCw } from "lucide-react";
import { request } from "@/lib/httpClient";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

const url = "/account/personal-service";
const states: Record<ApiServiceAccess["state"], string> = {
  authorized: "已授权",
  unavailable: "暂未接入",
  unconfirmed: "待授权",
  revoked: "已撤回",
  changed: "服务已变化",
};

function Access({ owner, token }: { owner: string; token: string }) {
  const key = ["personal-service", owner];
  const cache = useQueryClient();
  const query = useQuery({
    queryKey: key,
    queryFn: ({ signal }) => request<ApiServiceAccess>(url, { token, signal }),
    staleTime: 0,
    refetchOnWindowFocus: true,
  });
  const data = query.data;
  const [pending, setPending] = useState<{ allow: boolean; version: string }>();
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const stale = pending && data?.version !== pending.version;
  async function confirm() {
    if (!pending || stale || busy) return;
    setBusy(true);
    try {
      const saved = await request<ApiServiceAccess>(url, {
        token,
        method: "PUT",
        body: JSON.stringify({ ...pending, confirmed: true }),
      });
      if (useAuthStore.getState().authUser?.user_id !== owner) return;
      cache.setQueryData(key, saved);
      setMessage(pending.allow ? "已授权。每个研究任务仍需确认。" : "授权已撤回。");
      void cache.invalidateQueries({ queryKey: ["user", owner, "jobs"] });
      void cache.invalidateQueries({ queryKey: ["account", "research-usage", owner] });
    } catch (err) {
      setMessage(err instanceof Error ? err.message : "未保存，请重试。");
      void query.refetch();
    } finally {
      setPending(undefined);
      setBusy(false);
    }
  }
  function choose(allow: boolean) {
    if (!data) return;
    setPending({ allow, version: data.version });
    setMessage("");
  }
  return (
    <section
      aria-label="个人研究服务"
      className="space-y-2 rounded-subtle bg-subtle p-3 text-xs leading-5 text-ink2"
    >
      <div className="flex flex-wrap items-center gap-2">
        <h3 className="text-[13px] font-semibold text-ink1">个人研究服务</h3>
        <span className="text-optic">
          {data?.kind === "private" ? "私有部署 · " : ""}
          {query.isError ? "加载失败" : data ? states[data.state] : "检查中…"}
        </span>
        <button
          type="button"
          aria-label="刷新服务状态"
          className="ml-auto rounded-subtle p-1 hover:text-optic"
          disabled={busy}
          onClick={() => {
            setMessage("");
            setPending(undefined);
            void query.refetch();
          }}
        >
          <RefreshCw size={14} />
        </button>
      </div>
      {data && (
        <>
          <p>
            {data.kind === null
              ? "需要由管理员为本账号单独配置服务。请勿在问题、笔记或其他输入框中填写密钥。"
              : "在研究任务中选择「个人模型」时使用。服务费用单独计算，平台不扣模型点数。不可用时任务会暂停。"}
          </p>
          {data.state === "changed" && <p className="text-gold">服务发生变化，请与管理员核对后重新授权。</p>}
          {pending ? (
            <div className="space-y-2">
              <p className="text-ink1">
                {pending.allow
                  ? "允许研究任务将确认过的提问、标的、行情证据和所选资料发送到为本人配置的服务。"
                  : "撤回后不再发起个人模型请求。已经发送的内容和可能产生的服务费用无法撤回。"}
              </p>
              {data.active_tasks > 0 && (
                <p className="text-gold">将暂停 {data.active_tasks} 个相关任务。恢复需重新核对并提交。</p>
              )}
              {stale && <p role="alert">授权信息或任务数量已变化，请重新核对。</p>}
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  className="desk-button"
                  onClick={() => setPending(undefined)}
                  disabled={busy}
                >
                  取消
                </button>
                <button
                  type="button"
                  className="rounded-subtle bg-optic px-3 py-1.5 font-semibold text-[var(--control-ink)] disabled:opacity-50"
                  onClick={confirm}
                  disabled={stale || busy || query.isError}
                >
                  {pending.allow ? "确认授权" : "确认撤回"}
                </button>
              </div>
            </div>
          ) : (
            <div className="flex flex-wrap items-center gap-2">
              {data.kind && data.state !== "authorized" && (
                <button type="button" className="desk-button !text-optic" onClick={() => choose(true)}>
                  授权个人服务
                </button>
              )}
              {data.can_revoke && (
                <button type="button" className="desk-button !text-gold" onClick={() => choose(false)}>
                  撤回服务授权
                </button>
              )}
            </div>
          )}
        </>
      )}
      {message && (
        <p role="status" className="text-ink1">
          {message}
        </p>
      )}
    </section>
  );
}

export function PersonalService() {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const hidden = useTerminalStore((s) => s.hideIdentity || s.hideResearch);
  if (!owner || !token || hidden) return null;
  return <Access key={owner} owner={owner} token={token} />;
}
