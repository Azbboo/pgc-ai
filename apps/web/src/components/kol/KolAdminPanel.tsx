"use client";

import { useEffect, useRef, useState } from "react";
import * as Dialog from "@/components/shared/ControlledDialog";
import { Plus, RefreshCw, Send, ShieldCheck, Trash2, Trophy } from "lucide-react";
import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { kolApi } from "@/lib/kolApi";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import type { KolAuthorItem } from "@/types/terminal";

const CLIP_PLATFORMS = ["知识星球摘录", "私域投研摘录", "淘股吧", "韭研公社", "雪球"];

export function KolAdminPanel({
  authors,
  onChanged,
}: {
  authors: KolAuthorItem[];
  onChanged: () => void;
}) {
  const accessToken = useAuthStore((s) => s.accessToken);
  const authUser = useAuthStore((s) => s.authUser);
  const pushToast = useTerminalStore((s) => s.pushToast);

  // Add author state
  const [name, setName] = useState("");
  const [tier, setTier] = useState<"S" | "A" | "B">("A");
  const [school, setSchool] = useState("龙头接力与复利派");
  const [handlePlatform, setHandlePlatform] = useState("淘股吧");
  const [handleValue, setHandleValue] = useState("");
  const [bio, setBio] = useState("");
  const [savingAuthor, setSavingAuthor] = useState(false);

  // Clip bridge state
  const [clipPlatform, setClipPlatform] = useState("知识星球摘录");
  const [clipAuthor, setClipAuthor] = useState("");
  const [clipTitle, setClipTitle] = useState("");
  const [clipText, setClipText] = useState("");
  const [clipUrl, setClipUrl] = useState("");
  const [publishing, setPublishing] = useState(false);

  // Ops & delete confirm
  const [syncing, setSyncing] = useState(false);
  const [backfilling, setBackfilling] = useState(false);
  const [confirmDeleteAuthor, setConfirmDeleteAuthor] = useState<KolAuthorItem | null>(null);
  const mountedRef = useRef(true);
  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
    };
  }, []);

  if (authUser?.role !== "admin" || !accessToken) {
    return (
      <div className="panel-card p-6 text-center text-xs text-ink2">
        仅管理员可维护知名选手白名单与公开点评摘录通道。
      </div>
    );
  }

  const handleCreateAuthor = async () => {
    const cleanName = name.trim();
    if (!cleanName || savingAuthor) {
      pushToast({ title: "请输入选手名称", tone: "warn" });
      return;
    }
    setSavingAuthor(true);
    try {
      const handles: Record<string, string> = {};
      if (handleValue.trim()) {
        handles[handlePlatform] = handleValue.trim();
      }
      await kolApi.createAuthor(accessToken, {
        display_name: cleanName,
        tier,
        school_tag: school.trim(),
        platform_handles: handles,
        bio: bio.trim(),
        is_active: true,
      });
      if (!mountedRef.current) return;
      setName("");
      setHandleValue("");
      setBio("");
      pushToast({ title: `已添加选手「${cleanName}」`, tone: "success" });
      onChanged();
    } catch (err) {
      if (!mountedRef.current) return;
      pushToast({ title: err instanceof Error ? err.message : "添加失败", tone: "danger" });
    } finally {
      if (mountedRef.current) setSavingAuthor(false);
    }
  };

  const handleToggleTier = async (a: KolAuthorItem) => {
    const nextTier: "S" | "A" | "B" = a.tier === "S" ? "A" : a.tier === "A" ? "B" : "S";
    try {
      await kolApi.updateAuthor(accessToken, a.author_id, { tier: nextTier });
      if (!mountedRef.current) return;
      pushToast({ title: `${a.display_name} 已调整为 ${nextTier} 级`, tone: "success" });
      onChanged();
    } catch (err) {
      if (!mountedRef.current) return;
      pushToast({ title: err instanceof Error ? err.message : "调整失败", tone: "danger" });
    }
  };

  const handleToggleActive = async (a: KolAuthorItem) => {
    try {
      await kolApi.updateAuthor(accessToken, a.author_id, { is_active: !a.is_active });
      if (!mountedRef.current) return;
      pushToast({ title: `${a.display_name} 已${a.is_active ? "停用" : "启用"}`, tone: "success" });
      onChanged();
    } catch (err) {
      if (!mountedRef.current) return;
      pushToast({ title: err instanceof Error ? err.message : "状态更新失败", tone: "danger" });
    }
  };

  const handleDeleteConfirm = async () => {
    if (!confirmDeleteAuthor) return;
    try {
      await kolApi.deleteAuthor(accessToken, confirmDeleteAuthor.author_id);
      if (!mountedRef.current) return;
      pushToast({ title: `已移除「${confirmDeleteAuthor.display_name}」`, tone: "success" });
      setConfirmDeleteAuthor(null);
      onChanged();
    } catch (err) {
      if (!mountedRef.current) return;
      pushToast({ title: err instanceof Error ? err.message : "删除失败", tone: "danger" });
    }
  };

  const handlePublishClip = async () => {
    if (!clipAuthor.trim() || clipText.trim().length < 4 || publishing) {
      pushToast({ title: "请填写选手姓名与有效点评内容", tone: "warn" });
      return;
    }
    setPublishing(true);
    try {
      const res = await kolApi.publishPublicClip(accessToken, {
        source_platform: clipPlatform,
        author_name: clipAuthor.trim(),
        title: clipTitle.trim(),
        raw_text: clipText.trim(),
        source_url: clipUrl.trim(),
      });
      if (!mountedRef.current) return;
      setClipTitle("");
      setClipText("");
      setClipUrl("");
      pushToast({
        title: `已入库 ${res.saved_reviews} 条个股点评（识别 ${res.mentions_found} 只标的）`,
        tone: "success",
      });
      onChanged();
    } catch (err) {
      if (!mountedRef.current) return;
      pushToast({ title: err instanceof Error ? err.message : "入库失败", tone: "danger" });
    } finally {
      if (mountedRef.current) setPublishing(false);
    }
  };

  const handleSync = async () => {
    if (syncing) return;
    setSyncing(true);
    try {
      await kolApi.triggerSync(accessToken, 25);
      if (!mountedRef.current) return;
      pushToast({ title: "已下发全网公开点评同步任务", tone: "success" });
      onChanged();
    } catch (err) {
      if (!mountedRef.current) return;
      pushToast({ title: err instanceof Error ? err.message : "同步触发失败", tone: "danger" });
    } finally {
      if (mountedRef.current) setSyncing(false);
    }
  };

  const handleBackfill = async () => {
    if (backfilling) return;
    setBackfilling(true);
    try {
      await kolApi.triggerBackfill(accessToken, 30);
      if (!mountedRef.current) return;
      pushToast({ title: "已触发盘后 30 日胜率记分卡回填", tone: "success" });
      onChanged();
    } catch (err) {
      if (!mountedRef.current) return;
      pushToast({ title: err instanceof Error ? err.message : "回填失败", tone: "danger" });
    } finally {
      if (mountedRef.current) setBackfilling(false);
    }
  };

  return (
    <div className="grid grid-cols-1 gap-3 lg:grid-cols-2">
      {/* Left: Whitelist CRUD + Maintenance */}
      <div className="panel-card space-y-3 p-3 text-xs">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 font-bold text-ink1">
            <ShieldCheck className="h-4 w-4 text-gold" />
            知名选手白名单管理
          </div>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => void handleSync()}
              disabled={syncing}
              className="inline-flex items-center gap-1 rounded-subtle border border-optic/40 bg-optic/10 px-2 py-1 text-[11px] font-semibold text-optic hover:bg-optic/20 disabled:opacity-50"
            >
              <RefreshCw className={`h-3 w-3 ${syncing ? "animate-spin" : ""}`} />
              立即同步点评
            </button>
            <button
              type="button"
              onClick={() => void handleBackfill()}
              disabled={backfilling}
              className="inline-flex items-center gap-1 rounded-subtle border border-gold/40 bg-gold/10 px-2 py-1 text-[11px] font-semibold text-gold hover:bg-gold/20 disabled:opacity-50"
            >
              <Trophy className="h-3 w-3" />
              回填<span className="font-mono-num">30</span>日胜率
            </button>
          </div>
        </div>

        {/* Add form */}
        <div className="space-y-2 rounded-subtle border border-hairline bg-subtle/40 p-2.5">
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="选手名称（如 炒股养家）"
              className="rounded-subtle border border-hairline bg-panel px-2 py-1 text-ink1 outline-none focus:border-optic"
            />
            <PrecisionSelect<"S" | "A" | "B"> aria-label="选手分级" value={tier} onChange={setTier}
              options={[["S", "S级一线"], ["A", "A级核心"], ["B", "B级观察"]]} />
            <input
              value={school}
              onChange={(e) => setSchool(e.target.value)}
              placeholder="流派标签"
              className="rounded-subtle border border-hairline bg-panel px-2 py-1 text-ink1 outline-none focus:border-optic"
            />
          </div>
          <div className="grid grid-cols-1 gap-2 sm:grid-cols-3">
            <PrecisionSelect aria-label="账号平台" value={handlePlatform} onChange={setHandlePlatform}
              options={["淘股吧", "韭研公社", "雪球", "东财股吧"].map((p) => [p, p] as const)} />
            <input
              value={handleValue}
              onChange={(e) => setHandleValue(e.target.value)}
              placeholder="平台账号或昵称"
              className="rounded-subtle border border-hairline bg-panel px-2 py-1 text-ink1 outline-none focus:border-optic sm:col-span-2"
            />
          </div>
          <div className="flex gap-2">
            <input
              value={bio}
              onChange={(e) => setBio(e.target.value)}
              placeholder="风格简介（纯中文实战说明）"
              className="min-w-0 flex-1 rounded-subtle border border-hairline bg-panel px-2 py-1 text-ink1 outline-none focus:border-optic"
            />
            <button
              type="button"
              onClick={() => void handleCreateAuthor()}
              disabled={savingAuthor}
              className="inline-flex shrink-0 items-center gap-1 rounded-subtle bg-optic px-3 py-1 font-semibold text-[var(--control-ink)] hover:opacity-90 disabled:opacity-50"
            >
              <Plus className="h-3.5 w-3.5" />
              添加选手
            </button>
          </div>
        </div>

        {/* Author table */}
        <div className="max-h-[340px] space-y-1.5 overflow-y-auto pr-1">
          {authors.map((a) => (
            <div
              key={a.author_id}
              className="flex items-center justify-between gap-2 rounded-subtle border border-hairline/80 bg-subtle/50 px-2.5 py-1.5"
            >
              <div className="min-w-0">
                <div className="flex items-center gap-1.5">
                  <button
                    type="button"
                    onClick={() => void handleToggleTier(a)}
                    title="点击切换 S/A/B 分级"
                    className="rounded-subtle border border-gold/40 bg-gold/15 px-1.5 py-0.5 text-[10px] font-bold text-gold hover:bg-gold/25"
                  >
                    {a.tier}级
                  </button>
                  <span className="truncate font-semibold text-ink1">{a.display_name}</span>
                  {a.school_tag && <span className="text-[10px] text-ink2">{a.school_tag}</span>}
                </div>
                <div className="mt-0.5 truncate text-[10px] text-ink2">
                  {Object.entries(a.platform_handles || {})
                    .map(([p, h]) => `${p}:${h}`)
                    .join(" · ") || "未绑定平台账号"}
                </div>
              </div>
              <div className="flex shrink-0 items-center gap-1.5">
                <button
                  type="button"
                  onClick={() => void handleToggleActive(a)}
                  className={`rounded-subtle border px-2 py-0.5 text-[10px] font-semibold ${
                    a.is_active
                      ? "border-up/40 bg-up/15 text-up"
                      : "border-hairline bg-panel text-ink2"
                  }`}
                >
                  {a.is_active ? "启用中" : "已停用"}
                </button>
                <button
                  type="button"
                  onClick={() => setConfirmDeleteAuthor(a)}
                  title="删除选手"
                  className="rounded-subtle border border-down/30 p-1 text-down hover:bg-down/15"
                >
                  <Trash2 className="h-3 w-3" />
                </button>
              </div>
            </div>
          ))}
        </div>
      </div>

      {/* Right: Paid / Private Clip Bridge */}
      <div className="panel-card space-y-2.5 p-3 text-xs">
        <div className="flex items-center gap-1.5 font-bold text-ink1">
          <Send className="h-4 w-4 text-optic" />
          私域 / 付费复盘剪报一键摘录入库
        </div>
        <p className="text-[11px] leading-relaxed text-ink2">
          将授权阅读的高价值复盘观点粘贴至此处，系统自动拆分提及的 A 股标的并附加拥挤度与异动红线交叉验证，入库后展示在对应个股的「知名选手点评」卡片中。
        </p>
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
          <PrecisionSelect aria-label="摘录来源" value={clipPlatform} onChange={setClipPlatform}
            options={CLIP_PLATFORMS.map((p) => [p, p] as const)} />
          <input
            value={clipAuthor}
            onChange={(e) => setClipAuthor(e.target.value)}
            placeholder="选手名称（必选）"
            className="rounded-subtle border border-hairline bg-panel px-2 py-1.5 text-ink1 outline-none focus:border-optic"
          />
        </div>
        <input
          value={clipTitle}
          onChange={(e) => setClipTitle(e.target.value)}
          placeholder="观点标题（选填）"
          className="w-full rounded-subtle border border-hairline bg-panel px-2 py-1.5 text-ink1 outline-none focus:border-optic"
        />
        <textarea
          rows={6}
          value={clipText}
          onChange={(e) => setClipText(e.target.value)}
          placeholder="粘贴包含股票简称或 6 位代码的复盘正文，例如：明日继续看多华胜天成(600410)，回踩5日线可重点观察低吸承接..."
          className="w-full rounded-subtle border border-hairline bg-panel p-2 text-ink1 outline-none focus:border-optic"
        />
        <div className="flex items-center gap-2">
          <input
            value={clipUrl}
            onChange={(e) => setClipUrl(e.target.value)}
            placeholder="原文链接（选填）"
            className="min-w-0 flex-1 rounded-subtle border border-hairline bg-panel px-2 py-1.5 text-ink1 outline-none focus:border-optic"
          />
          <button
            type="button"
            onClick={() => void handlePublishClip()}
            disabled={publishing}
            className="inline-flex shrink-0 items-center gap-1 rounded-subtle bg-gold px-3.5 py-1.5 font-bold text-[var(--gold-ink)] hover:brightness-105 disabled:opacity-50"
          >
            <Send className="h-3.5 w-3.5" />
            {publishing ? "拆解入库中..." : "拆解并发布点评"}
          </button>
        </div>
      </div>

      {/* Radix Confirm Delete Dialog */}
      <Dialog.Root
        open={Boolean(confirmDeleteAuthor)}
        onOpenChange={(open) => {
          if (!open) setConfirmDeleteAuthor(null);
        }}
      >
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-50 bg-black/60 backdrop-blur-sm" />
          <Dialog.Content
            aria-describedby={undefined}
            className="fixed left-1/2 top-1/2 z-50 w-[min(360px,calc(100vw-24px))] -translate-x-1/2 -translate-y-1/2 rounded-card border border-line-strong bg-panel p-4 text-xs shadow-2xl outline-none"
          >
            <Dialog.Title className="text-sm font-bold text-ink1">确认移除该选手？</Dialog.Title>
            <p className="mt-2 leading-relaxed text-ink2">
              确定将「{confirmDeleteAuthor?.display_name}」移出知名选手白名单并清理其 30 日记分卡统计吗？
            </p>
            <div className="mt-4 flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setConfirmDeleteAuthor(null)}
                className="rounded-subtle border border-hairline bg-subtle px-3 py-1.5 text-ink1 hover:bg-panel"
              >
                取消
              </button>
              <button
                type="button"
                onClick={() => void handleDeleteConfirm()}
                className="rounded-subtle bg-down px-3 py-1.5 font-semibold text-white hover:opacity-90"
              >
                确认移除
              </button>
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}
