"use client";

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

export interface WarRoomChatTurn {
  id: string;
  role: "user" | "advisor";
  text: string;
  isStreaming?: boolean;
  stopped?: boolean;
  statusLabel?: string;
  engineMode?: string;
  tools?: ChatToolStep[];
  personas?: PersonaViewCard[];
  picks?: AgentPickItem[];
  proposals?: AgentProposalItem[];
}

export function gradeCls(grade: string): string {
  if (grade === "S") return "border-up/60 bg-up/15 text-up";
  if (grade === "A") return "border-optic/60 bg-optic/15 text-optic";
  if (grade === "AVOID") return "border-purpleWarn/60 bg-purpleWarn/15 text-purpleWarn";
  return "border-gold/50 bg-gold/15 text-gold";
}

export function gradeTitle(grade: string): string {
  if (grade === "S") return "S 重点";
  if (grade === "A") return "A 关注";
  if (grade === "AVOID") return "排雷回避";
  return "B 观察";
}

export function shortCode(symbol: string): string {
  return (symbol || "").split(".")[0] || symbol;
}

/** Clean formatted renderer for War Room replies — turns ### headings, - bullets & **bold** into crisp UI (zero raw Markdown markers). */
export function FormattedWarRoomText({
  text,
  streaming = false,
}: {
  text: string;
  streaming?: boolean;
}) {
  const lines = text.split("\n");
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
