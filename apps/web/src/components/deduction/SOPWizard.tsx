"use client";

import { useEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Check,
  ClipboardCopy,
  ClipboardList,
  Compass,
  Plus,
  RefreshCw,
  ShieldAlert,
  Sparkles,
  Swords,
  X,
} from "lucide-react";
import Link from "next/link";
import { editBook } from "@/lib/bookEdits";
import { reviewEdits } from "@/stores/bookState";
import { api } from "@/lib/api";
import { copyTextSafe, fmtPct, fmtPrice } from "@/lib/formatters";
import { tradingAgentApi } from "@/lib/tradingAgentApi";
import { persistSopPicks } from "@/lib/sopSync";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { useTerminalStore, useAuthStore } from "@/stores/useTerminalStore";
import type { PlayScriptData } from "@/types/terminal";

const REGIME_PRESETS = [
  "高潮次日强分歧·去弱留强（控仓<=50%，严禁追高开一致后排）",
  "主线发酵顺风进攻（控仓<=65%，紧抱前排核心与趋势中军）",
  "启动试错·聚焦主线先手（控仓<=50%，只做早盘率先表态前排）",
  "退潮冰点防守（管住手严控<=15%，绝不抄底破位股）",
];

interface SOPWizardProps {
  tradeDate: string;
  playScript?: PlayScriptData | null;
}

/**
 * Right Action Cockpit Tab 1:
 * - Upper: Instant Veteran Hot-Money Review & Next-Day Game Script (First-Hand / Second-Hand / 09:25 Anchors / Avoid Redlines)
 * - Lower: Interactive Tomorrow Watchlist, Editable Plan Text, Save & Copy
 */
export function SOPWizard({ tradeDate, playScript }: SOPWizardProps) {
  const sopRegime = useTerminalStore((s) => s.sopRegime);
  const sopTheme = useTerminalStore((s) => s.sopTheme);
  const sopPicks = useTerminalStore((s) => s.sopPicks);
  const setSopFields = useTerminalStore((s) => s.setSopFields);
  const slots = useTerminalStore((s) => s.slots);
  const accessToken = useAuthStore((s) => s.accessToken);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const openGuestAuthGate = useGuestAuthGate();

  const [aiDraft, setAiDraft] = useState("");
  const [generating, setGenerating] = useState(false);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const candidates = useQuery({
    queryKey: ["advisor", owner, "review", tradeDate],
    enabled: !!tradeDate,
    gcTime: 0,
    retry: false,
    queryFn: () => tradingAgentApi.getReviewPicks(tradeDate, accessToken),
  });
  const aiReviewPicks = candidates.data?.trade_date === tradeDate ? candidates.data.items : [];
  const context = useRef({ owner, tradeDate });
  context.current = { owner, tradeDate };
  useEffect(() => {
    setAiDraft("");
    setGenerating(false);
  }, [owner, tradeDate]);

  const buildPlanText = () => {
    if (aiDraft.trim()) return aiDraft;
    const activeSlots = slots.filter((s) => s.symbol);
    const slotLines =
      activeSlots.length > 0
        ? activeSlots
            .map(
              (s, i) =>
                `  计划${i + 1} ${s.name}(${s.symbol.split(".")[0]}) | 低吸 ${fmtPrice(s.trig)} | 止损 ${fmtPrice(s.stop)} | 目标 ${fmtPrice(s.target)} | 仓位≤${s.planned_pct}%`
            )
            .join("\n")
        : "";

    if (playScript?.full_review_text) {
      const extras: string[] = [playScript.full_review_text];
      if (sopPicks.length > 0) {
        extras.push(`七、个人自选明日核心观察：${sopPicks.join(" / ")}`);
      }
      if (slotLines) {
        extras.push(`八、已锁定五格盯盘价位：\n${slotLines}`);
      }
      return extras.join("\n");
    }

    return [
      `【明日盘前交易计划 · 复盘日 ${tradeDate}】`,
      `一、大盘情绪定性：${sopRegime}`,
      `二、聚焦主线题材：${sopTheme}`,
      `三、明日重点关注：${sopPicks.join(" / ") || "请从左侧主线或游资榜点击「+计划」加入"}`,
      `四、盯盘低吸与止损计划：`,
      slotLines || "  (暂无已锁定的盯盘计划)",
    ].join("\n");
  };

  const handleSyncFromScript = () => {
    if (!playScript) return;
    const anchorSyms = playScript.anchors.map((a) => a.symbol.toUpperCase());
    const mergedPicks = Array.from(new Set([...sopPicks, ...anchorSyms]));
    setSopFields({
      sopRegime: playScript.regime_preset,
      sopTheme: playScript.main_theme_line,
      sopPicks: mergedPicks,
    });
    setAiDraft("");
    pushToast({
      title: "已填入明日计划草稿，请核对后保存",
      tone: "success",
    });
  };

  const handleAiGenerate = async () => {
    if (!accessToken) {
      openGuestAuthGate("登录后可调用专属智能参谋生成盘后复盘与明日剧本");
      return;
    }
    const current = () => context.current.owner === owner && context.current.tradeDate === tradeDate;
    setGenerating(true);
    try {
      const res = await api.dailyReview(accessToken, tradeDate);
      if (!current()) return;
      setAiDraft(res.content);
      pushToast({
        title: `${res.engine}已生成《${tradeDate} 游资复盘与明日剧本》`,
        tone: "success",
      });
    } catch {
      if (current()) pushToast({ title: "生成失败，请稍后重试", tone: "danger" });
    } finally {
      if (current()) setGenerating(false);
    }
  };

  const handleCopy = async () => {
    const ok = await copyTextSafe(buildPlanText());
    pushToast({
      title: ok ? "《明日博弈计划》已复制到剪贴板" : "已准备好交易计划",
      tone: "success",
    });
  };

  const handleSave = async () => {
    if (!accessToken) {
      openGuestAuthGate("登录后可永久保存你的盘后复盘与明日交易计划");
      return;
    }
    try {
      const change = reviewEdits(useTerminalStore.getState());
      if (!(await editBook(accessToken, change))) return;
      pushToast({ title: "复盘计划已保存至你的账户", tone: "success" });
    } catch (err) {
      pushToast({ title: "保存失败", description: String(err), tone: "danger" });
    }
  };

  const addPick = async (sym: string, name: string) => {
    const clean = sym.toUpperCase();
    if (!accessToken) {
      openGuestAuthGate("登录后可保存并同步《明日博弈计划》关注标的");
      return;
    }
    if (sopPicks.includes(clean)) {
      pushToast({ title: `${name} 已在明日关注池`, tone: "info" });
      return;
    }
    if (!(await persistSopPicks(accessToken, [clean]))) {
      pushToast({ title: "明日观察未能保存，请刷新后重试", tone: "warn" });
      return;
    }
    pushToast({ title: `已加入并保存明日关注：${name}`, tone: "success" });
  };

  const removePick = async (sym: string) => {
    if (!accessToken) {
      setSopFields({ sopPicks: sopPicks.filter((x) => x !== sym) });
      return;
    }
    if (!(await persistSopPicks(accessToken, [], [sym]))) {
      pushToast({ title: "明日观察未能保存，请刷新后重试", tone: "warn" });
      return;
    }
  };

  return (
    <div className="grid grid-cols-1 gap-4 p-3.5 text-xs xl:grid-cols-12">
      <div className="min-w-0 space-y-2.5 xl:col-span-7">
      {/* Header + Actions */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="flex items-center gap-1.5 font-bold text-ink1">
          <Swords className="h-3.5 w-3.5 text-up" />
          游资盘面研判与明日剧本
        </span>
        <div className="flex items-center gap-1.5">
          {playScript && (
            <button
              type="button"
              onClick={handleSyncFromScript}
              title="将当日盘面定性、主线与锚定标的同步到下方计划"
              className="flex items-center gap-1 rounded-[5px] border border-hairline bg-panel px-2 py-1 text-[10.5px] font-medium text-ink1 hover:border-optic/60 hover:text-optic"
            >
              <RefreshCw className="h-3 w-3" />
              同步定性
            </button>
          )}
          <button
            type="button"
            disabled={generating}
            onClick={handleAiGenerate}
            className="flex items-center gap-1 rounded-[5px] bg-optic px-2 py-1 text-[10.5px] font-semibold text-[var(--control-ink)] hover:opacity-90 disabled:opacity-50"
          >
            <Sparkles className="h-3 w-3" />
            {generating ? "推演中..." : "深度推演"}
          </button>
        </div>
      </div>

      {/* Non-clobbering AI Tomorrow Picks Strip (synced from 17:30 postmarket Agent) */}
      {candidates.isError && (
        <button className="desk-button" onClick={() => void candidates.refetch()}>
          备选暂未载入，点击重试
        </button>
      )}
      {aiReviewPicks.length > 0 && (
        <div className="space-y-1.5 border-t border-hairline pt-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="flex items-center gap-1 text-[11px] font-bold text-optic">
              <Sparkles className="h-3 w-3" />
              公开研判 · 明日备选 {aiReviewPicks.length} 只
            </span>
            <Link href="/agent?mode=intel" className="text-[10px] text-optic hover:underline">
              查看研判 →
            </Link>
          </div>
          <div className="space-y-1">
            {aiReviewPicks.map((pk) => (
              <div
                key={pk.pick_id}
                className="flex items-center justify-between gap-2 border-t border-hairline py-1.5 text-xs"
              >
                <div className="min-w-0 flex-1">
                  <button
                    type="button"
                    data-preview-symbol={pk.symbol}
                    data-stock-name={pk.name}
                    onClick={() => selectStock(pk.symbol, true)}
                    className="font-bold text-ink1 hover:text-optic"
                  >
                    {pk.grade === "S" ? "重点" : "关注"}　{pk.name}
                    {pk.synced && <span className="ml-1 rounded bg-optic/10 px-1 text-optic">已同步</span>}
                  </button>
                  <span className="font-mono-num ml-1.5 text-[10px] text-ink2">
                    低吸 {fmtPrice(pk.strike_low)}~{fmtPrice(pk.strike_high)} · 止损 {fmtPrice(pk.stop_price)}
                  </span>
                </div>
                <button
                  type="button"
                  onClick={() => addPick(pk.symbol, pk.name)}
                  className="shrink-0 rounded bg-optic/15 px-1.5 py-0.5 text-[10px] font-semibold text-optic hover:bg-optic hover:text-[var(--control-ink)]"
                >
                  +明日关注
                </button>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Instant Veteran Tactical Readout (Zero-Wait Real Data) */}
      {playScript && (
        <div className="space-y-2 border-t border-hairline pt-2">
          <div className="flex items-center justify-between gap-2 border-b border-hairline pb-1.5">
            <span className="font-bold text-gold">{playScript.headline}</span>
            <span className="font-mono-num shrink-0 text-[10px] text-ink2">{tradeDate}</span>
          </div>

          <p className="text-[11px] leading-relaxed text-ink1">{playScript.market_read}</p>

          <div className="grid grid-cols-1 gap-2 md:grid-cols-3">
            <div className="border-l-2 border-up/50 bg-up/5 p-2">
              <div className="text-[10.5px] font-bold text-up">先手 / 持仓应对</div>
              <p className="mt-0.5 text-[11px] leading-relaxed text-ink1">{playScript.first_hand_plan}</p>
            </div>
            <div className="border-l-2 border-optic/50 bg-optic/5 p-2">
              <div className="text-[10.5px] font-bold text-optic">后手 / 空仓打法</div>
              <p className="mt-0.5 text-[11px] leading-relaxed text-ink1">{playScript.second_hand_plan}</p>
            </div>
            <div className="border-l-2 border-down/50 bg-down/5 p-2">
              <div className="flex items-center gap-1 text-[10.5px] font-bold text-down">
                <ShieldAlert className="h-3 w-3" />
                明日避坑红线
              </div>
              <p className="mt-0.5 text-[11px] leading-relaxed text-ink2">{playScript.avoid_list_note}</p>
            </div>
          </div>

          {/* 09:25 Concrete Anchor Wind-Vanes */}
          {playScript.anchors.length > 0 && (
            <div className="border-t border-hairline pt-2">
              <div className="mb-1.5 flex items-center gap-1 text-[10.5px] font-bold text-ink1">
                <Compass className="h-3 w-3 text-gold" />
                明早 09:25 必盯风向标（看它们定全天情绪）
              </div>
              <div className="space-y-1.5">
                {playScript.anchors.map((anc) => {
                  const inPlan = sopPicks.includes(anc.symbol);
                  return (
                    <div key={anc.symbol} className="border-t border-hairline py-1.5">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex min-w-0 items-center gap-1.5">
                          <span className="shrink-0 rounded bg-gold/15 px-1 py-0.5 text-[9.5px] font-bold text-gold">
                            {anc.role}
                          </span>
                          <button
                            type="button"
                            data-preview-symbol={anc.symbol}
                            data-stock-name={anc.name}
                            onClick={() => selectStock(anc.symbol, true)}
                            className="truncate font-bold text-ink1 hover:text-optic"
                          >
                            {anc.name}
                          </button>
                          <span className="font-mono-num text-[10px] text-ink2">{anc.code}</span>
                          {anc.boards > 0 && (
                            <span className="font-mono-num rounded bg-up/15 px-1 text-[9.5px] font-bold text-up">
                              {anc.boards}板
                            </span>
                          )}
                        </div>
                        <div className="flex shrink-0 items-center gap-1.5">
                          <span
                            className={`font-mono-num text-[10.5px] font-bold ${
                              anc.pct_chg >= 0 ? "text-up" : "text-down"
                            }`}
                          >
                            {fmtPct(anc.pct_chg)}
                          </span>
                          <button
                            type="button"
                            onClick={() => addPick(anc.symbol, anc.name)}
                            className={`flex items-center gap-0.5 rounded px-1.5 py-0.5 text-[9.5px] font-semibold ${
                              inPlan
                                ? "bg-gold/15 text-gold"
                                : "bg-optic/15 text-optic hover:bg-optic hover:text-[var(--control-ink)]"
                            }`}
                          >
                            <Plus className="h-2.5 w-2.5" />
                            {inPlan ? "已加" : "关注"}
                          </button>
                        </div>
                      </div>
                      <p className="mt-1 text-[10.5px] leading-snug text-ink2">{anc.watch_point}</p>
                    </div>
                  );
                })}
              </div>
            </div>
          )}
        </div>
      )}

      </div>
      {/* Quick Emotion Regime Presets & Mainline Edit */}
      <div className="min-w-0 space-y-2 border-t border-hairline pt-3 xl:col-span-5 xl:border-l xl:border-t-0 xl:pl-4 xl:pt-0">
        <div className="flex items-center gap-1.5 font-bold text-ink1">
          <ClipboardList className="h-3.5 w-3.5 text-optic" />
          个人明日执行计划（可保存至账户）
        </div>

        <div>
          <div className="mb-1 flex flex-wrap gap-1">
            {["高潮强分歧", "顺风主升", "启动试错", "退潮防守"].map((label, idx) => (
              <button
                key={label}
                type="button"
                onClick={() => setSopFields({ sopRegime: REGIME_PRESETS[idx] })}
                className={`rounded border px-2 py-0.5 text-[10px] transition-colors ${
                  sopRegime === REGIME_PRESETS[idx]
                    ? "border-optic bg-optic/15 font-semibold text-optic"
                    : "border-hairline bg-subtle text-ink2 hover:text-ink1"
                }`}
              >
                {label}
              </button>
            ))}
          </div>
          <input
            maxLength={128}
            value={sopRegime}
            onChange={(e) => setSopFields({ sopRegime: e.target.value })}
            placeholder="大盘情绪定性与明日总仓位上限"
            className="w-full rounded-[5px] border border-hairline bg-subtle px-2.5 py-1.5 text-xs text-ink1 outline-none focus:border-optic"
          />
        </div>

        <input
          maxLength={128}
          value={sopTheme}
          onChange={(e) => setSopFields({ sopTheme: e.target.value })}
          placeholder="明日聚焦核心主线（如：芯片 + 算力 + 机器人）"
          className="w-full rounded-[5px] border border-hairline bg-subtle px-2.5 py-1.5 text-xs text-ink1 outline-none focus:border-optic"
        />

        {/* Interactive Picked Watch Symbols */}
        <div className="rounded-[5px] border border-hairline bg-subtle/50 p-2">
          <div className="mb-1 flex items-center justify-between text-[10.5px]">
            <span className="font-semibold text-ink1">明日重点关注池（{sopPicks.length} 只）</span>
            <span className="text-[10px] text-ink2">从主线、信号或龙虎榜加入</span>
          </div>
          {sopPicks.length === 0 ? (
            <div className="py-1.5 text-center text-[10.5px] text-ink2">
              暂未加入标的，可点左侧龙头或上方风向标快捷加入
            </div>
          ) : (
            <div className="flex flex-wrap gap-1">
              {sopPicks.map((sym) => (
                <span
                  key={sym}
                  className="font-mono-num inline-flex items-center gap-1 rounded border border-optic/35 bg-optic/10 px-1.5 py-0.5 text-[10.5px] font-medium text-optic"
                >
                  <button
                    type="button"
                    data-preview-symbol={sym}
                    onClick={() => selectStock(sym, true)}
                    className="hover:underline"
                  >
                    {sym}
                  </button>
                  <button
                    type="button"
                    onClick={() => removePick(sym)}
                    title="移出明日计划"
                    className="text-ink2 hover:text-up"
                  >
                    <X className="h-2.5 w-2.5" />
                  </button>
                </span>
              ))}
            </div>
          )}
        </div>

        {/* Editable / Copyable Plan Text */}
        <div>
          <div className="mb-1 flex items-center justify-between text-[10.5px] text-ink2">
            <span>盘前执行纪要（可直接编辑或一键复制）</span>
            {aiDraft && (
              <button type="button" onClick={() => setAiDraft("")} className="text-[10px] text-optic hover:underline">
                恢复当日剧本汇总
              </button>
            )}
          </div>
          <textarea
            rows={7}
            value={aiDraft || buildPlanText()}
            onChange={(e) => setAiDraft(e.target.value)}
            className="font-mono-num w-full rounded-[5px] border border-hairline bg-subtle p-2 text-[10.5px] leading-relaxed text-ink1 outline-none focus:border-optic"
          />
        </div>

        <div className="flex items-center justify-between gap-2 pt-0.5">
          <button
            type="button"
            onClick={handleSave}
            className="flex flex-1 items-center justify-center gap-1.5 rounded-[5px] border border-optic/50 bg-optic/15 py-1.5 text-xs font-semibold text-optic hover:bg-optic/25"
          >
            <Check className="h-3.5 w-3.5" />
            保存明日计划
          </button>
          <button
            type="button"
            onClick={handleCopy}
            className="flex flex-1 items-center justify-center gap-1.5 rounded-[5px] bg-gold py-1.5 text-xs font-bold text-[var(--gold-ink)] hover:brightness-105"
          >
            <ClipboardCopy className="h-3.5 w-3.5" />
            复制全文
          </button>
        </div>
      </div>
    </div>
  );
}
