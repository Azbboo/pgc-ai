"use client";

import type { ApiExportSelection } from "@pgc-ai/api-contract";
import { useQuery } from "@tanstack/react-query";
import { Check, ChevronDown, Download, RefreshCw } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { PrivacyControls } from "@/components/layout/PrivacyControls";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { request } from "@/lib/httpClient";

type Area = ApiExportSelection["areas"][number];
type Section = { label: string; key: Area; items: Array<{ name: string; count: number }> };
type Archive = { version: number; generated_at: string; count: number; data: Record<string, unknown> };
function blocked() {
  const s = useTerminalStore.getState();
  return s.privacyMode || s.hideIdentity || s.hideSymbols || s.hideResearch;
}

export function DataControl({ owner, token }: { owner: string; token: string }) {
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideIdentity || s.hideSymbols || s.hideResearch);
  return (
    <div className="space-y-5 text-sm">
      <section className="rounded-card bg-panel p-4 md:p-6">
        <PrivacyControls />
      </section>
      {hidden ? (
        <div className="rounded-subtle bg-panel p-5 text-xs leading-6 text-ink2">
          当前正在遮挡个人资料。需要导出完整明文时，先在私密环境关闭遮挡。
        </div>
      ) : (
        <ExportForm owner={owner} token={token} key={owner} />
      )}
    </div>
  );
}

function ExportForm({ owner, token }: { owner: string; token: string }) {
  const inventory = useQuery({
    queryKey: ["personal-inventory", owner],
    queryFn: ({ signal }) => request<Section[]>("/user/workspace/inventory", { signal, token }),
    staleTime: 0,
    gcTime: 0,
    retry: false,
  });
  const [areas, setAreas] = useState<Area[]>([]);
  const [note, setNote] = useState("");
  const [checking, setChecking] = useState(false);
  const [working, setWorking] = useState(false);
  const controller = useRef<AbortController | null>(null);
  useEffect(() => () => controller.current?.abort(), []);
  const sections = inventory.data ?? [];
  const chosen = sections.filter((s) => areas.includes(s.key));
  const count = chosen.flatMap((s) => s.items).reduce((sum, v) => sum + v.count, 0);
  function change(next: Area[]) {
    setAreas(next);
    setChecking(false);
    setNote("");
  }
  async function download() {
    if (blocked() || !checking || !areas.length || controller.current) return;
    const pending = new AbortController();
    controller.current = pending;
    setWorking(true);
    setNote("");
    const data: ApiExportSelection = { areas, confirmed: true };
    try {
      const archive = await request<Archive>("/user/workspace/export", {
        method: "POST",
        signal: pending.signal,
        token,
        body: JSON.stringify(data),
      });
      if (pending.signal.aborted || blocked() || useAuthStore.getState().authUser?.user_id !== owner) return;
      const url = URL.createObjectURL(
        new Blob([JSON.stringify(archive, null, 2)], { type: "application/json;charset=utf-8" })
      );
      const a = document.createElement("a");
      a.href = url;
      a.download =
        "PGC-个人记录-" +
        new Intl.DateTimeFormat("sv-SE", { timeZone: "Asia/Shanghai" }).format(
          new Date(archive.generated_at)
        ) +
        ".json";
      document.body.appendChild(a);
      try {
        a.click();
      } finally {
        a.remove();
        window.setTimeout(() => URL.revokeObjectURL(url), 1000);
      }
      setNote("已请求下载 " + archive.count + " 条记录，请在浏览器下载列表核对。");
      setChecking(false);
    } catch {
      if (!pending.signal.aborted) setNote("未生成文件，请刷新清单后重试。");
    } finally {
      controller.current = null;
      setWorking(false);
    }
  }
  return (
    <section className="space-y-4 rounded-card bg-panel p-4 md:p-6">
      <div className="flex flex-wrap items-center gap-2">
        <h2 className="mr-auto font-semibold">导出个人资料</h2>
        <button
          className="desk-button text-xs"
          disabled={working || inventory.isFetching}
          aria-label="刷新资料清单"
          onClick={() => {
            change([]);
            void inventory.refetch();
          }}
        >
          <RefreshCw size={13} />
        </button>
        <button
          className="desk-button text-xs"
          disabled={working || !sections.length}
          onClick={() => change(areas.length === sections.length ? [] : sections.map((s) => s.key))}
        >
          {areas.length === sections.length ? "清空选择" : "全选"}
        </button>
      </div>
      <p className="text-xs leading-5 text-ink2">
        所有会员档位均可下载自己的记录。包含所选类别的个人原文和历史版本，不含密码、登录凭证或他人的分享。
      </p>
      {inventory.isPending && <p role="status">正在核对资料…</p>}
      {inventory.isError && (
        <p role="alert" className="text-gold">
          暂时无法读取，请刷新清单。
        </p>
      )}
      <fieldset className="space-y-1.5" disabled={working}>
        {sections.map((section) => {
          const active = areas.includes(section.key);
          const total = section.items.reduce((n, item) => n + item.count, 0);
          return (
            <div
              key={section.key}
              className={"flex items-start gap-3 rounded-subtle p-3 " + (active ? "bg-optic/10" : "bg-subtle")}
            >
              <input
                type="checkbox"
                className="mt-1 h-4 w-4 accent-optic"
                aria-label={section.label}
                checked={active}
                onChange={() =>
                  change(active ? areas.filter((k) => k !== section.key) : [...areas, section.key])
                }
              />
              <details className="group min-w-0 flex-1">
                <summary className="flex cursor-pointer list-none items-center gap-2 leading-6">
                  {section.label}
                  <span className="ml-auto font-mono-num text-xs text-ink2">{total} 条</span>
                  <ChevronDown size={14} className="transition-transform group-open:rotate-180" />
                </summary>
                <ul className="grid gap-2 pt-3 text-xs text-ink2 sm:grid-cols-2">
                  {section.items.map((i) => (
                    <li key={i.name}>
                      {i.name} <span className="font-mono-num">{i.count}</span>
                    </li>
                  ))}
                </ul>
              </details>
            </div>
          );
        })}
      </fieldset>
      {checking && (
        <div className="space-y-2 rounded-subtle bg-gold/10 p-3 text-xs leading-6">
          <strong>本次包含 {chosen.map((s) => s.label).join("、")}</strong>
          <p>将下载一份未加密的本地文件，约 {count} 条。请确认设备和下载目录仅供本人使用。</p>
        </div>
      )}
      <div className="flex items-center gap-2 text-xs">
        {checking && (
          <button className="desk-button" disabled={working} onClick={() => setChecking(false)}>
            取消
          </button>
        )}
        <button
          disabled={!count || working || inventory.isError || inventory.isFetching}
          onClick={() => (checking ? void download() : setChecking(true))}
          className="desk-button !bg-optic/10 !text-optic disabled:opacity-50"
        >
          {checking ? <Check size={14} /> : <Download size={14} />}
          {working ? "正在整理…" : checking ? "确认下载到本机" : "导出所选资料"}
        </button>
      </div>
      {note && (
        <p role="status" className="text-xs text-optic">
          {note}
        </p>
      )}
    </section>
  );
}
