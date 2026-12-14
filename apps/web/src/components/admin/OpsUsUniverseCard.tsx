"use client";

import { useCallback, useEffect, useState } from "react";
import * as Dialog from "@/components/shared/ControlledDialog";
import { Check, Globe, Pencil, Plus, RefreshCw, Trash2, X } from "lucide-react";
import type { ApiUsUniverseSymbolItem } from "@pgc-ai/api-contract";
import { adminApi } from "@/lib/adminApi";
import { parseSortOrderInput } from "@/lib/usLabHelpers";
import { isValidOccUnderlying, normalizeOccUnderlying } from "@/lib/usOptionsHelpers";
import { useTerminalStore } from "@/stores/useTerminalStore";

interface OpsUsUniverseCardProps {
  onMutated?: () => Promise<void>;
}

export function OpsUsUniverseCard({ onMutated }: OpsUsUniverseCardProps) {
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [items, setItems] = useState<ApiUsUniverseSymbolItem[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);

  const [newSymbol, setNewSymbol] = useState("");
  const [newNameCn, setNewNameCn] = useState("");
  const [newAssetClass, setNewAssetClass] = useState<"EQUITY" | "ETF">("EQUITY");
  const [newSector, setNewSector] = useState("");
  const [newSortOrder, setNewSortOrder] = useState("100");

  const [editingSymbol, setEditingSymbol] = useState<string | null>(null);
  const [editNameCn, setEditNameCn] = useState("");
  const [editAssetClass, setEditAssetClass] = useState<"EQUITY" | "ETF">("EQUITY");
  const [editSector, setEditSector] = useState("");
  const [editSortOrder, setEditSortOrder] = useState("100");

  const [deleteTarget, setDeleteTarget] = useState<ApiUsUniverseSymbolItem | null>(null);

  const loadUniverse = useCallback(async () => {
    setLoading(true);
    try {
      const res = await adminApi.listUsUniverse(true);
      setItems(res.items ?? res.symbols ?? []);
    } catch (err) {
      pushToast({
        title: "加载美股精锐池失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      setLoading(false);
    }
  }, [pushToast]);

  useEffect(() => {
    void loadUniverse();
  }, [loadUniverse]);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    const sym = normalizeOccUnderlying(newSymbol);
    const name = newNameCn.trim();
    if (!sym || sym.startsWith("O:") || !isValidOccUnderlying(sym)) {
      pushToast({
        title: "美股代码格式无效",
        description: "请输入 1-6 位字母代码（如 NVDA、BRK.B）",
        tone: "warn",
      });
      return;
    }
    if (!name) {
      pushToast({ title: "请输入中文简称", tone: "warn" });
      return;
    }
    setBusy(true);
    try {
      await adminApi.upsertUsUniverse({
        symbol: sym,
        name_cn: name,
        asset_class: newAssetClass,
        sector: newSector.trim(),
        sort_order: parseSortOrderInput(newSortOrder),
        enabled: true,
      });
      setNewSymbol("");
      setNewNameCn("");
      setNewSector("");
      setNewSortOrder("100");
      pushToast({ title: `已保存美股精锐池标的：${sym}`, tone: "success" });
      await loadUniverse();
      if (onMutated) await onMutated();
    } catch (err) {
      pushToast({
        title: "新增精锐池标的失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      setBusy(false);
    }
  };

  const handleToggleEnabled = async (item: ApiUsUniverseSymbolItem) => {
    setBusy(true);
    try {
      await adminApi.patchUsUniverse(item.symbol, { enabled: !(item.enabled ?? true) });
      pushToast({
        title: `${item.symbol} 已${(item.enabled ?? true) ? "停用" : "启用"}`,
        tone: "info",
      });
      await loadUniverse();
      if (onMutated) await onMutated();
    } catch (err) {
      pushToast({
        title: "更新标的启用状态失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      setBusy(false);
    }
  };

  const handleSaveEdit = async (symbol: string) => {
    if (!editNameCn.trim()) {
      pushToast({ title: "中文简称不能为空", tone: "warn" });
      return;
    }
    setBusy(true);
    try {
      await adminApi.patchUsUniverse(symbol, {
        name_cn: editNameCn.trim(),
        asset_class: editAssetClass,
        sector: editSector.trim(),
        sort_order: parseSortOrderInput(editSortOrder),
      });
      setEditingSymbol(null);
      pushToast({ title: `已更新 ${symbol}`, tone: "success" });
      await loadUniverse();
      if (onMutated) await onMutated();
    } catch (err) {
      pushToast({
        title: "保存标的信息失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    setBusy(true);
    try {
      await adminApi.deleteUsUniverse(deleteTarget.symbol);
      pushToast({ title: `已移除美股标的 ${deleteTarget.symbol}`, tone: "info" });
      setDeleteTarget(null);
      await loadUniverse();
      if (onMutated) await onMutated();
    } catch (err) {
      pushToast({
        title: "删除美股标的失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="panel-card space-y-3 p-4 text-xs">
      <div className="flex items-center justify-between border-b border-hairline pb-2.5">
        <div className="flex items-center gap-2">
          <Globe className="h-4 w-4 text-optic" />
          <h2 className="text-sm font-bold text-ink1">美股核心精锐池维护（共 {items.length} 只）</h2>
        </div>
        <button
          type="button"
          disabled={loading}
          onClick={() => void loadUniverse()}
          className="inline-flex items-center gap-1 rounded-md border border-hairline bg-subtle px-2.5 py-1 text-ink1 hover:border-optic"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
          刷新
        </button>
      </div>

      <form
        onSubmit={(e) => void handleCreate(e)}
        className="subtle-card grid grid-cols-2 gap-2 p-2.5 sm:grid-cols-6"
      >
        <input
          value={newSymbol}
          onChange={(e) => setNewSymbol(e.target.value.toUpperCase())}
          placeholder="代码如 AVGO"
          aria-label="美股代码"
          className="font-mono-num rounded border border-hairline bg-panel px-2 py-1 text-ink1"
        />
        <input
          value={newNameCn}
          onChange={(e) => setNewNameCn(e.target.value)}
          placeholder="中文简称"
          aria-label="中文简称"
          className="rounded border border-hairline bg-panel px-2 py-1 text-ink1"
        />
        <select
          aria-label="资产类别"
          value={newAssetClass}
          onChange={(e) => setNewAssetClass(e.target.value === "ETF" ? "ETF" : "EQUITY")}
          className="rounded border border-hairline bg-panel px-2 py-1 text-ink1"
        >
          <option value="EQUITY">个股</option>
          <option value="ETF">指数ETF</option>
        </select>
        <input
          value={newSector}
          onChange={(e) => setNewSector(e.target.value)}
          placeholder="赛道标签"
          aria-label="赛道标签"
          className="rounded border border-hairline bg-panel px-2 py-1 text-ink1"
        />
        <input
          type="number"
          min={0}
          max={9999}
          value={newSortOrder}
          onChange={(e) => setNewSortOrder(e.target.value)}
          placeholder="排序"
          aria-label="排序权重"
          className="font-mono-num rounded border border-hairline bg-panel px-2 py-1 text-ink1"
        />
        <button
          type="submit"
          disabled={busy}
          className="inline-flex items-center justify-center gap-1 rounded bg-optic px-3 py-1 font-semibold text-[var(--control-ink)] hover:opacity-90 disabled:opacity-50"
        >
          <Plus className="h-3.5 w-3.5" />
          保存标的
        </button>
      </form>

      <div className="max-h-72 overflow-auto rounded-lg border border-hairline">
        <table className="w-full border-collapse text-[11px]">
          <thead className="sticky top-0 border-b border-hairline bg-rail text-left text-ink2">
            <tr>
              <th className="px-3 py-2">代码</th>
              <th className="px-3 py-2">简称</th>
              <th className="px-3 py-2">类别</th>
              <th className="px-3 py-2">赛道</th>
              <th className="px-3 py-2 text-right">排序</th>
              <th className="px-3 py-2 text-center">状态</th>
              <th className="px-3 py-2 text-right">操作</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-hairline/60">
            {items.length === 0 ? (
              <tr>
                <td colSpan={7} className="py-6 text-center text-ink2">
                  暂无美股精锐池标的
                </td>
              </tr>
            ) : (
              items.map((item) => {
                const isEditing = editingSymbol === item.symbol;
                const enabled = item.enabled ?? true;
                return (
                  <tr key={item.symbol} className={!enabled ? "opacity-60" : ""}>
                    <td className="font-mono-num px-3 py-1.5 font-bold text-ink1">{item.symbol}</td>
                    <td className="px-3 py-1.5">
                      {isEditing ? (
                        <input
                          value={editNameCn}
                          onChange={(e) => setEditNameCn(e.target.value)}
                          className="w-24 rounded border border-optic bg-panel px-1.5 py-0.5 text-ink1"
                        />
                      ) : (
                        item.name_cn
                      )}
                    </td>
                    <td className="px-3 py-1.5">
                      {isEditing ? (
                        <select
                          value={editAssetClass}
                          onChange={(e) => setEditAssetClass(e.target.value === "ETF" ? "ETF" : "EQUITY")}
                          className="rounded border border-optic bg-panel px-1 py-0.5 text-ink1"
                        >
                          <option value="EQUITY">个股</option>
                          <option value="ETF">ETF</option>
                        </select>
                      ) : (
                        <span>{item.asset_class === "ETF" ? "ETF" : "个股"}</span>
                      )}
                    </td>
                    <td className="px-3 py-1.5 text-ink2">
                      {isEditing ? (
                        <input
                          value={editSector}
                          onChange={(e) => setEditSector(e.target.value)}
                          className="w-20 rounded border border-optic bg-panel px-1.5 py-0.5 text-ink1"
                        />
                      ) : (
                        item.sector || "--"
                      )}
                    </td>
                    <td className="font-mono-num px-3 py-1.5 text-right">
                      {isEditing ? (
                        <input
                          type="number"
                          min={0}
                          max={9999}
                          value={editSortOrder}
                          onChange={(e) => setEditSortOrder(e.target.value)}
                          className="font-mono-num w-14 rounded border border-optic bg-panel px-1 py-0.5 text-right text-ink1"
                        />
                      ) : (
                        (item.sort_order ?? 100)
                      )}
                    </td>
                    <td className="px-3 py-1.5 text-center">
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void handleToggleEnabled(item)}
                        className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${
                          enabled
                            ? "border-down/40 bg-down/15 text-down"
                            : "border-hairline bg-subtle text-ink2"
                        }`}
                      >
                        {enabled ? "已启用" : "已停用"}
                      </button>
                    </td>
                    <td className="px-3 py-1.5 text-right">
                      <div className="inline-flex items-center gap-1">
                        {isEditing ? (
                          <>
                            <button
                              type="button"
                              onClick={() => void handleSaveEdit(item.symbol)}
                              title="保存"
                              className="rounded border border-optic bg-optic/15 p-1 text-optic"
                            >
                              <Check className="h-3 w-3" />
                            </button>
                            <button
                              type="button"
                              onClick={() => setEditingSymbol(null)}
                              title="取消"
                              className="rounded border border-hairline bg-panel p-1 text-ink2"
                            >
                              <X className="h-3 w-3" />
                            </button>
                          </>
                        ) : (
                          <>
                            <button
                              type="button"
                              onClick={() => {
                                setEditingSymbol(item.symbol);
                                setEditNameCn(item.name_cn);
                                setEditAssetClass(item.asset_class === "ETF" ? "ETF" : "EQUITY");
                                setEditSector(item.sector || "");
                                setEditSortOrder(String(item.sort_order ?? 100));
                              }}
                              title="编辑"
                              className="rounded border border-hairline bg-panel p-1 text-ink2 hover:border-optic hover:text-optic"
                            >
                              <Pencil className="h-3 w-3" />
                            </button>
                            <button
                              type="button"
                              onClick={() => setDeleteTarget(item)}
                              title="移除"
                              className="rounded border border-hairline bg-panel p-1 text-ink2 hover:border-up hover:text-up"
                            >
                              <Trash2 className="h-3 w-3" />
                            </button>
                          </>
                        )}
                      </div>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>

      <Dialog.Root open={deleteTarget !== null} onOpenChange={(o) => !o && setDeleteTarget(null)}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-50 bg-black/65 backdrop-blur-sm" />
          <Dialog.Content className="fixed left-1/2 top-1/2 z-[60] w-[92vw] max-w-sm -translate-x-1/2 -translate-y-1/2 rounded-xl border border-hairline bg-panel p-5 text-xs shadow-2xl outline-none">
            <Dialog.Title className="text-sm font-bold text-ink1">确认移除美股标的</Dialog.Title>
            <p className="mt-2 text-ink2">
              确定移除{" "}
              <b className="font-mono-num text-ink1">
                {deleteTarget?.symbol} ({deleteTarget?.name_cn})
              </b>{" "}
              吗？
            </p>
            <div className="mt-4 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setDeleteTarget(null)}
                className="rounded-md border border-hairline bg-subtle px-3 py-1.5 text-ink2"
              >
                取消
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleConfirmDelete()}
                className="rounded-md bg-up px-4 py-1.5 font-semibold text-white"
              >
                {busy ? "移除中..." : "确认删除"}
              </button>
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </section>
  );
}
