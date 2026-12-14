"use client";

import { useEffect, useState } from "react";
import * as Dialog from "@/components/shared/ControlledDialog";
import { Plus, RefreshCw, ShieldCheck, Trash2, X } from "lucide-react";
import { reviewApi } from "@/lib/reviewApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { SeatAliasItem } from "@/types/terminal";

interface SeatAliasAdminModalProps {
  open: boolean;
  prefillPattern?: string;
  onOpenChange: (open: boolean) => void;
  onChanged: () => void;
}

export function SeatAliasAdminModal({
  open,
  prefillPattern,
  onOpenChange,
  onChanged,
}: SeatAliasAdminModalProps) {
  const accessToken = useAuthStore((s) => s.accessToken);
  const authUser = useAuthStore((s) => s.authUser);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [aliases, setAliases] = useState<SeatAliasItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [pattern, setPattern] = useState("");
  const [traderName, setTraderName] = useState("");
  const [tier, setTier] = useState<"S" | "A" | "B">("A");
  const [styleTag, setStyleTag] = useState("");
  const [sharedRisk, setSharedRisk] = useState(false);
  const [note, setNote] = useState("");
  const [saving, setSaving] = useState(false);
  const [backfilling, setBackfilling] = useState(false);
  const [deleteTarget, setDeleteTarget] = useState<SeatAliasItem | null>(null);

  useEffect(() => {
    if (prefillPattern) setPattern(prefillPattern);
  }, [prefillPattern]);

  const loadAliases = () => {
    setLoading(true);
    reviewApi
      .listSeatAliases(false)
      .then((res) => setAliases(res.aliases || []))
      .catch(() => {})
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    if (open) loadAliases();
  }, [open]);

  const isAdmin = authUser?.role === "admin" && Boolean(accessToken);

  const handleCreate = async () => {
    if (!accessToken || !pattern.trim() || !traderName.trim() || saving) {
      pushToast({ title: "请填写营业部关键字与游资/席位别名", tone: "warn" });
      return;
    }
    setSaving(true);
    try {
      await reviewApi.createSeatAlias(accessToken, {
        seat_pattern: pattern.trim(),
        trader_name: traderName.trim(),
        tier,
        style_tag: styleTag.trim(),
        shared_branch_risk: sharedRisk,
        note: note.trim(),
      });
      setPattern("");
      setTraderName("");
      setStyleTag("");
      setNote("");
      pushToast({ title: `已保存席位映射「${traderName.trim()}」`, tone: "success" });
      loadAliases();
      onChanged();
    } catch (err) {
      pushToast({ title: err instanceof Error ? err.message : "保存失败", tone: "danger" });
    } finally {
      setSaving(false);
    }
  };

  const handleToggleActive = async (item: SeatAliasItem) => {
    if (!accessToken) return;
    try {
      await reviewApi.updateSeatAlias(accessToken, item.alias_id, { is_active: !item.is_active });
      loadAliases();
      onChanged();
    } catch (err) {
      pushToast({ title: err instanceof Error ? err.message : "更新失败", tone: "danger" });
    }
  };

  const handleConfirmDelete = async () => {
    if (!accessToken || !deleteTarget) return;
    try {
      await reviewApi.deleteSeatAlias(accessToken, deleteTarget.alias_id);
      pushToast({ title: `已移除「${deleteTarget.trader_name}」规则`, tone: "success" });
      setDeleteTarget(null);
      loadAliases();
      onChanged();
    } catch (err) {
      pushToast({ title: err instanceof Error ? err.message : "删除失败", tone: "danger" });
    }
  };

  const handleBackfill = async () => {
    if (!accessToken || backfilling) return;
    setBackfilling(true);
    try {
      await reviewApi.triggerSeatBackfill(accessToken, 60);
      pushToast({ title: "已触发近 60 日真实龙虎榜回填与重标", tone: "success" });
      onChanged();
    } catch (err) {
      pushToast({ title: err instanceof Error ? err.message : "回填触发失败", tone: "danger" });
    } finally {
      setBackfilling(false);
    }
  };

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/65 backdrop-blur-sm" />
        <Dialog.Content
          aria-describedby={undefined}
          className="glass-surface pgc-pop-in fixed left-1/2 top-1/2 z-50 flex max-h-[86vh] w-[min(680px,calc(100vw-24px))] -translate-x-1/2 -translate-y-1/2 flex-col overflow-hidden rounded-2xl border border-line-strong bg-panel text-xs shadow-2xl outline-none"
        >
          <div className="flex items-center justify-between border-b border-hairline px-4 py-3">
            <Dialog.Title className="flex items-center gap-2 text-sm font-bold text-ink1">
              <ShieldCheck className="h-4 w-4 text-gold" />
              游资席位识别词典与自定义打标
            </Dialog.Title>
            <div className="flex items-center gap-2">
              {isAdmin && (
                <button
                  type="button"
                  onClick={() => void handleBackfill()}
                  disabled={backfilling}
                  className="inline-flex items-center gap-1 rounded border border-optic/45 bg-optic/10 px-2.5 py-1 text-[11px] font-semibold text-optic hover:bg-optic/20 disabled:opacity-50"
                >
                  <RefreshCw className={`h-3 w-3 ${backfilling ? "animate-spin" : ""}`} />
                  回填60日历史
                </button>
              )}
              <Dialog.Close className="rounded-md border border-hairline p-1 text-ink2 hover:bg-subtle">
                <X className="h-4 w-4" />
              </Dialog.Close>
            </div>
          </div>

          <div className="min-h-0 flex-1 space-y-3 overflow-y-auto p-4">
            {isAdmin && (
              <div className="space-y-2 rounded-xl border border-hairline bg-subtle/40 p-3">
                <div className="text-[11px] font-bold text-ink1">新增 / 覆盖席位映射（立即生效）</div>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
                  <input
                    value={pattern}
                    onChange={(e) => setPattern(e.target.value)}
                    placeholder="营业部关键字（如 华泰深圳彩田路）"
                    className="rounded border border-hairline bg-panel px-2 py-1.5 text-ink1 outline-none focus:border-optic sm:col-span-2"
                  />
                  <input
                    value={traderName}
                    onChange={(e) => setTraderName(e.target.value)}
                    placeholder="归属游资名（如 彩田路）"
                    className="rounded border border-hairline bg-panel px-2 py-1.5 text-ink1 outline-none focus:border-optic"
                  />
                </div>
                <div className="grid grid-cols-1 gap-2 sm:grid-cols-4">
                  <select
                    value={tier}
                    onChange={(e) => setTier(e.target.value as "S" | "A" | "B")}
                    className="rounded border border-hairline bg-panel px-2 py-1.5 text-ink1 outline-none focus:border-optic"
                  >
                    <option value="S">S级主力</option>
                    <option value="A">A级活跃</option>
                    <option value="B">B级观察</option>
                  </select>
                  <input
                    value={styleTag}
                    onChange={(e) => setStyleTag(e.target.value)}
                    placeholder="风格标签（如 主线强进攻）"
                    className="rounded border border-hairline bg-panel px-2 py-1.5 text-ink1 outline-none focus:border-optic sm:col-span-2"
                  />
                  <label className="flex cursor-pointer items-center gap-1.5 rounded border border-hairline bg-panel px-2 py-1.5 text-[11px] text-ink2">
                    <input
                      type="checkbox"
                      checked={sharedRisk}
                      onChange={(e) => setSharedRisk(e.target.checked)}
                      className="accent-optic"
                    />
                    混居提示
                  </label>
                </div>
                <div className="flex gap-2">
                  <input
                    value={note}
                    onChange={(e) => setNote(e.target.value)}
                    placeholder="风格说明与席位备注（选填）"
                    className="min-w-0 flex-1 rounded border border-hairline bg-panel px-2 py-1.5 text-ink1 outline-none focus:border-optic"
                  />
                  <button
                    type="button"
                    onClick={() => void handleCreate()}
                    disabled={saving}
                    className="inline-flex shrink-0 items-center gap-1 rounded bg-gold px-3 py-1.5 font-bold text-[var(--gold-ink)] hover:brightness-105 disabled:opacity-50"
                  >
                    <Plus className="h-3.5 w-3.5" />
                    保存映射
                  </button>
                </div>
              </div>
            )}

            {loading ? (
              <div className="py-8 text-center text-ink2">正在读取席位识别规则库...</div>
            ) : (
              <div className="space-y-1.5">
                {aliases.map((a) => (
                  <div
                    key={a.alias_id}
                    className="flex items-center justify-between gap-2 rounded-lg border border-hairline/80 bg-subtle/40 px-3 py-2"
                  >
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="rounded border border-gold/40 bg-gold/15 px-1.5 py-0.5 text-[9.5px] font-bold text-gold">
                          {a.tier}级
                        </span>
                        <span className="font-bold text-ink1">{a.trader_name}</span>
                        <span className="font-mono-num text-[10px] text-optic">
                          {a.seat_pattern}
                        </span>
                        {a.style_tag && <span className="text-[10px] text-ink2">{a.style_tag}</span>}
                      </div>
                      {a.note && <div className="mt-0.5 truncate text-[10px] text-ink2">{a.note}</div>}
                    </div>
                    {isAdmin && (
                      <div className="flex shrink-0 items-center gap-1.5">
                        <button
                          type="button"
                          onClick={() => void handleToggleActive(a)}
                          className={`rounded border px-2 py-0.5 text-[10px] font-semibold ${
                            a.is_active
                              ? "border-up/40 bg-up/15 text-up"
                              : "border-hairline bg-panel text-ink2"
                          }`}
                        >
                          {a.is_active ? "生效中" : "已停用"}
                        </button>
                        <button
                          type="button"
                          onClick={() => setDeleteTarget(a)}
                          className="rounded border border-down/30 p-1 text-down hover:bg-down/15"
                        >
                          <Trash2 className="h-3 w-3" />
                        </button>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>

          {deleteTarget && (
            <div className="flex items-center justify-between gap-2 border-t border-hairline bg-down/10 px-4 py-2.5 text-[11px]">
              <span className="text-ink1">确认删除「{deleteTarget.trader_name} · {deleteTarget.seat_pattern}」吗？</span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => setDeleteTarget(null)}
                  className="rounded border border-hairline bg-panel px-2.5 py-1 text-ink1"
                >
                  取消
                </button>
                <button
                  type="button"
                  onClick={() => void handleConfirmDelete()}
                  className="rounded bg-down px-2.5 py-1 font-bold text-white"
                >
                  确认删除
                </button>
              </div>
            </div>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
