"use client";

import { useEffect, useState } from "react";
import * as Dialog from "@/components/shared/ControlledDialog";
import { Megaphone, X } from "lucide-react";
import type { ApiAdminAnnouncementItem } from "@pgc-ai/api-contract";
import {
  isoToLocalDateTimeInput,
  localDateTimeInputToIso,
  PLAN_LABELS,
} from "@/components/admin/adminHelpers";
import { adminApi } from "@/lib/adminApi";
import { useTerminalStore } from "@/stores/useTerminalStore";

interface AnnouncementFormDialogProps {
  open: boolean;
  editing: ApiAdminAnnouncementItem | null;
  onOpenChange: (open: boolean) => void;
  onSaved: () => void;
}

const PLAN_OPTIONS = ["free", "pro", "vip"];

export function AnnouncementFormDialog({
  open,
  editing,
  onOpenChange,
  onSaved,
}: AnnouncementFormDialogProps) {
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [title, setTitle] = useState("");
  const [content, setContent] = useState("");
  const [kind, setKind] = useState<"BANNER" | "INBOX">("BANNER");
  const [severity, setSeverity] = useState<"INFO" | "WARN" | "IMPORTANT">("INFO");
  const [status, setStatus] = useState<"DRAFT" | "PUBLISHED" | "ARCHIVED">("PUBLISHED");
  const [targetPlans, setTargetPlans] = useState<string[]>([]);
  const [startsAt, setStartsAt] = useState("");
  const [endsAt, setEndsAt] = useState("");
  const [submitting, setSubmitting] = useState(false);

  useEffect(() => {
    if (!open) return;
    if (editing) {
      setTitle(editing.title || "");
      setContent(editing.content || "");
      setKind(editing.kind === "INBOX" ? "INBOX" : "BANNER");
      setSeverity(
        editing.severity === "WARN" || editing.severity === "IMPORTANT" ? editing.severity : "INFO"
      );
      setStatus(
        editing.status === "DRAFT" || editing.status === "ARCHIVED" ? editing.status : "PUBLISHED"
      );
      setTargetPlans(Array.isArray(editing.target_plans) ? editing.target_plans : []);
      setStartsAt(isoToLocalDateTimeInput(editing.starts_at));
      setEndsAt(isoToLocalDateTimeInput(editing.ends_at));
    } else {
      setTitle("");
      setContent("");
      setKind("BANNER");
      setSeverity("INFO");
      setStatus("PUBLISHED");
      setTargetPlans([]);
      setStartsAt("");
      setEndsAt("");
    }
  }, [editing, open]);

  const togglePlan = (code: string) => {
    setTargetPlans((prev) =>
      prev.includes(code) ? prev.filter((p) => p !== code) : [...prev, code]
    );
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanTitle = title.trim();
    const cleanContent = content.trim();
    if (!cleanTitle) {
      pushToast({ title: "公告标题不能为空", tone: "warn" });
      return;
    }
    if (!cleanContent) {
      pushToast({ title: "公告正文不能为空", tone: "warn" });
      return;
    }
    const startsIso = startsAt.trim() ? localDateTimeInputToIso(startsAt) : null;
    if (startsAt.trim() && !startsIso) {
      pushToast({ title: "生效开始时间格式无效", tone: "warn" });
      return;
    }
    const endsIso = endsAt.trim() ? localDateTimeInputToIso(endsAt) : null;
    if (endsAt.trim() && !endsIso) {
      pushToast({ title: "生效截止时间格式无效", tone: "warn" });
      return;
    }
    if (startsIso && endsIso && new Date(endsIso).getTime() <= new Date(startsIso).getTime()) {
      pushToast({ title: "结束时间必须晚于开始时间", tone: "warn" });
      return;
    }

    setSubmitting(true);
    try {
      const payload = {
        title: cleanTitle,
        content: cleanContent,
        kind,
        severity,
        status,
        target_plans: targetPlans,
        starts_at: startsIso,
        ends_at: endsIso,
      };
      if (editing) {
        await adminApi.updateAnnouncement(editing.announcement_id, payload);
        pushToast({ title: "公告已更新", tone: "success" });
      } else {
        await adminApi.createAnnouncement(payload);
        pushToast({ title: "公告已创建", tone: "success" });
      }
      onOpenChange(false);
      onSaved();
    } catch (err) {
      pushToast({
        title: editing ? "更新公告失败" : "创建公告失败",
        description: err instanceof Error ? err.message : undefined,
        tone: "danger",
      });
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/65 backdrop-blur-sm" />
        <Dialog.Content className="fixed left-1/2 top-1/2 z-[60] max-h-[90vh] w-[94vw] max-w-lg -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-xl border border-hairline bg-panel p-5 text-xs shadow-2xl outline-none">
          <div className="flex items-center justify-between border-b border-hairline pb-3">
            <Dialog.Title className="flex items-center gap-2 text-sm font-bold text-ink1">
              <Megaphone className="h-4 w-4 text-optic" />
              {editing ? "编辑系统公告" : "新建系统公告"}
            </Dialog.Title>
            <Dialog.Close asChild>
              <button type="button" aria-label="关闭" className="rounded p-1 text-ink2 hover:bg-subtle hover:text-ink1">
                <X className="h-4 w-4" />
              </button>
            </Dialog.Close>
          </div>

          <form onSubmit={(e) => void handleSubmit(e)} className="mt-4 space-y-3">
            <label className="block space-y-1">
              <span className="text-[11px] text-ink2">公告标题 *</span>
              <input
                required
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="例如：周末数据源维护通知"
                className="w-full rounded-md border border-hairline bg-subtle px-2.5 py-1.5 text-ink1 outline-none focus:border-optic"
              />
            </label>

            <label className="block space-y-1">
              <span className="text-[11px] text-ink2">公告正文 *</span>
              <textarea
                required
                rows={4}
                value={content}
                onChange={(e) => setContent(e.target.value)}
                placeholder="输入具体通知内容..."
                className="w-full rounded-md border border-hairline bg-subtle px-2.5 py-1.5 text-ink1 outline-none focus:border-optic"
              />
            </label>

            <div className="grid grid-cols-3 gap-2.5">
              <label className="space-y-1">
                <span className="text-[11px] text-ink2">展示形式</span>
                <select
                  value={kind}
                  onChange={(e) => setKind(e.target.value === "INBOX" ? "INBOX" : "BANNER")}
                  className="w-full rounded-md border border-hairline bg-subtle px-2 py-1.5 text-ink1"
                >
                  <option value="BANNER">顶栏横幅</option>
                  <option value="INBOX">站内信</option>
                </select>
              </label>
              <label className="space-y-1">
                <span className="text-[11px] text-ink2">重要级别</span>
                <select
                  value={severity}
                  onChange={(e) => setSeverity(e.target.value as typeof severity)}
                  className="w-full rounded-md border border-hairline bg-subtle px-2 py-1.5 text-ink1"
                >
                  <option value="INFO">常规通知</option>
                  <option value="WARN">维护提醒</option>
                  <option value="IMPORTANT">重要公告</option>
                </select>
              </label>
              <label className="space-y-1">
                <span className="text-[11px] text-ink2">发布状态</span>
                <select
                  value={status}
                  onChange={(e) => setStatus(e.target.value as typeof status)}
                  className="w-full rounded-md border border-hairline bg-subtle px-2 py-1.5 text-ink1"
                >
                  <option value="PUBLISHED">立即发布</option>
                  <option value="DRAFT">保存草稿</option>
                  <option value="ARCHIVED">下线归档</option>
                </select>
              </label>
            </div>

            <div className="space-y-1">
              <span className="block text-[11px] text-ink2">定向人群（全不选表示面向全部用户）</span>
              <div className="flex flex-wrap gap-2">
                {PLAN_OPTIONS.map((code) => {
                  const checked = targetPlans.includes(code);
                  return (
                    <label
                      key={code}
                      className={`inline-flex cursor-pointer items-center gap-1.5 rounded-md border px-2.5 py-1 ${
                        checked
                          ? "border-optic/60 bg-optic/15 text-ink1"
                          : "border-hairline bg-subtle text-ink2"
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={() => togglePlan(code)}
                      />
                      <span>{PLAN_LABELS[code] || code}</span>
                    </label>
                  );
                })}
              </div>
            </div>

            <div className="grid grid-cols-2 gap-3">
              <label className="space-y-1">
                <span className="text-[11px] text-ink2">生效开始时间（选填）</span>
                <input
                  type="datetime-local"
                  value={startsAt}
                  onChange={(e) => setStartsAt(e.target.value)}
                  className="font-mono-num w-full rounded-md border border-hairline bg-subtle px-2 py-1.5 text-[11px] text-ink1"
                />
              </label>
              <label className="space-y-1">
                <span className="text-[11px] text-ink2">生效截止时间（选填）</span>
                <input
                  type="datetime-local"
                  value={endsAt}
                  onChange={(e) => setEndsAt(e.target.value)}
                  className="font-mono-num w-full rounded-md border border-hairline bg-subtle px-2 py-1.5 text-[11px] text-ink1"
                />
              </label>
            </div>

            <div className="flex justify-end gap-2 border-t border-hairline pt-3">
              <button
                type="button"
                onClick={() => onOpenChange(false)}
                className="rounded-md border border-hairline bg-subtle px-3 py-1.5 text-ink2"
              >
                取消
              </button>
              <button
                type="submit"
                disabled={submitting}
                className="rounded-md bg-optic px-4 py-1.5 font-semibold text-[var(--control-ink)] hover:opacity-90 disabled:opacity-50"
              >
                {submitting ? "保存中..." : editing ? "保存修改" : "确认创建"}
              </button>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
