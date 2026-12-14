"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { AlertTriangle, Award, ClipboardPaste, FolderPlus, ImagePlus, Plus, Sparkles, Trash2, X } from "lucide-react";
import { api } from "@/lib/api";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { AuthorRecords } from "./AuthorRecords";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { useTerminalStore, useAuthStore } from "@/stores/useTerminalStore";
import type { IntelAuthorScorecardItem, IntelClipItem } from "@/types/terminal";

type SubTab = "clip" | "authors";

const PLATFORMS = ["淘股吧", "复盘啦", "雪球/其他"];

function crossBadgeStyle(grade: string) {
  if (grade === "共振关注") return "border-up/50 bg-up/15 text-up";
  if (grade === "一致防坑" || grade === "高位回避") return "border-purpleWarn/60 bg-purpleWarn/15 text-purpleWarn";
  if (grade === "谨慎回避") return "border-down/50 bg-down/15 text-down";
  return "border-gold/50 bg-gold/15 text-gold";
}

function stanceLabel(stance: string) {
  if (stance === "BULL") return "看多";
  if (stance === "PULLBACK") return "低吸";
  if (stance === "BEAR") return "看空";
  return "观察";
}

/** Downscale clipboard/uploaded screenshot cleanly to <= 1280px JPEG so payloads stay fast & lean. */
async function compressImageFileToDataUrl(file: File): Promise<string> {
  const rawUrl = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("读取图片失败"));
    reader.readAsDataURL(file);
  });

  return await new Promise<string>((resolve) => {
    const img = new Image();
    img.onload = () => {
      const maxEdge = 1280;
      let { width, height } = img;
      if (width > maxEdge || height > maxEdge) {
        const scale = maxEdge / Math.max(width, height);
        width = Math.max(1, Math.round(width * scale));
        height = Math.max(1, Math.round(height * scale));
      }
      const canvas = document.createElement("canvas");
      canvas.width = width;
      canvas.height = height;
      const ctx = canvas.getContext("2d");
      if (!ctx) {
        resolve(rawUrl);
        return;
      }
      ctx.drawImage(img, 0, 0, width, height);
      resolve(canvas.toDataURL("image/jpeg", 0.84));
    };
    img.onerror = () => resolve(rawUrl);
    img.src = rawUrl;
  });
}

type Props = { tradeDate: string; onAddToPlan: (symbol: string, name: string) => void };

export function ForumClipWorkspace(props: Props) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const gate = useGuestAuthGate();
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  if (hidden) return <p className="p-4 text-xs text-ink2">剪报已遮挡</p>;
  if (!owner)
    return (
      <section className="panel-card mx-auto mt-[12vh] max-w-md px-6 py-8 text-center text-xs">
        <ClipboardPaste className="mx-auto text-optic" size={24} />
        <h3 className="mt-3 text-base font-semibold">保存复盘观点，追踪作者表现</h3>
        <p className="my-4 leading-5 text-ink2">粘贴文字或截图，按发帖日期核对提及的股票与后续涨跌。</p>
        <button className="rounded-md bg-optic px-5 py-2 font-semibold" onClick={() => gate("登录后可保存剪报和核对作者记录")}>
          登录使用我的剪报
        </button>
      </section>
    );
  return <PrivateClips key={owner} {...props} />;
}

function PrivateClips({ tradeDate, onAddToPlan }: Props) {
  const [day, setDay] = useState("");
  const [model, setModel] = useState(false);
  const [remove, setRemove] = useState("");
  const [failed, setFailed] = useState(false);
  const epoch = useRef(0);
  const accessToken = useAuthStore((s) => s.accessToken);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const setResearchPool = useTerminalStore((s) => s.setResearchPool);
  const pushToast = useTerminalStore((s) => s.pushToast);

  const [subTab, setSubTab] = useState<SubTab>("clip");
  const [platform, setPlatform] = useState("淘股吧");
  const [author, setAuthor] = useState("");
  const [rawText, setRawText] = useState("");
  const [imageDataUrl, setImageDataUrl] = useState<string | null>(null);
  const [parsing, setParsing] = useState(false);
  const [visionHint, setVisionHint] = useState("");

  const [clips, setClips] = useState<IntelClipItem[]>([]);
  const [scorecard, setScorecard] = useState<IntelAuthorScorecardItem[]>([]);

  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const loadClipsAndAuthors = useCallback(() => {
    const key = ++epoch.current;
    setFailed(false);
    void Promise.all([api.intelListClips(accessToken, { limit: 20 }), api.intelAuthorScorecard(accessToken)])
      .then(([saved, scores]) => {
        if (key !== epoch.current) return;
        setClips(saved);
        setScorecard(scores);
      })
      .catch(() => {
        if (key === epoch.current) setFailed(true);
      });
  }, [accessToken]);

  useEffect(() => {
    loadClipsAndAuthors();
    return () => {
      epoch.current += 1;
    };
  }, [loadClipsAndAuthors]);

  const handleImageFile = async (file: File | null | undefined) => {
    if (!file || !file.type.startsWith("image/")) return;
    try {
      const compressed = await compressImageFileToDataUrl(file);
      setImageDataUrl(compressed);
      setVisionHint("");
      pushToast({ title: "已载入复盘截图，点击「拆解验真」即可提取", tone: "info" });
    } catch {
      pushToast({ title: "图片读取失败，请重试", tone: "danger" });
    }
  };

  const handlePaste = (e: React.ClipboardEvent) => {
    const items = e.clipboardData?.items;
    if (!items) return;
    for (let i = 0; i < items.length; i++) {
      const it = items[i];
      if (it.type.startsWith("image/")) {
        const file = it.getAsFile();
        if (file) {
          e.preventDefault();
          void handleImageFile(file);
          return;
        }
      }
    }
  };

  const handleParseSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (parsing) return;
    if (imageDataUrl && !model && !rawText.trim()) {
      pushToast({ title: "识别截图需要启用模型，也可以仅粘贴文字", tone: "warn" });
      return;
    }
    if (!rawText.trim() && !imageDataUrl) {
      pushToast({ title: "请先粘贴复盘文字或 Ctrl+V 粘贴截图", tone: "warn" });
      return;
    }
    setParsing(true);
    setVisionHint("");
    try {
      const res = await api.intelParseClip(accessToken, {
        source_platform: platform,
        author_name: author.trim() || `${platform}复盘`,
        raw_text: rawText.trim(),
        image_base64: model ? imageDataUrl : null,
        trade_date: day || tradeDate,
        use_model: model,
      });
      if (res.vision_note) {
        setVisionHint(res.vision_note);
      }
      setRawText("");
      setModel(false);
      setImageDataUrl(null);
      loadClipsAndAuthors();
      pushToast({
        title: `拆解完成：提取 ${res.mentions.length} 只标的`,
        description: res.crowding_warning || res.ai_summary.slice(0, 60),
        tone: res.crowding_warning ? "warn" : "success",
      });
    } catch {
      pushToast({ title: "复盘拆解失败，请检查内容后重试", tone: "danger" });
    } finally {
      setParsing(false);
    }
  };

  const handleDeleteClip = async (clipId: string) => {
    try {
      await api.intelDeleteClip(accessToken, clipId);
      setClips((prev) => prev.filter((c) => c.clip_id !== clipId));
      setRemove("");
      loadClipsAndAuthors();
      pushToast({ title: "已删除该条复盘剪藏", tone: "info" });
    } catch {
      pushToast({ title: "删除失败", tone: "danger" });
    }
  };

  const handleAddPool = async (symbol: string, name: string, source: string) => {
    try {
      const updated = await api.addResearchPool(accessToken, [symbol], `复盘剪藏·${source}`);
      setResearchPool(updated);
      pushToast({ title: `已入研究池：${name}`, tone: "success" });
    } catch {
      pushToast({ title: "加入研究池失败", tone: "danger" });
    }
  };

  return (
    <div className="min-w-0 space-y-3 p-2 text-xs md:p-3">
      {failed && (
        <button className="desk-button" onClick={loadClipsAndAuthors}>
          未能读取剪报，重试
        </button>
      )}
      <div className="flex gap-1 border-b border-hairline pb-2 [&>button]:px-4">
        <button
          type="button"
          aria-pressed={subTab === "clip"} onClick={() => setSubTab("clip")}
          className={`flex items-center justify-center gap-1 rounded py-1.5 font-semibold transition-colors ${
            subTab === "clip" ? "bg-optic/15 text-optic" : "text-ink2 hover:text-ink1"
          }`}
        >
          <ClipboardPaste className="h-3.5 w-3.5" />
          粘贴拆解
        </button>
        <button
          type="button"
          aria-pressed={subTab === "authors"} onClick={() => setSubTab("authors")}
          className={`flex items-center justify-center gap-1 rounded py-1.5 font-semibold transition-colors ${
            subTab === "authors" ? "bg-optic/15 text-optic" : "text-ink2 hover:text-ink1"
          }`}
        >
          <Award className="h-3.5 w-3.5" />
          博主验真榜
        </button>
      </div>

      {subTab === "clip" && (
        <div className="grid items-start gap-3 lg:grid-cols-[minmax(320px,2fr)_minmax(0,3fr)]">
          <form onSubmit={handleParseSubmit} onPaste={handlePaste} className="panel-card min-w-0 space-y-3 p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1">
                {PLATFORMS.map((p) => (
                  <button
                    key={p}
                    type="button"
                    aria-pressed={platform === p} onClick={() => setPlatform(p)}
                    className={`rounded px-2 py-1 text-[11px] font-medium transition-colors ${
                      platform === p ? "bg-optic/20 font-semibold text-optic" : "bg-subtle text-ink2 hover:text-ink1"
                    }`}
                  >
                    {p}
                  </button>
                ))}
              </div>

              <input
                type="text"
                aria-label="博主名" maxLength={64}
                value={author}
                onChange={(e) => setAuthor(e.target.value)}
                placeholder="博主名（用于追踪准度）"
                className="w-36 rounded border border-hairline bg-subtle px-2 py-1 text-[11px] text-ink1 placeholder:text-ink2 focus:border-optic focus:outline-none"
              />
            </div>

            <label className="flex items-center gap-2 text-ink2">
              发帖日期
              <input
                type="date"
                required
                value={day || tradeDate}
                onChange={(e) => setDay(e.target.value)}
                className="font-mono-num rounded-md bg-subtle px-2 py-1 text-ink1"
              />
            </label>
            <textarea
              aria-label="复盘原文或截图" maxLength={12000}
              value={rawText}
              onChange={(e) => setRawText(e.target.value)}
              rows={8}
              placeholder="粘贴原文或截图。按发帖日期核对个股行情、人气和龙虎榜。"
              className="w-full resize-none rounded-md border border-hairline bg-subtle px-2.5 py-2 text-[11.5px] leading-relaxed text-ink1 placeholder:text-ink2 focus:border-optic focus:outline-none"
            />

            <label className="flex items-center gap-1.5 text-[11px] text-ink2">
              <input type="checkbox" checked={model} onChange={(e) => setModel(e.target.checked)} />
              本次允许模型读取所填文字和截图
            </label>
            {!model && <p className="text-[11px] text-ink2">默认仅在站内提取文字里的股票。截图不会上传。</p>}
            {imageDataUrl && (
              <div className="relative inline-block rounded-md border border-optic/40 bg-subtle p-1">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={imageDataUrl} alt="待拆解复盘截图" className="max-h-28 rounded object-contain" />
                <button
                  type="button"
                  onClick={() => setImageDataUrl(null)}
                  title="移除截图"
                  className="absolute -right-1.5 -top-1.5 rounded-full bg-panel p-0.5 text-ink2 shadow hover:text-up"
                >
                  <X className="h-3 w-3" />
                </button>
              </div>
            )}

            {visionHint && (
              <div className="rounded border border-gold/40 bg-gold/10 px-2.5 py-1.5 text-[10.5px] text-gold">
                {visionHint}
              </div>
            )}

            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1.5">
                <input
                  ref={fileInputRef}
                  type="file"
                  accept="image/*"
                  className="hidden"
                  onChange={(e) => void handleImageFile(e.target.files?.[0])}
                />
                <button
                  type="button"
                  onClick={() => fileInputRef.current?.click()}
                  className="flex items-center gap-1 rounded border border-hairline bg-subtle px-2 py-1 text-[10.5px] text-ink2 hover:border-optic hover:text-ink1"
                >
                  <ImagePlus className="h-3 w-3 text-optic" />
                  上传/粘贴截图
                </button>
                <span className="hidden text-[11px] text-ink2 xl:inline">支持 Ctrl+V 识图</span>
              </div>

              <button
                type="submit"
                disabled={parsing}
                className="flex items-center gap-1 rounded-md bg-optic px-3 py-1.5 text-[11px] font-bold text-[var(--control-ink)] hover:opacity-90 disabled:opacity-50"
              >
                <Sparkles className="h-3.5 w-3.5" />
                {parsing ? "核对中…" : "保存并核对"}
              </button>
            </div>
          </form>

          <div className="panel-card min-w-0 divide-y divide-hairline break-words">
            <h3 className="px-4 py-3 font-semibold">最近剪藏</h3>
            {clips.length === 0 ? (
              <div className="px-5 py-14 text-center leading-5 text-ink2">
                保存第一篇剪报后，可在这里核对原文观点和后续涨跌。
              </div>
            ) : (
              clips.map((c) => (
                <div key={c.clip_id} className="space-y-2 p-4">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="rounded bg-optic/15 px-1.5 py-0.5 text-[9.5px] font-semibold text-optic">
                          {c.source_platform}
                        </span>
                        <span className="font-bold text-ink1">{c.author_name}</span>
                        <span className="font-mono-num text-[10px] text-ink2">{c.trade_date}</span>
                        {c.has_image && <span className="rounded bg-gold/15 px-1 text-[9.5px] text-gold">含截图</span>}
                      </div>
                      <div className="mt-1 font-semibold text-ink1">{c.title}</div>
                    </div>
                    {remove === c.clip_id ? (
                      <div className="flex shrink-0 items-center gap-2">
                        <button type="button" className="desk-button" onClick={() => setRemove("")}>
                          取消
                        </button>
                        <button
                          type="button"
                          className="desk-button text-up"
                          onClick={() => void handleDeleteClip(c.clip_id)}
                        >
                          确认删除
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        onClick={() => setRemove(c.clip_id)}
                        title="删除剪藏"
                        className="shrink-0 rounded p-1 text-ink2 hover:bg-subtle hover:text-up"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>

                  <p className="text-[11px] leading-relaxed text-ink2">{c.ai_summary}</p>

                  {c.crowding_warning && (
                    <div className="flex items-start gap-1.5 rounded border border-purpleWarn/50 bg-purpleWarn/12 px-2 py-1.5 text-[10.5px] text-purpleWarn">
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                      <span>{c.crowding_warning}</span>
                    </div>
                  )}

                  {c.mentions.length > 0 && (
                    <div className="divide-y divide-hairline border-t border-hairline">
                      {c.mentions.map((m) => (
                        <div
                          key={m.mention_id}
                          className="py-2 text-[11px]"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-1.5">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <button
                                type="button"
                                data-preview-symbol={m.symbol}
                                data-stock-name={m.name}
                                onClick={() => selectStock(m.symbol, true)}
                                className="font-bold text-ink1 hover:text-optic"
                              >
                                {m.name}
                              </button>
                              <span className="font-mono-num text-[10px] text-ink2">{m.code}</span>
                              <span className="rounded bg-panel px-1 text-[9.5px] text-ink2">
                                原帖:{stanceLabel(m.stance)}
                              </span>
                              <span
                                className={`rounded border px-1 py-0.5 text-[9.5px] font-bold ${crossBadgeStyle(m.cross_grade)}`}
                              >
                                {m.cross_grade}
                              </span>
                            </div>

                            <div className="flex flex-wrap items-center gap-1">
                              <span className="font-mono-num text-ink2">
                                {m.mention_price ? "当日 " + fmtPrice(m.mention_price) : "缺当日行情"}
                              </span>
                              {m.ret_3d_pct !== null && m.ret_3d_pct !== undefined && (
                                <span
                                  className={`font-mono-num rounded px-1 py-0.5 text-[9.5px] font-bold ${
                                    m.ret_3d_pct >= 0 ? "bg-up/15 text-up" : "bg-down/15 text-down"
                                  }`}
                                >
                                  3日 {fmtPct(m.ret_3d_pct)}
                                </span>
                              )}
                              {m.ret_3d_pct == null && m.latest_ret_pct !== null && m.latest_ret_pct !== undefined && (
                                <span
                                  className={`font-mono-num rounded px-1 py-0.5 text-[9.5px] font-bold ${
                                    m.latest_ret_pct >= 0 ? "bg-up/15 text-up" : "bg-down/15 text-down"
                                  }`}
                                >
                                  {m.latest_trade_date?.slice(5) ?? "最近"} {fmtPct(m.latest_ret_pct)}
                                </span>
                              )}
                              <button
                                type="button"
                                onClick={() => handleAddPool(m.symbol, m.name, c.author_name)}
                                className="flex items-center gap-0.5 rounded bg-panel px-1.5 py-0.5 text-[9.5px] text-ink1 hover:text-optic"
                              >
                                <FolderPlus className="h-2.5 w-2.5" />
                                入池
                              </button>
                              <button
                                type="button"
                                onClick={() => onAddToPlan(m.symbol, m.name)}
                                className="flex items-center gap-0.5 rounded bg-optic/15 px-1.5 py-0.5 text-[9.5px] font-semibold text-optic hover:bg-optic hover:text-[var(--control-ink)]"
                              >
                                <Plus className="h-2.5 w-2.5" />
                                计划
                              </button>
                            </div>
                          </div>
                          <p className="mt-1 text-[10px] text-ink2">{m.cross_reason}</p>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ))
            )}
          </div>
        </div>
      )}

      {subTab === "authors" && <AuthorRecords records={scorecard} />}
    </div>
  );
}
