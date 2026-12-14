"use client";

import { useCallback, useEffect, useState } from "react";
import * as Dialog from "@/components/shared/ControlledDialog";
import { Check, Pencil, Plus, RefreshCw, ShieldCheck, Trash2, X } from "lucide-react";
import type { ApiUsUniverseSymbolItem } from "@pgc-ai/api-contract";
import { useAuthRedirect } from "@/hooks/useAuthRedirect";
import { ApiError } from "@/lib/httpClient";
import { usApi } from "@/lib/usApi";
import { parseSortOrderInput } from "@/lib/usLabHelpers";
import { isValidOccUnderlying, normalizeOccUnderlying } from "@/lib/usOptionsHelpers";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

export function UsAdminUniversePanel() {
  const accessToken = useAuthStore((s) => s.accessToken);
  const authUser = useAuthStore((s) => s.authUser);
  const clearAuth = useAuthStore((s) => s.clearAuth);
  const setUsUniverse = useTerminalStore((s) => s.setUsUniverse);
  const setSettingsModalOpen = useTerminalStore((s) => s.setSettingsModalOpen);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const redirectToLogin = useAuthRedirect();

  const [items, setItems] = useState<ApiUsUniverseSymbolItem[]>([]);
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);

  // Add form state
  const [newSymbol, setNewSymbol] = useState("");
  const [newNameCn, setNewNameCn] = useState("");
  const [newAssetClass, setNewAssetClass] = useState<"EQUITY" | "ETF">("EQUITY");
  const [newSector, setNewSector] = useState("");
  const [newSortOrder, setNewSortOrder] = useState("100");

  // Inline edit state
  const [editingSymbol, setEditingSymbol] = useState<string | null>(null);
  const [editNameCn, setEditNameCn] = useState("");
  const [editAssetClass, setEditAssetClass] = useState<"EQUITY" | "ETF">("EQUITY");
  const [editSector, setEditSector] = useState("");
  const [editSortOrder, setEditSortOrder] = useState("100");

  // Radix delete confirmation state
  const [deleteTarget, setDeleteTarget] = useState<ApiUsUniverseSymbolItem | null>(null);

  const isAdmin = authUser?.role === "admin";

  const handleAuthError = useCallback(
    (err: unknown, fallbackTitle: string) => {
      if (err instanceof ApiError && err.status === 401) {
        clearAuth();
        setSettingsModalOpen(false);
        redirectToLogin("登录状态已过期，请重新登录管理员账户");
        return;
      }
      if (err instanceof ApiError && err.status === 403) {
        pushToast({
          title: "权限不足",
          description: "仅系统管理员可维护美股精锐池标的",
          tone: "danger",
        });
        return;
      }
      pushToast({
        title: fallbackTitle,
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    },
    [clearAuth, pushToast, redirectToLogin, setSettingsModalOpen]
  );

  const refreshAll = useCallback(async () => {
    setLoading(true);
    try {
      const [allItems, enabledItems] = await Promise.all([
        usApi.universe(true),
        usApi.universe(false),
      ]);
      setItems(allItems);
      setUsUniverse(enabledItems);
    } catch (err) {
      handleAuthError(err, "加载美股精锐池失败");
    } finally {
      setLoading(false);
    }
  }, [handleAuthError, setUsUniverse]);

  useEffect(() => {
    if (!isAdmin) return;
    void refreshAll();
  }, [isAdmin, refreshAll]);

  if (!isAdmin) return null;

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!accessToken) {
      setSettingsModalOpen(false);
      redirectToLogin("请登录管理员账户");
      return;
    }
    const sym = normalizeOccUnderlying(newSymbol);
    const name = newNameCn.trim();
    if (!sym || sym.startsWith("O:") || !isValidOccUnderlying(sym)) {
      pushToast({
        title: "标的代码格式无效",
        description: "请输入 1-6 位纯字母美股代码（如 NVDA、BRK.B）",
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
      await usApi.createUniverseSymbol(accessToken, {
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
      await refreshAll();
    } catch (err) {
      handleAuthError(err, "新增精锐池标的失败");
    } finally {
      setBusy(false);
    }
  };

  const handleToggleEnabled = async (item: ApiUsUniverseSymbolItem) => {
    if (!accessToken) return;
    setBusy(true);
    try {
      await usApi.patchUniverseSymbol(accessToken, item.symbol, {
        enabled: !(item.enabled ?? true),
      });
      pushToast({
        title: `${item.symbol} 已${item.enabled ?? true ? "停用" : "启用"}`,
        tone: "info",
      });
      await refreshAll();
    } catch (err) {
      handleAuthError(err, "切换标的启用状态失败");
    } finally {
      setBusy(false);
    }
  };

  const handleStartEdit = (item: ApiUsUniverseSymbolItem) => {
    setEditingSymbol(item.symbol);
    setEditNameCn(item.name_cn);
    setEditAssetClass(item.asset_class === "ETF" ? "ETF" : "EQUITY");
    setEditSector(item.sector || "");
    setEditSortOrder(String(item.sort_order ?? 100));
  };

  const handleSaveEdit = async (symbol: string) => {
    if (!accessToken) {
      setSettingsModalOpen(false);
      redirectToLogin("请登录管理员账户");
      return;
    }
    if (!editNameCn.trim()) {
      pushToast({ title: "中文名称不能为空", tone: "warn" });
      return;
    }
    setBusy(true);
    try {
      await usApi.patchUniverseSymbol(accessToken, symbol, {
        name_cn: editNameCn.trim(),
        asset_class: editAssetClass,
        sector: editSector.trim(),
        sort_order: parseSortOrderInput(editSortOrder),
      });
      setEditingSymbol(null);
      pushToast({ title: `已更新 ${symbol} 信息`, tone: "success" });
      await refreshAll();
    } catch (err) {
      handleAuthError(err, "更新标的信息失败");
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmDelete = async () => {
    if (!accessToken || !deleteTarget) return;
    setBusy(true);
    try {
      await usApi.deleteUniverseSymbol(accessToken, deleteTarget.symbol);
      pushToast({ title: `已移除精锐池标的：${deleteTarget.symbol}`, tone: "info" });
      setDeleteTarget(null);
      await refreshAll();
    } catch (err) {
      handleAuthError(err, "移除标的失败");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-3 text-xs">
      <div className="subtle-card flex items-center justify-between px-3 py-2">
        <div className="flex items-center gap-1.5">
          <ShieldCheck className="h-3.5 w-3.5 text-gold" />
          <span className="font-semibold text-ink1">美股精锐池管理员维护（共 {items.length} 只）</span>
        </div>
        <button
          type="button"
          disabled={loading}
          onClick={() => void refreshAll()}
          className="inline-flex items-center gap-1 rounded border border-hairline bg-panel px-2 py-1 text-[11px] text-ink2 hover:border-optic hover:text-ink1"
        >
          <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} />
          刷新
        </button>
      </div>

      {/* Add / Upsert Form */}
      <form onSubmit={handleCreate} className="subtle-card space-y-2 p-2.5">
        <div className="font-semibold text-ink1">新增或覆盖精锐池标的</div>
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-5">
          <input
            value={newSymbol}
            onChange={(e) => setNewSymbol(e.target.value.toUpperCase())}
            placeholder="代码如 AVGO"
            aria-label="新增标的代码"
            className="font-mono-num rounded border border-hairline bg-panel px-2 py-1 text-xs text-ink1 outline-none focus:border-optic"
          />
          <input
            value={newNameCn}
            onChange={(e) => setNewNameCn(e.target.value)}
            placeholder="中文简称"
            aria-label="新增标的中文简称"
            className="rounded border border-hairline bg-panel px-2 py-1 text-xs text-ink1 outline-none focus:border-optic"
          />
          <select
            aria-label="新增标的类别"
            value={newAssetClass}
            onChange={(e) => setNewAssetClass(e.target.value === "ETF" ? "ETF" : "EQUITY")}
            className="rounded border border-hairline bg-panel px-2 py-1 text-xs text-ink1 outline-none focus:border-optic"
          >
            <option value="EQUITY">个股</option>
            <option value="ETF">指数ETF</option>
          </select>
          <input
            value={newSector}
            onChange={(e) => setNewSector(e.target.value)}
            placeholder="赛道标签"
            aria-label="新增标的赛道"
            className="rounded border border-hairline bg-panel px-2 py-1 text-xs text-ink1 outline-none focus:border-optic"
          />
          <div className="flex items-center gap-1">
            <input
              type="number"
              min={0}
              max={9999}
              value={newSortOrder}
              onChange={(e) => setNewSortOrder(e.target.value)}
              placeholder="排序"
              aria-label="新增标的排序"
              className="font-mono-num w-14 rounded border border-hairline bg-panel px-1.5 py-1 text-xs text-ink1 outline-none focus:border-optic"
            />
            <button
              type="submit"
              disabled={busy}
              className="inline-flex flex-1 items-center justify-center gap-1 rounded-[5px] bg-optic px-2 py-1 font-semibold text-[var(--control-ink)] hover:opacity-90 disabled:opacity-50"
            >
              <Plus className="h-3 w-3" />
              新增
            </button>
          </div>
        </div>
      </form>

      {/* Universe Table */}
      <div className="max-h-64 overflow-auto rounded-[6px] border border-hairline bg-subtle/40">
        <table className="w-full border-collapse text-[11px]">
          <thead className="sticky top-0 z-10 border-b border-hairline bg-rail text-ink2">
            <tr>
              <th className="px-2 py-1.5 text-left">代码</th>
              <th className="px-2 py-1.5 text-left">简称</th>
              <th className="px-2 py-1.5 text-left">类别</th>
              <th className="px-2 py-1.5 text-left">赛道</th>
              <th className="px-2 py-1.5 text-right">排序</th>
              <th className="px-2 py-1.5 text-center">状态</th>
              <th className="px-2 py-1.5 text-center">操作</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-hairline/60">
            {items.map((item) => {
              const isEditing = editingSymbol === item.symbol;
              const enabled = item.enabled ?? true;
              return (
                <tr key={item.symbol} className={!enabled ? "opacity-60" : ""}>
                  <td className="font-mono-num px-2 py-1.5 font-bold text-ink1">{item.symbol}</td>
                  <td className="px-2 py-1.5">
                    {isEditing ? (
                      <input
                        value={editNameCn}
                        onChange={(e) => setEditNameCn(e.target.value)}
                        className="w-24 rounded border border-optic bg-panel px-1.5 py-0.5 text-ink1 outline-none"
                      />
                    ) : (
                      item.name_cn
                    )}
                  </td>
                  <td className="px-2 py-1.5">
                    {isEditing ? (
                      <select
                        value={editAssetClass}
                        onChange={(e) => setEditAssetClass(e.target.value === "ETF" ? "ETF" : "EQUITY")}
                        className="rounded border border-optic bg-panel px-1 py-0.5 text-ink1 outline-none"
                      >
                        <option value="EQUITY">个股</option>
                        <option value="ETF">ETF</option>
                      </select>
                    ) : (
                      <span>{item.asset_class === "ETF" ? "ETF" : "个股"}</span>
                    )}
                  </td>
                  <td className="px-2 py-1.5 text-ink2">
                    {isEditing ? (
                      <input
                        value={editSector}
                        onChange={(e) => setEditSector(e.target.value)}
                        className="w-20 rounded border border-optic bg-panel px-1.5 py-0.5 text-ink1 outline-none"
                      />
                    ) : (
                      item.sector || "--"
                    )}
                  </td>
                  <td className="font-mono-num px-2 py-1.5 text-right">
                    {isEditing ? (
                      <input
                        type="number"
                        min={0}
                        max={9999}
                        value={editSortOrder}
                        onChange={(e) => setEditSortOrder(e.target.value)}
                        className="font-mono-num w-12 rounded border border-optic bg-panel px-1 py-0.5 text-right text-ink1 outline-none"
                      />
                    ) : (
                      item.sort_order ?? 100
                    )}
                  </td>
                  <td className="px-2 py-1.5 text-center">
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleToggleEnabled(item)}
                      className={`rounded border px-1.5 py-0.5 text-[10px] font-semibold ${
                        enabled
                          ? "border-statusSuccess/35 bg-statusSuccess/15 text-ink1"
                          : "border-hairline bg-subtle text-ink2"
                      }`}
                    >
                      {enabled ? "已启用" : "已停用"}
                    </button>
                  </td>
                  <td className="px-2 py-1.5 text-center">
                    <div className="inline-flex items-center gap-1">
                      {isEditing ? (
                        <>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => void handleSaveEdit(item.symbol)}
                            title="保存修改"
                            className="rounded border border-optic bg-optic/15 p-0.5 text-optic"
                          >
                            <Check className="h-3 w-3" />
                          </button>
                          <button
                            type="button"
                            onClick={() => setEditingSymbol(null)}
                            title="取消编辑"
                            className="rounded border border-hairline bg-panel p-0.5 text-ink2"
                          >
                            <X className="h-3 w-3" />
                          </button>
                        </>
                      ) : (
                        <>
                          <button
                            type="button"
                            onClick={() => handleStartEdit(item)}
                            title="编辑标的"
                            className="rounded border border-hairline bg-panel p-0.5 text-ink2 hover:border-optic hover:text-optic"
                          >
                            <Pencil className="h-3 w-3" />
                          </button>
                          <button
                            type="button"
                            onClick={() => setDeleteTarget(item)}
                            title="删除标的"
                            className="rounded border border-hairline bg-panel p-0.5 text-ink2 hover:border-up hover:text-up"
                          >
                            <Trash2 className="h-3 w-3" />
                          </button>
                        </>
                      )}
                    </div>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {/* Radix Delete Confirmation Dialog */}
      <Dialog.Root open={deleteTarget !== null} onOpenChange={(o) => !o && setDeleteTarget(null)}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm" />
          <Dialog.Content className="fixed left-1/2 top-28 z-[60] w-[90vw] max-w-sm -translate-x-1/2 rounded-[6px] border border-hairline bg-panel p-4 text-xs shadow-2xl outline-none">
            <Dialog.Title className="text-sm font-bold text-ink1">
              确认移除美股精锐池标的
            </Dialog.Title>
            <p className="mt-2 text-[11.5px] text-ink2">
              确定要从核心精锐池移除{" "}
              <b className="font-mono-num text-ink1">
                {deleteTarget?.symbol} ({deleteTarget?.name_cn})
              </b>{" "}
              吗？移除后看盘列表与全局搜索将同步更新。
            </p>
            <div className="mt-4 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setDeleteTarget(null)}
                className="rounded border border-hairline bg-subtle px-3 py-1.5 text-ink2 hover:text-ink1"
              >
                取消
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleConfirmDelete()}
                className="rounded bg-up px-3 py-1.5 font-semibold text-white hover:opacity-90 disabled:opacity-50"
              >
                {busy ? "移除中..." : "确认删除"}
              </button>
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}
