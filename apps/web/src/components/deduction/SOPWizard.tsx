"use client";

import { useEffect, useRef, useState } from "react";
import { AdvisorDegradedBanner } from "@/components/advisor/AdvisorDegradedBanner";
import { readable, type AdvisorDegradedInfo } from "@/components/advisor/advisorTypes";
import { reviewHidden } from "./reviewGuards";
import { TomorrowPickStrip } from "./TomorrowPickStrip";
import { ReviewScript } from "./ReviewScript";
import {
  Check,
  ClipboardCopy,
  ClipboardList,
  RefreshCw,
  Sparkles,
  Swords,
  X,
} from "lucide-react";
import { editBook } from "@/lib/bookEdits";
import { reviewEdits } from "@/stores/bookState";
import { api } from "@/lib/api";
import { copyTextSafe, fmtPrice } from "@/lib/formatters";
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
  blocked?: ReadonlySet<string>;
}

export function SOPWizard(props: SOPWizardProps) {
  const hidden = useTerminalStore(reviewHidden);
  if (hidden) {
    return (
      <div className="flex flex-wrap items-center justify-between gap-3 p-4 text-sm text-ink2">
        <p>已开启隐私保护，复盘正文与个人计划已隐藏。</p>
        <button type="button" className="desk-button" disabled>复制全文</button>
      </div>
    );
  }
  return <PlanEditor {...props} />;
}

function PlanEditor({ tradeDate, playScript, blocked }: SOPWizardProps) {
  const sopRegime = useTerminalStore((s) => s.sopRegime);
  const sopTheme = useTerminalStore((s) => s.sopTheme);
  const sopPicks = useTerminalStore((s) => s.sopPicks);
  const setSopFields = useTerminalStore((s) => s.setSopFields);
  const slots = useTerminalStore((s) => s.slots);
  const accessToken = useAuthStore((s) => s.accessToken);
  const selectStock = useTerminalStore((s) => s.selectStock);
  const pushToast = useTerminalStore((s) => s.pushToast);
  const openGuestAuthGate = useGuestAuthGate();

  const [failure, setFailure] = useState<AdvisorDegradedInfo>();
  const [aiDraft, setAiDraft] = useState("");
  const [generating, setGenerating] = useState(false);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const context = useRef({ owner, tradeDate });
  context.current = { owner, tradeDate };
  useEffect(() => {
    setAiDraft("");
    setFailure(undefined);
    setGenerating(false);
  }, [owner, tradeDate]);

  const buildPlanText = () => {
    if (reviewHidden()) return "";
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
    if (reviewHidden() || !playScript) return;
    setSopFields({
      sopRegime: playScript.regime_preset,
      sopTheme: playScript.main_theme_line,
    });
    pushToast({
      title: "已同步当日情绪定性与主线（风向标仅作看盘锚定，未自动加入关注池）",
      tone: "success",
    });
  };

  const handleAiGenerate = async () => {
    if (reviewHidden()) return;
    if (!accessToken) {
      openGuestAuthGate("登录后可调用专属智能参谋生成盘后复盘与明日剧本");
      return;
    }
    const current = () => !reviewHidden() && context.current.owner === owner && context.current.tradeDate === tradeDate;
    setGenerating(true);
    try {
      const res = await api.dailyReview(accessToken, tradeDate);
      if (!current()) return;
      if (res.degraded) {
        setFailure({
          reason_code: res.reason_code ?? "provider_error",
          reason_cn: readable(res.reason_cn ?? res.content),
          facts_snapshot: res.facts_snapshot ?? {},
          retryable: res.retryable ?? true,
        });
        return;
      }
      setFailure(undefined);
      setAiDraft(readable(res.content));
      pushToast({
        title: `${readable(res.engine)}已生成《${tradeDate} 游资复盘与明日剧本》`,
        tone: "success",
      });
    } catch {
      if (current()) pushToast({ title: "生成失败，请稍后重试", tone: "danger" });
    } finally {
      if (current()) setGenerating(false);
    }
  };

  const handleCopy = async () => {
    if (reviewHidden()) return;
    const text = buildPlanText();
    if (!text || reviewHidden()) return;
    const ok = await copyTextSafe(text, () => !reviewHidden());
    if (reviewHidden()) return;
    pushToast({
      title: ok ? "《明日博弈计划》已复制到剪贴板" : "已准备好交易计划",
      tone: "success",
    });
  };

  const handleSave = async () => {
    if (reviewHidden()) return;
    if (!accessToken) {
      openGuestAuthGate("登录后可永久保存你的盘后复盘与明日交易计划");
      return;
    }
    try {
      const change = reviewEdits(useTerminalStore.getState());
      if (reviewHidden() || !(await editBook(accessToken, change)) || reviewHidden()) return;
      pushToast({ title: "复盘计划已保存至你的账户", tone: "success" });
    } catch (err) {
      if (reviewHidden()) return;
      pushToast({ title: "保存失败", description: String(err), tone: "danger" });
    }
  };

  const addPick = async (sym: string, name: string) => {
    const clean = sym.toUpperCase();
    if (reviewHidden() || blocked?.has(clean)) return;
    if (!accessToken) {
      openGuestAuthGate("登录后可保存并同步《明日博弈计划》关注标的");
      return;
    }
    if (sopPicks.includes(clean)) {
      pushToast({ title: `${name} 已在明日关注池`, tone: "info" });
      return;
    }
    if (reviewHidden()) return;
    const saved = await persistSopPicks(accessToken, [clean]);
    if (reviewHidden()) return;
    if (!saved) {
      pushToast({ title: "明日观察未能保存，请刷新后重试", tone: "warn" });
      return;
    }
    pushToast({ title: `已加入并保存明日关注：${name}`, tone: "success" });
  };

  const removePick = async (sym: string) => {
    if (reviewHidden()) return;
    if (!accessToken) {
      setSopFields({ sopPicks: sopPicks.filter((x) => x !== sym) });
      return;
    }
    if (!(await persistSopPicks(accessToken, [], [sym])) && !reviewHidden()) {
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
                title="只同步当日情绪定性与主线"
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

        <TomorrowPickStrip key={tradeDate} tradeDate={tradeDate} onAdd={addPick} blocked={blocked} />
        {failure && <AdvisorDegradedBanner info={failure} disabled={generating} retry={handleAiGenerate} />}
        {playScript && <ReviewScript tradeDate={tradeDate} playScript={{ ...playScript, anchors: playScript.anchors.filter((r) => !blocked?.has(r.symbol.toUpperCase())) }} onAdd={addPick} />}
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
