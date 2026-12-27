"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { useCallback, useEffect, useRef, useState } from "react";
import { useSearchParams } from "next/navigation";
import * as Dialog from "@/components/shared/ControlledDialog";
import { Archive, Megaphone, Pencil, Plus, RefreshCw, Search, Send, Trash2 } from "lucide-react";
import type { ApiAdminAnnouncementItem } from "@pgc-ai/api-contract";
import {
  ANNOUNCEMENT_KIND_LABELS,
  ANNOUNCEMENT_SEVERITY_LABELS,
  ANNOUNCEMENT_STATUS_LABELS,
  fmtDateTime,
  fmtSafeInt,
  labelOf,
  PLAN_LABELS,
} from "@/components/admin/adminHelpers";
import { AnnouncementFormDialog } from "@/components/admin/AnnouncementFormDialog";
import { adminApi } from "@/lib/adminApi";
import { useTerminalStore } from "@/stores/useTerminalStore";

const ANN_LIMIT = 30;

export function AnnouncementsPanel() {
  const pushToast = useTerminalStore((s) => s.pushToast);
  const searchParams = useSearchParams();

  const [status, setStatus] = useState(() => searchParams?.get("status")?.trim() ?? "");
  const [kind, setKind] = useState(() => searchParams?.get("kind")?.trim() ?? "");
  const [q, setQ] = useState(() => searchParams?.get("q")?.trim() ?? "");
  const [offset, setOffset] = useState(0);

  const [items, setItems] = useState<ApiAdminAnnouncementItem[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);

  const [formOpen, setFormOpen] = useState(false);
  const [editing, setEditing] = useState<ApiAdminAnnouncementItem | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<ApiAdminAnnouncementItem | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);
  const mountedRef = useRef(true);
  const seqRef = useRef(0);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      seqRef.current += 1;
    };
  }, []);

  const loadAnnouncements = useCallback(async () => {
    const seq = ++seqRef.current;
    setLoading(true);
    try {
      const res = await adminApi.listAnnouncements({
        status: status || undefined,
        kind: kind || undefined,
        q: q.trim() || undefined,
        limit: ANN_LIMIT,
        offset,
      });
      if (!mountedRef.current || seq !== seqRef.current) return;
      setItems(res.items ?? res.announcements ?? []);
      setTotal(res.total ?? 0);
    } catch (err) {
      if (!mountedRef.current || seq !== seqRef.current) return;
      pushToast({
        title: "加载系统公告失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      if (mountedRef.current && seq === seqRef.current) setLoading(false);
    }
  }, [kind, offset, pushToast, q, status]);

  useEffect(() => {
    void loadAnnouncements();
    return () => {
      seqRef.current += 1;
    };
  }, [loadAnnouncements]);

  const handleToggleStatus = async (item: ApiAdminAnnouncementItem) => {
    const nextStatus = item.status === "PUBLISHED" ? "ARCHIVED" : "PUBLISHED";
    setBusyId(item.announcement_id);
    try {
      await adminApi.updateAnnouncement(item.announcement_id, { status: nextStatus });
      if (!mountedRef.current) return;
      pushToast({
        title: nextStatus === "PUBLISHED" ? "公告已上线发布" : "公告已下线归档",
        tone: "success",
      });
      await loadAnnouncements();
    } catch (err) {
      if (!mountedRef.current) return;
      pushToast({
        title: "切换公告状态失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      if (mountedRef.current) setBusyId(null);
    }
  };

  const handleConfirmDelete = async () => {
    if (!deleteTarget) return;
    setBusyId(deleteTarget.announcement_id);
    try {
      await adminApi.deleteAnnouncement(deleteTarget.announcement_id);
      if (!mountedRef.current) return;
      pushToast({ title: `已删除公告「${deleteTarget.title}」`, tone: "info" });
      setDeleteTarget(null);
      await loadAnnouncements();
    } catch (err) {
      if (!mountedRef.current) return;
      pushToast({
        title: "删除公告失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      if (mountedRef.current) setBusyId(null);
    }
  };

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={loading}
            onClick={() => void loadAnnouncements()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-hairline bg-panel px-3 py-1.5 text-xs text-ink1 hover:border-optic"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            刷新
          </button>
          <button
            type="button"
            onClick={() => {
              setEditing(null);
              setFormOpen(true);
            }}
            className="inline-flex items-center gap-1.5 rounded-[5px] bg-optic px-3.5 py-1.5 text-xs font-semibold text-[var(--control-ink)] hover:opacity-90"
          >
            <Plus className="h-3.5 w-3.5" />
            新建公告
          </button>
        </div>
      </div>

      {/* Filters */}
      <div className="panel-card grid grid-cols-1 gap-2.5 p-3 sm:grid-cols-3">
        <div className="relative">
          <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-ink2" />
          <input
            value={q}
            onChange={(e) => {
              setQ(e.target.value);
              setOffset(0);
            }}
            placeholder="搜索标题或正文内容"
            className="w-full rounded-md border border-hairline bg-subtle py-1.5 pl-8 pr-2.5 text-xs text-ink1"
          />
        </div>
        <PrecisionSelect
          variant="compact"
          aria-label="筛选公告形式"
          value={kind}
          onChange={(nextValue) => {
            setKind(nextValue);
            setOffset(0);
          }}
          options={[["", "全部形式"], ["BANNER", "顶栏横幅"], ["INBOX", "站内信"]]}
        />
        <PrecisionSelect
          variant="compact"
          aria-label="筛选发布状态"
          value={status}
          onChange={(nextValue) => {
            setStatus(nextValue);
            setOffset(0);
          }}
          options={[["", "全部状态"], ["PUBLISHED", "已发布"], ["DRAFT", "草稿"], ["ARCHIVED", "已下线"]]}
        />
      </div>

      {/* Table */}
      <div className="panel-card overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-xs">
            <thead className="border-b border-hairline bg-rail text-left text-[11px] text-ink2">
              <tr>
                <th className="px-3.5 py-2.5">标题与摘要</th>
                <th className="px-3.5 py-2.5">形式 / 级别</th>
                <th className="px-3.5 py-2.5">目标群体</th>
                <th className="px-3.5 py-2.5">状态</th>
                <th className="px-3.5 py-2.5 text-right">已读数</th>
                <th className="px-3.5 py-2.5">排期</th>
                <th className="px-3.5 py-2.5 text-right">操作</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-hairline/60">
              {items.length === 0 ? (
                <tr>
                  <td colSpan={7} className="py-10 text-center text-ink2">
                    {loading ? "正在加载公告..." : "暂无系统公告"}
                  </td>
                </tr>
              ) : (
                items.map((item) => {
                  const targets = item.target_plans ?? [];
                  return (
                    <tr key={item.announcement_id} className="hover:bg-subtle/40">
                      <td className="max-w-xs px-3.5 py-2.5">
                        <div className="flex items-center gap-1.5 font-semibold text-ink1">
                          <Megaphone className="h-3.5 w-3.5 shrink-0 text-optic" />
                          <span className="truncate">{item.title}</span>
                        </div>
                        <div className="mt-0.5 truncate text-[11px] text-ink2">{item.content}</div>
                      </td>
                      <td className="px-3.5 py-2.5">
                        <div className="text-ink1">{labelOf(ANNOUNCEMENT_KIND_LABELS, item.kind)}</div>
                        <div
                          className={`text-[11px] font-semibold ${
                            item.severity === "IMPORTANT"
                              ? "text-up"
                              : item.severity === "WARN"
                              ? "text-gold"
                              : "text-optic"
                          }`}
                        >
                          {labelOf(ANNOUNCEMENT_SEVERITY_LABELS, item.severity)}
                        </div>
                      </td>
                      <td className="px-3.5 py-2.5 text-ink1">
                        {targets.length === 0
                          ? "全员可见"
                          : targets.map((p) => labelOf(PLAN_LABELS, p, p)).join(" / ")}
                      </td>
                      <td className="px-3.5 py-2.5">
                        <span
                          className={`rounded px-1.5 py-0.5 text-[10px] font-semibold ${
                            item.status === "PUBLISHED"
                              ? "bg-down/15 text-down"
                              : item.status === "DRAFT"
                              ? "bg-gold/15 text-gold"
                              : "bg-subtle text-ink2"
                          }`}
                        >
                          {labelOf(ANNOUNCEMENT_STATUS_LABELS, item.status)}
                        </span>
                      </td>
                      <td className="font-mono-num px-3.5 py-2.5 text-right font-semibold text-ink1">
                        {fmtSafeInt(item.read_count)}
                      </td>
                      <td className="font-mono-num px-3.5 py-2.5 text-[11px] text-ink2">
                        <div>起：{item.starts_at ? fmtDateTime(item.starts_at, true) : "即时"}</div>
                        <div>止：{item.ends_at ? fmtDateTime(item.ends_at, true) : "长期"}</div>
                      </td>
                      <td className="px-3.5 py-2.5 text-right">
                        <div className="inline-flex items-center gap-1">
                          <button
                            type="button"
                            disabled={busyId === item.announcement_id}
                            onClick={() => void handleToggleStatus(item)}
                            title={item.status === "PUBLISHED" ? "下线归档" : "立即发布"}
                            className="rounded border border-hairline bg-panel p-1 text-ink2 hover:border-optic hover:text-optic"
                          >
                            {item.status === "PUBLISHED" ? (
                              <Archive className="h-3.5 w-3.5" />
                            ) : (
                              <Send className="h-3.5 w-3.5" />
                            )}
                          </button>
                          <button
                            type="button"
                            onClick={() => {
                              setEditing(item);
                              setFormOpen(true);
                            }}
                            title="编辑公告"
                            className="rounded border border-hairline bg-panel p-1 text-ink2 hover:border-optic hover:text-optic"
                          >
                            <Pencil className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => setDeleteTarget(item)}
                            title="删除公告"
                            className="rounded border border-hairline bg-panel p-1 text-ink2 hover:border-up hover:text-up"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
        <div className="flex items-center justify-between border-t border-hairline px-4 py-2 text-xs text-ink2">
          <span className="font-mono-num">共 {fmtSafeInt(total)} 条公告</span>
          <div className="flex items-center gap-2">
            <button
              type="button"
              disabled={offset <= 0}
              onClick={() => setOffset((p) => Math.max(0, p - ANN_LIMIT))}
              className="rounded border border-hairline bg-subtle px-2.5 py-1 text-ink1 disabled:opacity-40"
            >
              上一页
            </button>
            <button
              type="button"
              disabled={offset + ANN_LIMIT >= total}
              onClick={() => setOffset((p) => p + ANN_LIMIT)}
              className="rounded border border-hairline bg-subtle px-2.5 py-1 text-ink1 disabled:opacity-40"
            >
              下一页
            </button>
          </div>
        </div>
      </div>

      <AnnouncementFormDialog
        open={formOpen}
        editing={editing}
        onOpenChange={setFormOpen}
        onSaved={() => void loadAnnouncements()}
      />

      <Dialog.Root open={deleteTarget !== null} onOpenChange={(o) => !o && setDeleteTarget(null)}>
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-50 bg-black/65 backdrop-blur-sm" />
          <Dialog.Content className="fixed left-1/2 top-1/2 z-[60] w-[92vw] max-w-sm -translate-x-1/2 -translate-y-1/2 rounded-xl border border-hairline bg-panel p-5 text-xs shadow-2xl outline-none">
            <Dialog.Title className="text-sm font-bold text-ink1">确认删除公告</Dialog.Title>
            <p className="mt-2 text-ink2">
              确定要永久删除公告 <b className="text-ink1">{deleteTarget?.title}</b> 吗？
            </p>
            <div className="mt-4 flex justify-end gap-2">
              <button type="button" onClick={() => setDeleteTarget(null)} className="rounded-md border border-hairline bg-subtle px-3 py-1.5 text-ink2">取消</button>
              <button
                type="button"
                disabled={busyId === deleteTarget?.announcement_id}
                onClick={() => void handleConfirmDelete()}
                className="rounded-md bg-up px-4 py-1.5 font-semibold text-white"
              >
                {busyId ? "删除中..." : "确认删除"}
              </button>
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}
