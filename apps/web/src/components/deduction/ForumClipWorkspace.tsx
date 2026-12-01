"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Award,
  ClipboardPaste,
  FolderPlus,
  ImagePlus,
  Plus,
  Sparkles,
  Trash2,
  Users,
  X,
} from "lucide-react";
import { api } from "@/lib/api";
import { fmtPct } from "@/lib/formatters";
import { useTerminalStore, useAuthStore } from "@/stores/useTerminalStore";
import type {
  IntelAuthorScorecardItem,
  IntelClipItem,
  IntelLhbDailyBoard,
} from "@/types/terminal";

type SubTab = "clip" | "lhb" | "authors";

const PLATFORMS = ["淘股吧", "复盘啦", "雪球/其他"];

function crossBadgeStyle(grade: string) {
  if (grade === "共振关注") return "border-up/50 bg-up/15 text-up";
  if (grade === "一致防坑" || grade === "高位回避")
    return "border-purpleWarn/60 bg-purpleWarn/15 text-purpleWarn";
  if (grade === "谨慎回避") return "border-down/50 bg-down/15 text-down";
  return "border-gold/50 bg-gold/15 text-gold";
}

function stanceLabel(stance: string) {
  if (stance === "BULL") return "看多";
  if (stance === "PULLBACK") return "低吸";
  if (stance === "BEAR") return "看空";
  return "观察";
}

function verdictStyle(tone: string) {
  if (tone === "up") return "border-up/50 bg-up/15 text-up";
  if (tone === "warn") return "border-purpleWarn/60 bg-purpleWarn/15 text-purpleWarn";
  if (tone === "gold") return "border-gold/50 bg-gold/15 text-gold";
  return "border-hairline bg-subtle text-ink2";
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

export function ForumClipWorkspace({
  tradeDate,
  onAddToPlan,
}: {
  tradeDate: string;
  onAddToPlan: (symbol: string, name: string) => void;
}) {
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
  const [lhbBoard, setLhbBoard] = useState<IntelLhbDailyBoard | null>(null);
  const [scorecard, setScorecard] = useState<IntelAuthorScorecardItem[]>([]);

  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const loadClipsAndAuthors = useCallback(() => {
    api
      .intelListClips(accessToken, { limit: 20 })
      .then(setClips)
      .catch(() => {});
    api
      .intelAuthorScorecard(accessToken)
      .then(setScorecard)
      .catch(() => {});
  }, [accessToken]);

  useEffect(() => {
    loadClipsAndAuthors();
  }, [loadClipsAndAuthors]);

  useEffect(() => {
    if (subTab === "lhb") {
      api
        .intelLhbDaily(tradeDate, 20)
        .then(setLhbBoard)
        .catch(() => {});
    }
  }, [subTab, tradeDate]);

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
        image_base64: imageDataUrl,
        trade_date: tradeDate,
      });
      if (res.vision_note) {
        setVisionHint(res.vision_note);
      }
      setRawText("");
      setImageDataUrl(null);
      loadClipsAndAuthors();
      pushToast({
        title: `拆解完成：提取 ${res.mentions.length} 只标的`,
        description: res.crowding_warning || res.ai_summary.slice(0, 60),
        tone: res.crowding_warning ? "warn" : "success",
      });
    } catch (err) {
      pushToast({ title: "复盘拆解失败", description: String(err), tone: "danger" });
    } finally {
      setParsing(false);
    }
  };

  const handleDeleteClip = async (clipId: string) => {
    try {
      await api.intelDeleteClip(accessToken, clipId);
      setClips((prev) => prev.filter((c) => c.clip_id !== clipId));
      api
        .intelAuthorScorecard(accessToken)
        .then(setScorecard)
        .catch(() => {});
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
    <div className="space-y-3 text-xs">
      {/* Sub-tab Switcher */}
      <div className="grid grid-cols-3 gap-1 panel-card p-1 text-[11px]">
        <button
          type="button"
          onClick={() => setSubTab("clip")}
          className={`flex items-center justify-center gap-1 rounded py-1.5 font-semibold transition-colors ${
            subTab === "clip" ? "bg-optic/15 text-optic" : "text-ink2 hover:text-ink1"
          }`}
        >
          <ClipboardPaste className="h-3.5 w-3.5" />
          粘贴拆解
        </button>
        <button
          type="button"
          onClick={() => setSubTab("lhb")}
          className={`flex items-center justify-center gap-1 rounded py-1.5 font-semibold transition-colors ${
            subTab === "lhb" ? "bg-gold/15 text-gold" : "text-ink2 hover:text-ink1"
          }`}
        >
          <Users className="h-3.5 w-3.5" />
          当日龙虎榜
        </button>
        <button
          type="button"
          onClick={() => setSubTab("authors")}
          className={`flex items-center justify-center gap-1 rounded py-1.5 font-semibold transition-colors ${
            subTab === "authors" ? "bg-up/15 text-up" : "text-ink2 hover:text-ink1"
          }`}
        >
          <Award className="h-3.5 w-3.5" />
          博主验真榜
        </button>
      </div>

      {/* SUB-TAB 1: Clip Input & Verified Archive */}
      {subTab === "clip" && (
        <div className="space-y-3">
          <form
            onSubmit={handleParseSubmit}
            onPaste={handlePaste}
            className="space-y-2 panel-card p-3"
          >
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1">
                {PLATFORMS.map((p) => (
                  <button
                    key={p}
                    type="button"
                    onClick={() => setPlatform(p)}
                    className={`rounded px-2 py-0.5 text-[10.5px] font-medium transition-colors ${
                      platform === p
                        ? "bg-optic/20 font-semibold text-optic"
                        : "bg-subtle text-ink2 hover:text-ink1"
                    }`}
                  >
                    {p}
                  </button>
                ))}
              </div>

              <input
                type="text"
                value={author}
                onChange={(e) => setAuthor(e.target.value)}
                placeholder="博主名（用于追踪准度）"
                className="w-36 rounded border border-hairline bg-subtle px-2 py-1 text-[11px] text-ink1 placeholder:text-ink2/70 focus:border-optic focus:outline-none"
              />
            </div>

            <textarea
              value={rawText}
              onChange={(e) => setRawText(e.target.value)}
              rows={4}
              placeholder="直接粘贴淘股吧/复盘啦大V复盘正文，或直接按 Ctrl+V 粘贴涨停表/实盘截图，系统自动提取个股并与今日龙虎榜、拥挤度交叉打假..."
              className="w-full resize-none rounded-md border border-hairline bg-subtle px-2.5 py-2 text-[11.5px] leading-relaxed text-ink1 placeholder:text-ink2/70 focus:border-optic focus:outline-none"
            />

            {imageDataUrl && (
              <div className="relative inline-block rounded-md border border-optic/40 bg-subtle p-1">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img
                  src={imageDataUrl}
                  alt="待拆解复盘截图"
                  className="max-h-28 rounded object-contain"
                />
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

            <div className="flex items-center justify-between gap-2">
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
                <span className="text-[10px] text-ink2">支持 Ctrl+V 识图</span>
              </div>

              <button
                type="submit"
                disabled={parsing}
                className="flex items-center gap-1 rounded-md bg-optic px-3 py-1.5 text-[11px] font-bold text-slate-950 hover:opacity-90 disabled:opacity-50"
              >
                <Sparkles className="h-3.5 w-3.5" />
                {parsing ? "交叉验真中..." : "拆解并交叉验真"}
              </button>
            </div>
          </form>

          {/* Clipped Archive List */}
          <div className="space-y-2">
            {clips.length === 0 ? (
              <div className="rounded-lg border border-dashed border-hairline bg-panel/60 p-6 text-center text-[11px] text-ink2">
                还没有剪藏记录。把日常看的淘股吧大V复盘或复盘啦截图粘贴到上方，系统会自动核验龙虎榜与拥挤度，并在 3~5 天后自动统计博主准度。
              </div>
            ) : (
              clips.map((c) => (
                <div key={c.clip_id} className="space-y-2 panel-card p-2.5">
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className="rounded bg-optic/15 px-1.5 py-0.5 text-[9.5px] font-semibold text-optic">
                          {c.source_platform}
                        </span>
                        <span className="font-bold text-ink1">{c.author_name}</span>
                        <span className="font-mono-num text-[10px] text-ink2">{c.trade_date}</span>
                        {c.has_image && (
                          <span className="rounded bg-gold/15 px-1 text-[9.5px] text-gold">含截图</span>
                        )}
                      </div>
                      <div className="mt-1 font-semibold text-ink1">{c.title}</div>
                    </div>
                    <button
                      type="button"
                      onClick={() => handleDeleteClip(c.clip_id)}
                      title="删除剪藏"
                      className="shrink-0 rounded p-1 text-ink2 hover:bg-subtle hover:text-up"
                    >
                      <Trash2 className="h-3.5 w-3.5" />
                    </button>
                  </div>

                  <p className="text-[11px] leading-relaxed text-ink2">{c.ai_summary}</p>

                  {c.crowding_warning && (
                    <div className="flex items-start gap-1.5 rounded border border-purpleWarn/50 bg-purpleWarn/12 px-2 py-1.5 text-[10.5px] text-purpleWarn">
                      <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
                      <span>{c.crowding_warning}</span>
                    </div>
                  )}

                  {c.mentions.length > 0 && (
                    <div className="space-y-1.5 pt-0.5">
                      {c.mentions.map((m) => (
                        <div
                          key={m.mention_id}
                          className="rounded border border-hairline/80 bg-subtle/60 p-2 text-[10.5px]"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-1.5">
                            <div className="flex items-center gap-1.5">
                              <button
                                type="button"
                                onClick={() => selectStock(m.symbol, true)}
                                className="font-bold text-ink1 hover:text-optic"
                              >
                                {m.name}
                              </button>
                              <span className="font-mono-num text-[10px] text-ink2">{m.code}</span>
                              <span className="rounded bg-panel px-1 text-[9.5px] text-ink2">
                                原帖:{stanceLabel(m.stance)}
                              </span>
                              <span className={`rounded border px-1 py-0.5 text-[9.5px] font-bold ${crossBadgeStyle(m.cross_grade)}`}>
                                {m.cross_grade}
                              </span>
                            </div>

                            <div className="flex items-center gap-1">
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
                                  后验 {fmtPct(m.latest_ret_pct)}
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
                                className="flex items-center gap-0.5 rounded bg-optic/15 px-1.5 py-0.5 text-[9.5px] font-semibold text-optic hover:bg-optic hover:text-slate-950"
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

      {/* SUB-TAB 2: Daily Hot-Money LHB Comparison */}
      {subTab === "lhb" && (
        <div className="space-y-2">
          <div className="flex items-center justify-between text-[11px] text-ink2">
            <span>游资龙虎榜筹码对照</span>
            <span className="font-mono-num">{lhbBoard?.trade_date || tradeDate}</span>
          </div>
          {(lhbBoard?.items ?? []).length === 0 ? (
            <div className="panel-card py-8 text-center text-[11px] text-ink2">
              暂无该交易日龙虎榜归档记录
            </div>
          ) : (
            lhbBoard!.items.map((item) => (
              <div key={item.symbol} className="space-y-1.5 panel-card p-2.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex min-w-0 items-center gap-1.5">
                    <button
                      type="button"
                      onClick={() => selectStock(item.symbol, true)}
                      className="truncate font-bold text-ink1 hover:text-optic"
                    >
                      {item.name}
                    </button>
                    <span className="font-mono-num text-[10px] text-ink2">{item.code}</span>
                    <span
                      className={`rounded border px-1 py-0.5 text-[9.5px] font-bold ${
                        item.seat_profile.includes("拉萨") || item.seat_profile.includes("兑现")
                          ? "border-purpleWarn/50 bg-purpleWarn/15 text-purpleWarn"
                          : item.net_yi >= 0
                          ? "border-up/40 bg-up/15 text-up"
                          : "border-down/40 bg-down/15 text-down"
                      }`}
                    >
                      {item.seat_profile}
                    </span>
                  </div>
                  <div className="flex shrink-0 items-center gap-1.5">
                    <span className={`font-mono-num font-bold ${item.net_yi >= 0 ? "text-up" : "text-down"}`}>
                      净{item.net_yi >= 0 ? "+" : ""}
                      {item.net_yi.toFixed(2)}亿
                    </span>
                    <button
                      type="button"
                      onClick={() => onAddToPlan(item.symbol, item.name)}
                      className="rounded bg-optic/15 px-1.5 py-0.5 text-[10px] font-semibold text-optic hover:bg-optic hover:text-slate-950"
                    >
                      +计划
                    </button>
                  </div>
                </div>
                {item.top_buy_tags.length > 0 && (
                  <div className="flex flex-wrap gap-1">
                    {item.top_buy_tags.map((t) => (
                      <span key={t} className="rounded bg-subtle px-1.5 py-0.5 text-[9.5px] text-gold">
                        买榜: {t}
                      </span>
                    ))}
                  </div>
                )}
                <p className="text-[10.5px] leading-relaxed text-ink2">{item.profile_note}</p>
              </div>
            ))
          )}
        </div>
      )}

      {/* SUB-TAB 3: Blogger Hindsight Scorecard */}
      {subTab === "authors" && (
        <div className="space-y-2">
          <div className="panel-card px-2.5 py-2 text-[10.5px] text-ink2">
            系统自动追踪你剪藏的每位博主提及标的在 <b className="text-ink1">3日 / 5日后</b> 的真实涨跌幅，帮你沉淀「真大佬」与「反指预警」。
          </div>
          {scorecard.length === 0 ? (
            <div className="rounded-lg border border-dashed border-hairline bg-panel/60 py-8 text-center text-[11px] text-ink2">
              暂无博主追踪记录，先在「粘贴拆解」里保存几篇常看的淘股吧/复盘啦帖子吧。
            </div>
          ) : (
            scorecard.map((sc) => (
              <div key={sc.author_name} className="space-y-1.5 panel-card p-2.5">
                <div className="flex items-center justify-between gap-2">
                  <div className="flex items-center gap-1.5">
                    <span className="font-bold text-ink1">{sc.author_name}</span>
                    <span className="rounded bg-subtle px-1 text-[9.5px] text-ink2">
                      {sc.platforms.join("/")}
                    </span>
                  </div>
                  <span className={`rounded border px-1.5 py-0.5 text-[10px] font-bold ${verdictStyle(sc.tone)}`}>
                    {sc.verdict}
                  </span>
                </div>
                <div className="font-mono-num grid grid-cols-3 gap-1.5 rounded bg-subtle p-1.5 text-[10.5px]">
                  <div>
                    <div className="text-[9.5px] text-ink2">剪藏 / 提及</div>
                    <div className="font-semibold text-ink1">
                      {sc.clip_count}篇 / {sc.total_mentions}股
                    </div>
                  </div>
                  <div>
                    <div className="text-[9.5px] text-ink2">3日均收益</div>
                    <div
                      className={`font-bold ${
                        (sc.avg_ret_3d_pct ?? sc.avg_latest_ret_pct ?? 0) >= 0 ? "text-up" : "text-down"
                      }`}
                    >
                      {sc.avg_ret_3d_pct !== null
                        ? fmtPct(sc.avg_ret_3d_pct)
                        : sc.avg_latest_ret_pct !== null
                        ? fmtPct(sc.avg_latest_ret_pct)
                        : "待验证"}
                    </div>
                  </div>
                  <div>
                    <div className="text-[9.5px] text-ink2">看多胜率</div>
                    <div className="font-bold text-ink1">
                      {sc.win_rate_pct !== null ? `${sc.win_rate_pct.toFixed(0)}%` : "积累中"}
                    </div>
                  </div>
                </div>
                {sc.crowded_trap_cnt > 0 && (
                  <div className="text-[10px] text-purpleWarn">
                    其中 {sc.crowded_trap_cnt} 次提及标的处于高位拥挤/防坑区
                  </div>
                )}
              </div>
            ))
          )}
        </div>
      )}
    </div>
  );
}
