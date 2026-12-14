"use client";

import { useEffect, useState } from "react";
import * as Dialog from "@/components/shared/ControlledDialog";
import { Plus, Trash2, X } from "lucide-react";
import {
  BOOLEAN_FEATURE_KEYS,
  FEATURE_KEY_LABELS,
  isoToLocalDateTimeInput,
  localDateTimeInputToIso,
  parseNonNegativeInt,
  parseQuotaOverrideValue,
  QUOTA_KEY_LABELS,
} from "@/components/admin/adminHelpers";
import type { AdminQuotaOverrideRecord, AdminUserDetailTyped } from "@/components/admin/adminTypes";
import { adminApi } from "@/lib/adminApi";
import { useTerminalStore } from "@/stores/useTerminalStore";

interface EditableOverrideRow {
  quota_key: string;
  value: string;
  expires_at: string;
  reason: string;
}

const QUOTA_KEY_OPTIONS = [
  "ai_calls_per_hour",
  "ai_calls_per_day",
  "max_monitor_rules",
  "max_watchlist",
  "research_pool_monthly",
  "clips_monthly",
  "ashare_basic",
  "public_review",
  "advanced_screener",
  "us_options_basic",
  "us_options_full",
  "priority_compute",
];

function quotaOptionLabel(key: string): string {
  return QUOTA_KEY_LABELS[key] || FEATURE_KEY_LABELS[key] || key;
}

interface UserQuotaOverridesDialogProps {
  open: boolean;
  detail: AdminUserDetailTyped | null;
  onClose: () => void;
  onUpdated: () => Promise<void>;
}

export function UserQuotaOverridesDialog({
  open,
  detail,
  onClose,
  onUpdated,
}: UserQuotaOverridesDialogProps) {
  const pushToast = useTerminalStore((s) => s.pushToast);
  const [overrides, setOverrides] = useState<EditableOverrideRow[]>([]);
  const [validationError, setValidationError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!detail || !open) return;
    const existing = (detail.quota_overrides ?? []).map((ov: AdminQuotaOverrideRecord) => ({
      quota_key: ov.quota_key,
      value: ov.value === undefined || ov.value === null ? "" : String(ov.value),
      expires_at: isoToLocalDateTimeInput(ov.expires_at),
      reason: ov.reason || "",
    }));
    setOverrides(existing);
    setValidationError(null);
  }, [detail, open]);

  if (!detail || !open) return null;

  const handleSaveOverrides = async () => {
    setValidationError(null);
    const payloadOverrides: Array<{
      quota_key: string;
      value: number | boolean;
      expires_at: string | null;
      reason: string;
    }> = [];
    for (const row of overrides) {
      const key = row.quota_key.trim();
      if (!key) {
        const msg = "配额键不能为空";
        setValidationError(msg);
        pushToast({ title: msg, tone: "warn" });
        return;
      }
      const label = quotaOptionLabel(key);
      const parsedValue = parseQuotaOverrideValue(key, row.value);
      if (parsedValue === null) {
        const msg = BOOLEAN_FEATURE_KEYS.has(key)
          ? `${label} 必须选择布尔开关值`
          : "请输入有效的非负整数额度";
        setValidationError(`${label}：${msg}`);
        pushToast({ title: msg, description: `${label} 校验未通过`, tone: "warn" });
        return;
      }
      let expiresIso: string | null = null;
      if (row.expires_at.trim()) {
        expiresIso = localDateTimeInputToIso(row.expires_at);
        if (!expiresIso) {
          const msg = "请输入有效的过期时间";
          setValidationError(`${label}：${msg}`);
          pushToast({ title: msg, tone: "warn" });
          return;
        }
      }
      payloadOverrides.push({
        quota_key: key,
        value: parsedValue,
        expires_at: expiresIso,
        reason: row.reason.trim(),
      });
    }
    setBusy(true);
    try {
      await adminApi.setQuotaOverrides(detail.user_id, { overrides: payloadOverrides });
      pushToast({ title: `已保存 ${detail.username} 临时配额覆盖`, tone: "success" });
      await onUpdated();
      onClose();
    } catch (err) {
      pushToast({
        title: "保存临时配额失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      setBusy(false);
    }
  };

  return (
    <Dialog.Root open={open} onOpenChange={(o) => !o && onClose()}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-[70] bg-black/70 backdrop-blur-sm" />
        <Dialog.Content className="fixed left-1/2 top-1/2 z-[80] max-h-[88vh] w-[94vw] max-w-lg -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-xl border border-hairline bg-panel p-5 text-xs shadow-2xl outline-none">
          <div className="flex items-center justify-between border-b border-hairline pb-3">
            <Dialog.Title className="text-sm font-bold text-ink1">配置临时配额覆盖</Dialog.Title>
            <Dialog.Close asChild>
              <button type="button" aria-label="关闭" className="rounded p-1 text-ink2 hover:bg-subtle hover:text-ink1">
                <X className="h-4 w-4" />
              </button>
            </Dialog.Close>
          </div>

          <div className="mt-4 space-y-3">
            <div className="flex items-center justify-between">
              <span className="text-[11px] text-ink2">保存时将全量替换该用户当前生效的临时配额覆盖列表</span>
              <button
                type="button"
                onClick={() => {
                  setValidationError(null);
                  setOverrides((prev) => [
                    ...prev,
                    { quota_key: "ai_calls_per_day", value: "500", expires_at: "", reason: "" },
                  ]);
                }}
                className="inline-flex items-center gap-1 rounded border border-optic/50 bg-optic/15 px-2 py-1 text-[11px] font-semibold text-optic"
              >
                <Plus className="h-3 w-3" />
                新增覆盖
              </button>
            </div>
            {validationError && (
              <div
                role="alert"
                className="rounded-md border border-up/50 bg-up/10 px-3 py-2 text-[11px] text-up"
              >
                {validationError}
              </div>
            )}
            <div className="space-y-2">
              {overrides.length === 0 ? (
                <div className="rounded-md border border-hairline bg-subtle/50 p-4 text-center text-ink2">
                  当前无临时配额覆盖，点击“保存覆盖”将清空现有覆盖项。
                </div>
              ) : (
                overrides.map((ov, idx) => {
                  const isBooleanKey = BOOLEAN_FEATURE_KEYS.has(ov.quota_key);
                  return (
                    <div key={`${ov.quota_key}-${idx}`} className="subtle-card space-y-2 p-2.5">
                      <div className="grid grid-cols-12 gap-2">
                        <select
                          value={ov.quota_key}
                          onChange={(e) => {
                            const nextKey = e.target.value;
                            setValidationError(null);
                            setOverrides((prev) =>
                              prev.map((r, i) => {
                                if (i !== idx) return r;
                                const nextIsBool = BOOLEAN_FEATURE_KEYS.has(nextKey);
                                let nextVal = r.value;
                                if (nextIsBool) {
                                  nextVal = r.value === "false" ? "false" : "true";
                                } else if (parseNonNegativeInt(r.value) === null) {
                                  nextVal = "500";
                                }
                                return { ...r, quota_key: nextKey, value: nextVal };
                              })
                            );
                          }}
                          className="col-span-5 rounded border border-hairline bg-panel px-2 py-1 text-[11px] text-ink1"
                        >
                          {QUOTA_KEY_OPTIONS.map((k) => (
                            <option key={k} value={k}>
                              {quotaOptionLabel(k)}
                            </option>
                          ))}
                        </select>
                        {isBooleanKey ? (
                          <select
                            aria-label={`${quotaOptionLabel(ov.quota_key)}开关值`}
                            value={ov.value}
                            onChange={(e) => {
                              setValidationError(null);
                              setOverrides((prev) =>
                                prev.map((r, i) => (i === idx ? { ...r, value: e.target.value } : r))
                              );
                            }}
                            className="col-span-3 rounded border border-hairline bg-panel px-2 py-1 text-[11px] text-ink1"
                          >
                            <option value="true">开启</option>
                            <option value="false">关闭</option>
                          </select>
                        ) : (
                          <input
                            value={ov.value}
                            onChange={(e) => {
                              setValidationError(null);
                              setOverrides((prev) =>
                                prev.map((r, i) => (i === idx ? { ...r, value: e.target.value } : r))
                              );
                            }}
                            placeholder="非负整数"
                            className="font-mono-num col-span-3 rounded border border-hairline bg-panel px-2 py-1 text-[11px] text-ink1"
                          />
                        )}
                        <input
                          type="datetime-local"
                          value={ov.expires_at}
                          onChange={(e) => {
                            setValidationError(null);
                            setOverrides((prev) =>
                              prev.map((r, i) => (i === idx ? { ...r, expires_at: e.target.value } : r))
                            );
                          }}
                          className="font-mono-num col-span-3 rounded border border-hairline bg-panel px-1.5 py-1 text-[10px] text-ink1"
                        />
                        <button
                          type="button"
                          onClick={() => {
                            setValidationError(null);
                            setOverrides((prev) => prev.filter((_, i) => i !== idx));
                          }}
                          aria-label="删除配额覆盖"
                          className="col-span-1 flex items-center justify-center rounded border border-hairline bg-panel text-ink2 hover:text-up"
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                      </div>
                      <input
                        value={ov.reason}
                        onChange={(e) =>
                          setOverrides((prev) =>
                            prev.map((r, i) => (i === idx ? { ...r, reason: e.target.value } : r))
                          )
                        }
                        placeholder="覆盖原因备注"
                        className="w-full rounded border border-hairline bg-panel px-2 py-1 text-[11px] text-ink1"
                      />
                    </div>
                  );
                })
              )}
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button type="button" onClick={onClose} className="rounded-md border border-hairline bg-subtle px-3 py-1.5 text-ink2">
                取消
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleSaveOverrides()}
                className="rounded-md bg-optic px-4 py-1.5 font-semibold text-[var(--control-ink)]"
              >
                {busy ? "保存中..." : "保存覆盖"}
              </button>
            </div>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
