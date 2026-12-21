"use client";

import { useState } from "react";
import { X } from "lucide-react";
import * as Dialog from "@/components/shared/ControlledDialog";
import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { isBuiltinAddress, presets, protocols } from "./adminLlmPresets";
import { checkConnection, type Profile, type TestResult } from "./adminLlmDraft";

const input = "block mt-1 min-h-9 w-full rounded-lg border border-hairline bg-subtle px-2.5 text-xs text-ink1";
const secondary = "rounded-lg border border-hairline px-3 py-2 text-xs text-ink1 hover:border-optic disabled:opacity-50";

type Props = {
  profile: Profile;
  editing: boolean;
  version?: number;
  conflict?: boolean;
  onVersionConflict?: (message: string) => void;
  close: () => void;
  accept: (profile: Profile, result?: TestResult) => void;
};

export function AdminLlmProfileDialog({
  profile, editing, close, accept, version, conflict, onVersionConflict,
}: Props) {
  const [row, setRow] = useState(profile);
  const [result, setResult] = useState<TestResult>();
  const [customAddress, setCustomAddress] = useState(!isBuiltinAddress(profile.base_url));
  const [testing, setTesting] = useState(false);
  const [error, setError] = useState("");
  const clearing = row.api_key === "";
  function patch(fields: Partial<Profile>) {
    setResult(undefined);
    setError("");
    setRow({ ...row, ...fields });
  }

  function prepare(probe = false) {
    try {
      const raw = row.base_url.trim();
      const url = new URL(raw);
      if (!/^https?:$/.test(url.protocol) || url.username || url.password || /[?#\s\\]/.test(raw)) throw Error();
    } catch {
      setError("请填写完整的服务地址，地址内不可包含账号、密码或查询参数");
      return;
    }
    if (!row.model.trim() || (!probe && !row.display_name.trim())) {
      setError("请填写显示名称和模型名称");
      return;
    }
    return { ...row, model: row.model.trim(), display_name: row.display_name.trim(), base_url: row.base_url.trim() };
  }

  async function probe() {
    const ready = prepare(true);
    if (!ready) return;
    setTesting(true);
    setResult(undefined);
    const checked = await checkConnection(ready, version);
    setResult(checked);
    if (checked.conflict) onVersionConflict?.(checked.text);
    setTesting(false);
  }

  return (
    <Dialog.Root open onOpenChange={(open) => { if (!open) close(); }}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/50" />
        <Dialog.Content className="fixed left-1/2 top-1/2 z-50 max-h-[90dvh] w-[min(560px,94vw)] -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-card border border-hairline bg-panel p-5 text-xs text-ink1 shadow-2xl">
          <div className="flex items-center justify-between">
            <Dialog.Title className="text-base font-semibold">{editing ? "编辑模型" : "新增模型"}</Dialog.Title>
            <Dialog.Close aria-label="关闭" className="p-1"><X size={16} /></Dialog.Close>
          </div>
          <Dialog.Description className="mb-4 mt-1 text-ink2">可选用快捷预设。确认后，回到列表保存全部配置。</Dialog.Description>
          <form onSubmit={(e) => {
            e.preventDefault();
            const ready = prepare();
            if (ready && !testing) accept(ready, result);
          }}>
            <fieldset disabled={testing} className="grid min-w-0 gap-3 sm:grid-cols-2">
              <div className="flex flex-wrap gap-1.5 sm:col-span-2">
                {presets.map(({ presetLabel, defaultDisplayName, base_url, protocol, model }) => (
                  <button key={presetLabel} type="button" className="rounded-full border border-hairline bg-subtle px-2.5 py-1 hover:border-optic"
                    onClick={() => {
                      setCustomAddress(!isBuiltinAddress(base_url));
                      patch({ protocol, base_url, model, display_name: defaultDisplayName });
                    }}>
                    {presetLabel}
                  </button>
                ))}
              </div>
              <label>显示名称
                <input data-initial-focus required className={input} maxLength={40} value={row.display_name}
                  onChange={(e) => patch({ display_name: e.target.value })} placeholder="如 深度旗舰" />
              </label>
              <div>
                <label htmlFor="model-protocol" className="mb-1 block">接入协议</label>
                <PrecisionSelect id="model-protocol" aria-label="接入协议" variant="field" options={protocols}
                  value={row.protocol} onChange={(protocol) => patch({ protocol })} />
              </div>
              {!customAddress && isBuiltinAddress(row.base_url) ? (
                <div className="flex items-center justify-between sm:col-span-2">
                  <span>已选用内置默认地址</span>
                  <button type="button" className={secondary} onClick={() => setCustomAddress(true)}>自定义地址</button>
                </div>
              ) : (
                <label className="sm:col-span-2">模型服务地址
                  <input type="url" required maxLength={512} placeholder="https://llm.example.com/v1" className={input}
                    value={row.base_url} onChange={(e) => patch({ base_url: e.target.value })} />
                </label>
              )}
              <label className="sm:col-span-2">模型名称
                <input required maxLength={120} className={input} value={row.model} onChange={(e) => patch({ model: e.target.value })} />
              </label>
              <div className="sm:col-span-2">
                <label>访问密钥
                  <input type="password" autoComplete="new-password" maxLength={2048} className={input}
                    placeholder={row.has_api_key ? "留空保留已存密钥" : "填写后可测通"} disabled={clearing}
                    value={row.api_key ?? ""} onChange={(e) => patch({ api_key: e.target.value.trim() || undefined })} />
                </label>
                {row.has_api_key && (
                  <label className="mt-2 flex items-center gap-1.5 text-ink2">
                    <input type="checkbox" checked={clearing} onChange={(e) => patch({ api_key: e.target.checked ? "" : undefined })} />
                    清空已存密钥
                  </label>
                )}
              </div>
              <label className="sm:col-span-2">备注
                <input maxLength={80} className={input} value={row.note ?? ""} onChange={(e) => patch({ note: e.target.value })} />
              </label>
              <label className="flex items-center gap-2">
                <input type="checkbox" role="switch" className="accent-optic" checked={row.enabled !== false}
                  onChange={(e) => patch({ enabled: e.target.checked })} />
                启用模型
              </label>
            </fieldset>
            <div role="status" className={`mt-3 min-h-5 ${error || !result?.ok ? "text-statusDanger" : "text-statusSuccess"}`}>
              {conflict ? "另一窗口已更新配置，确认后请加载最新配置再核对。" : error || result?.text}
            </div>
            <div className="mt-2 flex items-center gap-2 border-t border-hairline pt-3">
              <button type="button" className={secondary} disabled={testing || conflict} onClick={() => void probe()}>
                {testing ? "正在测试…" : "一键测通"}
              </button>
              <Dialog.Close className={secondary + " ml-auto"} type="button">取消</Dialog.Close>
              <button type="submit" disabled={testing} className="rounded-lg bg-optic px-4 py-2 font-semibold text-[var(--control-ink)] disabled:opacity-50">确认</button>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
