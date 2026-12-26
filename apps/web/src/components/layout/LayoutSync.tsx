"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { useState } from "react";
import { Copy, History, RefreshCw } from "lucide-react";
import type { ApiProfileChange } from "@pgc-ai/api-contract";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useShallow } from "zustand/react/shallow";
import { isReadOnlySession } from "@/lib/authSession";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { ApiError, request } from "@/lib/httpClient";
import { applyDisplay, captureDisplay, compareDisplays, type SavedDisplay } from "@/stores/workspaceSnapshot";
import { localTime } from "@/components/alerts/memberAlerts";

type Entry = ApiProfileChange & { saved: string };
const devices = { desktop: "桌面", tablet: "平板", phone: "手机" };
const endpoint = "/user/workspace/layouts";

export function LayoutSync() {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const market = useTerminalStore((s) => s.marketMode);
  const hidden = useTerminalStore((s) => s.hideIdentity || s.hideResearch || s.hideSymbols);
  if (isReadOnlySession(owner, token) || !owner || !token || hidden) return null;
  return <CloudList key={owner + market} owner={owner} token={token} market={market} />;
}

function CloudList({ owner, token, market }: { owner: string; token: string; market: Entry["market"] }) {
  const client = useQueryClient();
  const [open, setOpen] = useState(false);
  const [picked, setPicked] = useState("");
  const [label, setLabel] = useState("");
  const [undo, setUndo] = useState<SavedDisplay>();
  const [askArchive, setAskArchive] = useState(false);
  const local = useTerminalStore(useShallow(captureDisplay));
  const key = ["workspace-layouts", owner, market];
  const list = useQuery({
    queryKey: key,
    queryFn: ({ signal }) => request<Entry[]>(endpoint + "?market=" + market, { token, signal }),
    enabled: open,
    refetchOnWindowFocus: false,
    retry: false,
  });
  const history = useQuery({
    queryKey: [...key, picked],
    queryFn: ({ signal }) =>
      request<Entry[]>(endpoint + "?market=" + market + "&profile_id=" + picked, { token, signal }),
    enabled: open && !!picked,
    refetchOnWindowFocus: false,
    retry: false,
  });
  const entries = list.data ?? [];
  const current = entries.find((r) => r.profile_id === picked);
  const save = useMutation({
    mutationFn: (data: ApiProfileChange) => {
      if (useAuthStore.getState().authUser?.user_id !== owner) throw Error("用户已切换");
      return request(endpoint, { method: "POST", token, body: JSON.stringify(data) });
    },
    onSuccess: async (_, input) => {
      setLabel("");
      setAskArchive(false);
      setPicked(input.profile_id);
      await client.invalidateQueries({ queryKey: key });
    },
    retry: false,
  });
  const archived = current?.action === "archive";
  const conflict = save.error instanceof ApiError && save.error.status === 409;
  function reload() {
    save.reset();
    setAskArchive(false);
    void client.invalidateQueries({ queryKey: key });
  }
  function publish(action: Entry["action"], existing?: Entry) {
    const device = window.innerWidth < 768 ? "phone" : window.innerWidth < 1024 ? "tablet" : "desktop";
    const data: ApiProfileChange = {
      market,
      device,
      action,
      layout: action === "save" || !existing ? local : existing.layout,
      profile_id: existing?.profile_id ?? crypto.randomUUID().replaceAll("-", ""),
      revision: existing && current ? current.revision : 0,
      label: action === "save" ? label.trim() || existing?.label || "我的布局" : (existing?.label ?? ""),
    };
    save.mutate(data);
  }
  function applyVersion(layout: SavedDisplay) {
    setUndo(local);
    useTerminalStore.setState((s) => applyDisplay(s, layout));
  }
  const busy = save.isPending || list.isFetching;
  const differences = current ? compareDisplays(local, current.layout) : [];
  return (
    <div className="space-y-2 rounded-xl bg-subtle p-3 text-xs text-ink2">
      <button
        className="flex w-full items-center gap-2 text-left font-medium text-ink1"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        <History size={15} />
        跨设备布局与历史
        <span className="ml-auto text-optic">{open ? "收起" : "管理"}</span>
      </button>
      {open && (
        <>
          <p className="leading-5">
            只同步{market === "US" ? "美股" : "A 股"}的显示设置。打开其他设备时，手动选择要应用的版本。
          </p>
          <fieldset disabled={busy} className="flex min-w-0 flex-wrap items-center gap-1.5">
            <PrecisionSelect
              variant="field"
              className="flex-1"
              value={picked}
              aria-label="已同步的布局"
              onChange={(id) => {
                setPicked(id);
                setLabel("");
                setAskArchive(false);
                save.reset();
              }}
              options={[
                ["", "新建布局"],
                ...entries.map((r) => ({
                  value: r.profile_id,
                  label: (r.action === "archive" ? "已收起 · " : "") + r.label + " · 第 " + r.revision + " 版",
                })),
              ]}
            />
            <button className="desk-button" aria-label="刷新布局版本" onClick={reload}>
              <RefreshCw size={13} />
            </button>
          </fieldset>
          {current && (
            <p className="leading-5">
              {devices[current.device]} · {localTime(current.saved)}
              <br />
              {differences.length ? "本机差异 · " + differences.join("、") : "与本机设置一致"}
            </p>
          )}
          <fieldset disabled={busy} className="flex flex-wrap items-center gap-1.5">
            <input
              aria-label="布局名称"
              value={label}
              onChange={(e) => setLabel(e.target.value)}
              maxLength={32}
              className="h-8 min-w-0 flex-1 rounded-md bg-panel px-2 text-ink1"
              placeholder={current?.label ?? "布局名称"}
            />
            <button
              className="desk-button !text-optic"
              disabled={!label.trim() && !current}
              onClick={() => publish("save")}
            >
              <Copy size={12} />
              {current ? "另存本机副本" : "同步本机布局"}
            </button>
            {current && !archived && !conflict && (
              <button className="desk-button" onClick={() => publish("save", current)}>
                更新此版
              </button>
            )}
          </fieldset>
          {conflict && (
            <p role="alert" className="text-gold">
              另一台设备已更新。当前设置仍在本机，可先另存副本，或刷新比对。
            </p>
          )}
          {save.isSuccess && (
            <p role="status" className="text-optic">
              版本已保存。选择「应用」后才会更改本机。
            </p>
          )}
          {(list.isError || history.isError || (save.isError && !conflict)) && (
            <button className="desk-button !text-gold" onClick={reload}>
              读写失败，重试读取
            </button>
          )}
          {undo && (
            <button
              className="desk-button !text-optic"
              onClick={() => {
                useTerminalStore.setState((s) => applyDisplay(s, undo));
                setUndo(undefined);
              }}
            >
              撤销本机应用
            </button>
          )}
          {current && (
            <fieldset disabled={busy} className="max-h-48 min-w-0 space-y-1 overflow-y-auto">
              {(history.data ?? [current]).map((r) => (
                <div key={r.revision} className="flex flex-wrap items-center gap-1">
                  <span className="mr-auto font-mono-num">
                    {r.action === "archive" ? "收起" : "版本"} {r.revision} · {localTime(r.saved)}
                  </span>
                  <button className="desk-button" onClick={() => applyVersion(r.layout)}>
                    应用
                  </button>
                  {(r.revision !== current.revision || archived) && (
                    <button className="desk-button" disabled={conflict} onClick={() => publish("restore", r)}>
                      恢复为新版
                    </button>
                  )}
                </div>
              ))}
            </fieldset>
          )}
          {current && !archived && !conflict && (
            <button
              className="desk-button"
              disabled={busy}
              onClick={() => (askArchive ? publish("archive", current) : setAskArchive(true))}
            >
              {askArchive ? "确认收起，可从历史恢复" : "收起此布局"}
            </button>
          )}
        </>
      )}
    </div>
  );
}
