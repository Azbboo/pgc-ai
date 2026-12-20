"use client";
import type { AdvisorThoughtState } from "@/components/advisor/advisorTypes";

import type { AgentPickItem, AgentProposalItem } from "@/types/tradingAgent";

export interface PersonaViewCard {
  persona_id: string;
  display_name: string;
  archetype_label: string;
  stance: string;
  view: string;
}

export interface ChatToolStep {
  tool: string;
  label: string;
  ok: boolean;
}

export interface StructuredVerdictCard {
  stance: string;
  trigger_zone: string;
  invalidation_rule: string;
  bear_risk: string;
}

export interface WarRoomChatTurn extends AdvisorThoughtState {
  symbol?: string;
  id: string;
  role: "user" | "advisor";
  text: string;
  isStreaming?: boolean;
  stopped?: boolean;
  interrupted?: boolean;
  replaced?: boolean;
  statusLabel?: string;
  engineMode?: string;
  verdictCard?: StructuredVerdictCard;
  tools?: ChatToolStep[];
  personas?: PersonaViewCard[];
  picks?: AgentPickItem[];
  proposals?: AgentProposalItem[];
}

const INDEX_LABELS: Record<string, string> = {
  BEAR: "指数偏弱",
  BULL: "指数偏强",
  NEUTRAL: "指数震荡",
  RANGE: "区间震荡",
  MIXED: "指数分化",
};

export function indexLabel(value: string) {
  const key = (value || "").trim().toUpperCase();
  return INDEX_LABELS[key] ?? (/[\u4e00-\u9fff]/.test(value) ? value : "指数待确认");
}

const STRENGTH_LABELS: Record<string, string> = {
  HIGH: "强", STRONG: "强", MEDIUM: "中", MID: "中", LOW: "弱", WEAK: "弱",
};

export function formatIntelText(text: string) {
  return (text || "")
    .replace(/(催化强度[：:]\s*)([A-Z_]+)/g, (_, prefix, value) => prefix + (STRENGTH_LABELS[value] ?? "待确认"))
    .replace(/\b(BEAR|BULL|NEUTRAL|RANGE|MIXED)\b/g, indexLabel);
}

export function gradeCls(grade: string): string {
  if (grade === "S") return "border-up/60 bg-up/15 text-up";
  if (grade === "A") return "border-optic/60 bg-optic/15 text-optic";
  if (grade === "AVOID") return "border-purpleWarn/60 bg-purpleWarn/15 text-purpleWarn";
  return "border-gold/50 bg-gold/15 text-gold";
}

export function gradeTitle(grade: string): string {
  if (grade === "S") return "重点";
  if (grade === "A") return "关注";
  if (grade === "AVOID") return "排雷回避";
  return "观察";
}

export function shortCode(symbol: string): string {
  return (symbol || "").split(".")[0] || symbol;
}

export type IntelHubTab = "kol" | "feed";

export function resolveIntelHubTab(mode: string | null | undefined): IntelHubTab {
  const clean = (mode ?? "").trim().toLowerCase();
  if (clean === "kol") return "kol";
  return "feed";
}

const BRIEF_SLOT_LABELS: Record<string, string> = {
  PREMARKET_0845: "08:45 盘前定调",
  AUCTION_0926: "09:26 竞价定格",
  INTRADAY_ALERT: "盘中哨兵",
  POSTMARKET_1525: "15:25 盘后复盘",
  POSTMARKET_1730: "17:30 盘后剧本",
};

export function formatBriefSlotLabel(slotKind: string): string {
  const clean = (slotKind || "").trim();
  if (!clean) return "每日简报";
  return BRIEF_SLOT_LABELS[clean] ?? (/^[A-Z0-9_]+$/.test(clean) ? "每日简报" : clean);
}

const ACTION_VERDICT_LABELS: Record<string, string> = {
  BUY_PLAN: "低吸计划",
  AUCTION_CONFIRM: "竞价确认出手",
  AUCTION_ABORT: "竞价放弃回避",
  HARD_VETO: "风控硬否决",
  TAKE_PROFIT: "止盈兑现",
};

export function formatActionVerdictLabel(verdict: string): string {
  const key = (verdict || "").trim().toUpperCase();
  if (!key) return "观察记录";
  return ACTION_VERDICT_LABELS[key] ?? "实盘研判";
}

const PROPOSAL_TYPE_LABELS: Record<string, string> = {
  BATTLE_PLAN_UPSERT: "明日作战计划",
  MONITOR_RULE_CREATE: "盘中盯盘预警",
  RISK_BOOK_PLAN: "风控分仓槽位",
  STRATEGY_EVOLUTION: "策略影子进化",
};

export function formatProposalTypeLabel(proposalType: string): string {
  const key = (proposalType || "").trim().toUpperCase();
  return PROPOSAL_TYPE_LABELS[key] ?? "待确认提案";
}

const MEMORY_LESSON_LABELS: Record<string, string> = {
  PREFERENCE:"交易习惯",
  MISTAKE: "吃面复盘",
  VETO_WIN: "避坑印证",
  PLAYBOOK_WIN: "战法印证",
};

export function formatMemoryLessonTypeLabel(lessonType: string): string {
  const key = (lessonType || "").trim().toUpperCase();
  return MEMORY_LESSON_LABELS[key] ?? "复盘案例";
}

export function formatMemoryScopeLabel(scope: string): string {
  return (scope || "").trim().toUpperCase() === "PLATFORM" ? "平台公共" : "个人沉淀";
}

export function formatFeedTime(publishedAt: string, tradeDate?: string): string {
  const raw = (publishedAt || "").trim();
  if (raw) {
    const hmMatch = raw.match(/\b(\d{2}:\d{2})(?::\d{2})?\b/);
    if (hmMatch?.[1]) return hmMatch[1];
    const dateOnlyMatch = raw.match(/^\d{4}-(\d{2}-\d{2})$/);
    if (dateOnlyMatch?.[1]) return dateOnlyMatch[1];
    const parsed = Date.parse(raw);
    if (Number.isFinite(parsed)) {
      const dt = new Date(parsed);
      const hh = String(dt.getHours()).padStart(2, "0");
      const mm = String(dt.getMinutes()).padStart(2, "0");
      return `${hh}:${mm}`;
    }
    const mdMatch = raw.match(/(\d{2}-\d{2})/);
    if (mdMatch?.[1]) return mdMatch[1];
  }
  const td = (tradeDate || "").trim();
  const tdMd = td.match(/(\d{2}-\d{2})$/);
  if (tdMd?.[1]) return tdMd[1];
  return td || "--:--";
}

export function catalystStrengthMeta(strength: string): { label: string; cls: string } {
  const norm = (strength || "").trim().toUpperCase();
  if (norm === "S" || norm === "HIGH" || norm === "STRONG" || norm === "强") {
    return { label: "强催化", cls: "border-up/45 bg-up/15 text-up" };
  }
  if (norm === "A" || norm === "MEDIUM" || norm === "MID" || norm === "中") {
    return { label: "重点关注", cls: "border-gold/45 bg-gold/15 text-gold" };
  }
  return { label: "常规跟踪", cls: "border-optic/40 bg-optic/12 text-optic" };
}

/** Clean formatted renderer for War Room replies — turns ### headings, - bullets & **bold** into crisp UI (zero raw Markdown markers). */
export function FormattedWarRoomText({
  text,
  streaming = false,
}: {
  text: string;
  streaming?: boolean;
}) {
  const lines = formatIntelText(text).split("\n");
  const renderInline = (line: string) => {
    const parts = line.split(/(\*\*[^*]+\*\*)/g);
    return parts.map((p, idx) =>
      p.startsWith("**") && p.endsWith("**") ? (
        <strong key={idx} className="font-semibold text-ink1">
          {p.slice(2, -2)}
        </strong>
      ) : (
        <span key={idx}>{p}</span>
      )
    );
  };

  return (
    <div className="space-y-1.5 text-[12px] leading-relaxed text-ink2">
      {lines.map((raw, i) => {
        const line = raw.trim();
        const isLast = i === lines.length - 1;
        if (!line) return <div key={i} className="h-0.5" />;

        if (line.startsWith("### ") || line.startsWith("## ")) {
          const title = line.replace(/^#{2,3}\s+/, "");
          return (
            <div
              key={i}
              className="flex items-center gap-1.5 pt-1 text-[12.5px] font-bold text-ink1"
            >
              <span className="h-3 w-1 shrink-0 rounded-full bg-optic" />
              <span>{renderInline(title)}</span>
              {streaming && isLast && (
                <span className="inline-block h-3.5 w-1.5 animate-pulse bg-optic align-middle" />
              )}
            </div>
          );
        }

        if (line.startsWith("- ") || line.startsWith("• ")) {
          const body = line.replace(/^[-•]\s+/, "");
          return (
            <div key={i} className="flex items-start gap-1.5 pl-0.5">
              <span className="mt-2 h-1 w-1 shrink-0 rounded-full bg-optic/80" />
              <span className="min-w-0 flex-1">
                {renderInline(body)}
                {streaming && isLast && (
                  <span className="ml-0.5 inline-block h-3.5 w-1.5 animate-pulse bg-optic align-middle" />
                )}
              </span>
            </div>
          );
        }

        return (
          <div key={i}>
            {renderInline(line)}
            {streaming && isLast && (
              <span className="ml-0.5 inline-block h-3.5 w-1.5 animate-pulse bg-optic align-middle" />
            )}
          </div>
        );
      })}
    </div>
  );
}
