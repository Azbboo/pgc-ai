"use client";

import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Plus, Save, Waypoints } from "lucide-react";
import * as Dialog from "@/components/shared/ControlledDialog";
import { readable } from "@/components/advisor/advisorTypes";
import { getLlmHub, updateLlmHub } from "@/lib/adminLlmApi";
import { announceModelChange, modelChangeKey } from "@/lib/chatModelsApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { protocolNames } from "./adminLlmPresets";
import {
  checkConnection, hasKey, move, newProfile, removeProfile, savePayload, upsertProfile,
  type Draft, type Profile, type TestResult,
} from "./adminLlmDraft";
import { AdminLlmProfileDialog } from "./AdminLlmProfileDialog";
import { AdminLlmRoutingPanel, OrderButtons } from "./AdminLlmRoutingPanel";

const primary = "inline-flex items-center gap-1.5 rounded-lg bg-optic px-3 py-2 font-semibold text-[var(--control-ink)] disabled:opacity-40";
const button = "rounded-md border border-hairline px-2 py-1.5 hover:border-optic disabled:opacity-40";

export function AdminLlmHubCard() {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const generation = useAuthStore((s) => s.generation);
  return <ModelEditor key={generation} owner={owner} generation={generation} />;
}

function ModelEditor({ owner, generation }: { owner?: string; generation: number }) {
  const client = useQueryClient();
  const pushToast = useTerminalStore((s) => s.pushToast);
  const key = ["admin-llm-hub", owner, generation];
  const query = useQuery({ queryKey: key, queryFn: getLlmHub, enabled: !!owner, retry: false });
  const [draft, setDraft] = useState<Draft>();
  const [editing, setEditing] = useState<Profile>();
  const [deleting, setDeleting] = useState<Profile>();
  const [saving, setSaving] = useState(false);
  const [checking, setChecking] = useState("");
  const [tests, setTests] = useState<Record<string, TestResult | undefined>>({});
  const hub = draft ?? query.data;
  const profiles = hub?.profiles ?? [];

  useEffect(() => {
    function refresh(event: StorageEvent) {
      if (event.key !== modelChangeKey) return;
      void client.invalidateQueries({ queryKey: ["admin-llm-hub"] });
      void client.invalidateQueries({ queryKey: ["admin-ops-overview"] });
    }
    window.addEventListener("storage", refresh);
    return () => window.removeEventListener("storage", refresh);
  }, [client]);

  async function test(profile: Profile) {
    setChecking(profile.id);
    const result = await checkConnection(profile);
    setTests((prev) => ({ ...prev, [profile.id]: result }));
    setChecking("");
  }

  async function save() {
    if (!draft || saving) return;
    setSaving(true);
    try {
      const saved = await updateLlmHub(savePayload(draft));
      client.setQueryData(key, saved);
      setDraft(undefined);
      for (const name of ["admin-llm-hub", "admin-ops-overview", "chat-models"]) {
        void client.invalidateQueries({ queryKey: [name] });
      }
      announceModelChange();
      pushToast({ title: "研究模型与路由已保存", tone: "success" });
    } catch {
      pushToast({ title: "未能保存，请核对服务地址与场景设置后重试", tone: "danger" });
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="min-w-0 space-y-4 rounded-xl border border-hairline bg-panel p-4 text-xs text-ink1">
      <div className="flex flex-wrap items-center gap-2">
        <Waypoints size={17} className="text-optic" />
        <h2 className="text-sm font-bold">研究模型与多协议路由</h2>
        {query.data && (
          <span className="rounded-full bg-subtle px-2 py-1 text-[11px] text-ink2">
            {query.data.llm_configured ? "已配置" : "未配置"}
          </span>
        )}
        <button type="button" className={primary + " ml-auto"} disabled={!hub || profiles.length >= 20 || saving || !!checking}
          onClick={() => setEditing(newProfile())}><Plus size={14} />新增模型</button>
      </div>
      {!hub ? (
        query.isError ? (
          <button type="button" className={button} onClick={() => void query.refetch()}>暂未取得配置，重新加载</button>
        ) : <p role="status" className="text-ink2">正在读取模型配置…</p>
      ) : (
        <fieldset className="min-w-0 space-y-4" disabled={saving || !!checking}>
          {!profiles.length && (
            <p className="rounded-lg bg-subtle p-3 text-ink2">尚未添加模型档案。可先添加模型并测试连接，现有单模型配置继续生效。</p>
          )}
          <ol className="divide-y divide-hairline">
            {profiles.map((row, index) => {
              const label = readable(row.display_name);
              const result = tests[row.id];
              return (
                <li key={row.id} className="flex flex-wrap items-center gap-x-4 gap-y-2 py-3">
                  <div className="min-w-0 flex-[1_1_220px]">
                    <div className="flex flex-wrap items-baseline gap-x-2 gap-y-1">
                      <strong className="min-w-0 break-all text-[13px]">{label}</strong>
                      <span className="text-[11px] text-ink2">{protocolNames[row.protocol]}</span>
                    </div>
                    <div className="mt-1 flex items-center gap-2 text-ink2">
                      <span className="truncate">{readable(row.model)}</span>
                      <span className={"shrink-0 " + (hasKey(row) ? "text-statusSuccess" : "text-gold")}>
                        {hasKey(row) ? "已配置密钥" : "未配置密钥"}
                      </span>
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <label className="flex items-center gap-1">
                      <input role="switch" type="checkbox" className="accent-optic" aria-label={"启用" + label}
                        checked={row.enabled !== false} onChange={(e) => setDraft(upsertProfile(hub, { ...row, enabled: e.target.checked }))} />
                      {row.enabled !== false ? "启用" : "停用"}
                    </label>
                    <OrderButtons name={label} index={index} count={profiles.length}
                      change={(offset) => setDraft({ ...hub, profiles: move(profiles, index, offset) })} />
                    <button type="button" className={button} onClick={() => void test(row)}>
                      {checking === row.id ? "正在测试…" : "一键测通"}
                    </button>
                    <button type="button" className={button} onClick={() => setEditing(row)}>编辑</button>
                    <button type="button" className="px-1 py-1.5 text-statusDanger" onClick={() => setDeleting(row)}>删除</button>
                  </div>
                  {result && checking !== row.id && (
                    <p role="status" className={"font-mono-num w-full " + (result.ok ? "text-statusSuccess" : "text-statusDanger")}>
                      {result.text}
                    </p>
                  )}
                </li>
              );
            })}
          </ol>
          <AdminLlmRoutingPanel draft={hub} update={setDraft} />
          <div className="flex flex-wrap items-center gap-2 border-t border-hairline pt-3">
            {draft && <span role="status" className="text-gold">有未保存的改动</span>}
            <button type="button" className={primary + " ml-auto"} disabled={!draft || saving} onClick={() => void save()}>
              <Save size={14} />{saving ? "正在保存…" : "保存全部配置"}
            </button>
          </div>
        </fieldset>
      )}
      {editing && hub && (
        <AdminLlmProfileDialog profile={editing} editing={profiles.some((p) => p.id === editing.id)}
          close={() => setEditing(undefined)} accept={(row, result) => {
            setDraft(upsertProfile(hub, row));
            setTests({ ...tests, [row.id]: result });
            setEditing(undefined);
          }} />
      )}
      {deleting && hub && (
        <Dialog.Root open onOpenChange={() => setDeleting(undefined)}>
          <Dialog.Portal>
            <Dialog.Overlay className="fixed inset-0 z-50 bg-black/50" />
            <Dialog.Content className="fixed left-1/2 top-1/2 z-50 w-[min(92vw,380px)] -translate-x-1/2 -translate-y-1/2 rounded-xl bg-panel p-5 text-ink1 shadow-xl">
              <Dialog.Title className="break-all text-sm font-semibold">删除「{readable(deleting.display_name)}」？</Dialog.Title>
              <Dialog.Description className="my-3 text-xs leading-5 text-ink2">将一并移除相关场景绑定与备援顺序。保存全部配置后生效。</Dialog.Description>
              <div className="flex justify-end gap-2 text-xs">
                <Dialog.Close className={button}>取消</Dialog.Close>
                <button type="button" className={button + " text-statusDanger"} onClick={() => {
                  setDraft(removeProfile(hub, deleting.id));
                  setDeleting(undefined);
                }}>确认删除</button>
              </div>
            </Dialog.Content>
          </Dialog.Portal>
        </Dialog.Root>
      )}
    </section>
  );
}
