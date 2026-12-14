"use client";

import { useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, History, ShieldCheck } from "lucide-react";
import { useSheetField } from "@/hooks/useSheetField";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { publishMemberChange, refreshMemberViews } from "@/hooks/useMemberChanges";
import { tradingAgentApi as agent } from "@/lib/tradingAgentApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { AdvisorPreferences, AgentBriefingsBundle } from "@/types/tradingAgent";
import { stamp } from "./proposalDisplay";
import { checkProfile, differences, profileForm, tiers, type ProfileForm } from "./profileChanges";

const targets = [
  ["sync_watchlist", "自选 · 精选", "只自动清理本组到期的自动记录，手动分组保留。"],
  ["sync_research_pool", "作战池 · 待核对", "只加入候选，比例为零。下次盘后同步时，未保留的旧候选归档。"],
  ["sync_review_plan", "盘后复盘 · 明日备选", "在公开备选中标记同步记录，五格计划保持原样。"],
] as const;
const action =
  "inline-flex min-h-10 items-center justify-center gap-1 rounded-xl bg-optic px-4 font-semibold disabled:opacity-45";

type Pending = { revision: number; form: ProfileForm };
function Changes({ rows }: { rows: ReturnType<typeof differences> }) {
  return (
    <div className="space-y-1">
      {rows.map(({ key, label, old, next }) => (
        <div key={key} className="flex flex-wrap items-center justify-between gap-2">
          <span>{label}</span>
          <span className="font-mono-num">
            <span className="text-ink2">{old} → </span>
            {next}
          </span>
        </div>
      ))}
    </div>
  );
}

export function AdvisorProfile() {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const toast = useTerminalStore((s) => s.pushToast);
  const login = useGuestAuthGate();
  const client = useQueryClient();
  const [pending, set] = useSheetField<Pending | null>("advisor/profile/" + owner, null);
  const [preview, setPreview] = useState(false);
  const [saving, setSaving] = useState(false);
  const locked = useRef(false);
  const [failure, setFailure] = useState("");
  const options = { enabled: !!owner && !!token, gcTime: 0, retry: false, refetchOnWindowFocus: true };
  const key = ["advisor", owner, "profile"];
  const profile = useQuery({ ...options, queryKey: key, queryFn: () => agent.getProfile(token) });
  const history = useQuery({
    ...options,
    queryKey: ["advisor", owner, "revisions"],
    queryFn: () => agent.profileHistory(token),
  });
  const current = profile.data;
  if (!owner || !token)
    return (
      <button className={action} onClick={() => login("登录后可管理个人仓位上限和盘后同步")}>
        登录后设置
      </button>
    );
  if (!current || current.user_id !== owner)
    return (
      <p role="status" className="p-3 text-ink2">
        {profile.isError ? (
          <>
            个人设置暂时无法读取。
            <button className="desk-button" onClick={() => void profile.refetch()}>
              重试
            </button>
          </>
        ) : (
          "正在核对个人设置…"
        )}
      </p>
    );
  const stale = pending && current.revision !== pending.revision;
  const form = pending?.form ?? profileForm(current);
  const { error, permission, value, changed } = checkProfile(current, form);
  const update = (partial: Partial<ProfileForm>) => {
    set({ revision: pending?.revision ?? current.revision, form: { ...form, ...partial } });
    setPreview(false);
    setFailure("");
  };
  const discard = () => {
    set(null);
    setPreview(false);
    setFailure("");
  };
  const copy = (from: AdvisorPreferences) => {
    set({ revision: current.revision, form: profileForm(from) });
    setPreview(false);
    setFailure("");
  };
  async function submit() {
    if (!owner || !token || !current || !changed.length || error || stale || locked.current) return;
    if (!preview) return setPreview(true);
    locked.current = true;
    setSaving(true);
    setFailure("");
    try {
      const result = await agent.updateProfile(
        { ...value, revision: current.revision, sync_confirmed: permission },
        token
      );
      if (useAuthStore.getState().authUser?.user_id !== owner || result.user_id !== owner) return;
      await client.cancelQueries({ queryKey: key });
      if (useAuthStore.getState().authUser?.user_id !== owner) return;
      client.setQueryData(key, result);
      client.setQueryData<AgentBriefingsBundle>(
        ["agent", "briefings", owner],
        (old) => old && { ...old, profile: result }
      );
      discard();
      publishMemberChange(owner, "advisor");
      void refreshMemberViews(client, owner, "advisor");
      toast({ title: permission ? "已授权后续盘后同步" : "个人设置已保存", tone: "success" });
    } catch (e) {
      if (useAuthStore.getState().authUser?.user_id === owner) {
        setFailure(e instanceof Error ? e.message : "未能保存，请重试");
        setPreview(false);
        void profile.refetch();
      }
    } finally {
      locked.current = false;
      setSaving(false);
    }
  }
  return (
    <div className="space-y-3 text-xs leading-5 text-ink1">
      <fieldset
        hidden={preview && !stale}
        disabled={saving || (preview && !stale)}
        className="space-y-3 rounded-2xl bg-panel p-4"
      >
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span>资金规模</span>
          <div role="group" aria-label="资金规模" className="flex rounded-xl bg-subtle p-1">
            {tiers.map(([id, label]) => (
              <button
                key={id}
                type="button"
                aria-pressed={id === form.capital_tier}
                className="desk-button !rounded-lg !px-3"
                onClick={() => update({ capital_tier: id })}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
        <label className="flex items-center justify-between gap-2">
          单只仓位上限
          <span className="flex items-center gap-2">
            <input
              inputMode="decimal"
              aria-label="单只仓位上限"
              className="font-mono-num h-10 w-24 rounded-xl bg-subtle px-3 text-right text-base text-optic outline-optic"
              value={form.max_single_pos_pct}
              maxLength={5}
              onChange={(e) => update({ max_single_pos_pct: e.target.value })}
            />
            %
          </span>
        </label>
        <p className="text-ink2">
          可设 0 至 50%，最多两位小数。设为零时，参谋暂停起草新增仓位计划。已有计划由你单独调整。
        </p>
      </fieldset>
      <fieldset
        hidden={preview && !stale}
        disabled={saving || (preview && !stale)}
        className="space-y-2 rounded-2xl bg-panel p-4"
      >
        <label className="flex cursor-pointer items-center gap-2 py-1 font-semibold">
          <ShieldCheck size={16} className="text-optic" />
          盘后同步候选
          <input
            type="checkbox"
            role="switch"
            checked={form.auto_sync_enabled}
            onChange={(e) => update({ auto_sync_enabled: e.target.checked })}
            className="ml-auto h-5 w-9 cursor-pointer appearance-none rounded-full bg-ink2/40 p-0.5 transition-colors before:block before:h-4 before:w-4 before:rounded-full before:bg-white before:transition-transform checked:bg-optic checked:before:translate-x-4"
          />
        </label>
        <p className="text-ink2">仅接收授权后完成的公开盘后研判，限重点候选。可随时关闭，已有记录保留。</p>
        {form.auto_sync_enabled &&
          targets.map(([field, label, help]) => (
            <div key={field} className="rounded-xl bg-subtle/65 p-3">
              <label className="flex cursor-pointer items-start gap-2.5">
                <input
                  type="checkbox"
                  aria-label={label}
                  className="mt-0.5 h-4 w-4 shrink-0 accent-optic"
                  checked={form[field]}
                  onChange={(e) => update({ [field]: e.target.checked })}
                />
                <span>
                  {label}
                  <span className="mt-0.5 block text-[11px] text-ink2">{help}</span>
                </span>
              </label>
              {field === "sync_watchlist" && form.sync_watchlist && (
                <label className="ml-6 mt-2 flex flex-wrap items-center gap-2 text-ink2">
                  保留时间
                  <select
                    className="font-mono-num h-9 rounded-xl bg-panel px-2 text-ink1"
                    aria-label="保留交易日"
                    value={form.watchlist_retention_days}
                    onChange={(e) => update({ watchlist_retention_days: Number(e.target.value) })}
                  >
                    {[1, 2, 3, 4, 5, 6, 7].map((day) => (
                      <option key={day} value={day}>
                        {day} 个交易日
                      </option>
                    ))}
                  </select>
                </label>
              )}
            </div>
          ))}
        <p className="font-mono-num pt-1 text-[11px] text-ink2">
          {current.authorized_at ? "当前授权于 " + stamp(current.authorized_at) : "当前未授权"}
          {current.last_synced_trade_date && " · 最近同步 " + current.last_synced_trade_date}
        </p>
      </fieldset>
      {stale ? (
        <div className="space-y-2 rounded-2xl bg-gold/10 p-3">
          <p role="alert" className="text-gold">
            其他页面已保存新设置。你的草稿仍在，以下是与最新设置的区别。
          </p>
          <Changes rows={changed} />
          <button type="button" onClick={discard} className="desk-button !text-optic">
            采用最新设置
          </button>
          {!!changed.length && (
            <button
              type="button"
              className="desk-button"
              onClick={() => {
                set({ revision: current.revision, form });
                setFailure("");
                setPreview(false);
              }}
            >
              保留草稿重新核对
            </button>
          )}
        </div>
      ) : (
        <div className="space-y-2 rounded-2xl bg-panel p-4 shadow-md">
          {preview && (
            <>
              <h3 className="text-sm font-semibold">核对本次变更</h3>
              <Changes rows={changed} />
              {current.auto_sync_enabled && !value.auto_sync_enabled && (
                <p className="text-gold">停止接收新的候选。已有观察和手动计划保留。</p>
              )}
              {permission && (
                <p className="text-gold">
                  确认后，只同步到
                  {targets
                    .filter(([k]) => value[k])
                    .map(([, label]) => label)
                    .join("、")}
                  {value.sync_watchlist && "，自选保留 " + value.watchlist_retention_days + " 个交易日"}
                  。不会下单或分配仓位。
                </p>
              )}
            </>
          )}
          {(failure || error) && (
            <p role="alert" className="text-gold">
              {failure || error}
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              className={action + " flex-1"}
              onClick={() => void submit()}
              disabled={saving || !!error || !changed.length}
            >
              <Check size={15} />
              {saving ? "正在保存…" : preview ? (permission ? "确认授权并保存" : "确认保存设置") : "核对变更"}
            </button>
            {pending && (
              <button
                type="button"
                className="desk-button !h-10"
                disabled={saving}
                onClick={() => (preview ? setPreview(false) : discard())}
              >
                {preview ? "返回修改" : "放弃草稿"}
              </button>
            )}
          </div>
        </div>
      )}
      <details className="rounded-2xl bg-panel p-4">
        <summary className="cursor-pointer">
          <History size={15} className="mr-2 inline text-optic" />
          变更记录 · {history.data?.length ?? 0}
        </summary>
        <p className="my-2 text-ink2">最多展示最近 30 次。带入之前的设置后，仍需核对并确认。</p>
        {history.isError ? (
          <button className="desk-button" onClick={() => void history.refetch()}>
            重试读取
          </button>
        ) : (
          history.data?.map((entry) => (
            <div key={entry.revision} className="mt-2 rounded-xl bg-subtle/60 p-3">
              <time className="font-mono-num text-ink2">
                {stamp(entry.at)} · 第 {entry.revision} 次
              </time>
              <Changes rows={differences(entry.before, entry.after)} />
              <button
                type="button"
                disabled={saving || !!pending}
                className="desk-button mt-1 !text-optic"
                onClick={() => copy(entry.before)}
              >
                带入变更前设置
              </button>
            </div>
          ))
        )}
      </details>
    </div>
  );
}
