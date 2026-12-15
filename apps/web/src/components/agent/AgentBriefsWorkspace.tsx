"use client";

import { useState } from "react";
import { ArrowLeft, MessageSquare } from "lucide-react";
import { useSheetField } from "@/hooks/useSheetField";
import type { AgentCatalystItem, AgentDailyBriefItem, AgentPickItem } from "@/types/tradingAgent";
import { formatBriefSlotLabel, formatIntelText, FormattedWarRoomText, shortCode } from "./warRoomFormat";

type Props = {
  briefs: AgentDailyBriefItem[];
  picks: AgentPickItem[];
  catalysts: AgentCatalystItem[];
  loading: boolean;
  failed: boolean;
  onInspect: (symbol: string) => void;
  onAsk: (prompt: string) => void;
  onPicks: () => void;
};

function BriefStamp({ brief }: { brief: AgentDailyBriefItem }) {
  const marker = brief.slot_kind.startsWith("POSTMARKET") ? "bg-gold" :
    brief.slot_kind.startsWith("AUCTION") ? "bg-up" : "bg-optic";
  return (
    <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] text-ink2">
      <time className="font-mono-num">{brief.trade_date}</time>
      <span className="font-mono-num inline-flex items-center gap-1 font-medium text-ink1">
        <span className={"size-1.5 rounded-full " + marker} />
        {formatBriefSlotLabel(brief.slot_kind)}
      </span>
      <span className="rounded border border-hairline bg-subtle px-1.5 py-0.5">
        {brief.engine_mode?.includes("大模型") ? "大模型研判" : "量化规则"}
      </span>
    </span>
  );
}

export function AgentBriefsWorkspace({ briefs, picks, catalysts, loading, failed, onInspect, onAsk, onPicks }: Props) {
  const [selected, setSelected] = useSheetField("agent/brief", "");
  const [directory, setDirectory] = useState(false);
  const timeline = briefs.slice().sort((a, b) =>
    b.trade_date.localeCompare(a.trade_date) || (b.created_at || "").localeCompare(a.created_at || "")
  );
  const brief = timeline.find((item) => item.brief_id === selected) ?? timeline[0];

  if (!brief) return (
    <div role="status" className="flex flex-1 flex-col items-center justify-center gap-4 bg-panel p-8 text-center text-sm text-ink2">
      {loading ? "正在读取简报…" : failed ? "暂时无法读取简报。" : "今日暂未生成盘前/盘后简报，开盘前与收盘后会自动更新"}
      {!loading && (
        <button className="desk-button" onClick={() => onAsk("请总结今日盘面，注明数据日期、市场情绪、主线与风险。")}>
          <MessageSquare size={14} /> 去问参谋总结今日盘面
        </button>
      )}
    </div>
  );

  const related = picks.filter((p) => p.trade_date === brief.trade_date);
  const themes = catalysts.filter((c) => c.trade_date === brief.trade_date);
  const title = formatIntelText(brief.title) || formatBriefSlotLabel(brief.slot_kind);
  const question = "请深挖 " + brief.trade_date + " " + formatBriefSlotLabel(brief.slot_kind) +
    "《" + title.slice(0, 80) + "》，分开列出证据、风险和需要复核的条件。简报摘录：" + brief.summary_md.slice(0, 580);

  return (
    <div className="grid min-h-0 flex-1 grid-cols-1 border-x border-b border-hairline bg-panel lg:grid-cols-12 lg:grid-rows-1 lg:overflow-hidden">
      <aside aria-label="简报目录" className={(directory ? "block" : "hidden") +
        " desk-scroll min-h-0 overflow-y-auto bg-rail/50 lg:col-span-4 lg:block lg:border-r lg:border-hairline"}>
        {timeline.map((row) => {
          const current = row.brief_id === brief.brief_id;
          return (
            <button key={row.brief_id} type="button" aria-pressed={current}
              className={"relative block w-full border-b border-hairline p-4 text-left hover:bg-subtle " +
                (current ? "bg-[var(--control-selected)] before:absolute before:inset-y-0 before:left-0 before:w-0.5 before:bg-optic" : "")}
              onClick={() => { setSelected(row.brief_id); setDirectory(false); }}>
              <BriefStamp brief={row} />
              <span className="font-mono-num mt-2 line-clamp-2 break-words text-[13px] font-semibold text-ink1">
                {formatIntelText(row.title) || "每日简报"}
              </span>
            </button>
          );
        })}
      </aside>
      <article key={brief.brief_id} aria-label="简报正文" className={(directory ? "hidden" : "block") +
        " desk-scroll min-h-0 min-w-0 overflow-y-auto p-4 [overflow-wrap:anywhere] lg:col-span-8 lg:block lg:px-8 lg:py-6"}>
        <div className="mx-auto max-w-[76ch]">
          <button className="desk-button mb-4 lg:!hidden" onClick={() => setDirectory(true)}>
            <ArrowLeft size={14} /> 简报目录
          </button>
          <header className="mb-5 space-y-3 border-b border-hairline pb-4">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <BriefStamp brief={brief} />
              <button className="desk-button" onClick={() => onAsk(question)}>
                <MessageSquare size={14} /> 问参谋深挖这份简报
              </button>
            </div>
            <h2 className="font-mono-num text-lg font-semibold leading-snug text-ink1">{title}</h2>
          </header>
          <div className="font-mono-num tabular-nums [&>div]:space-y-3 [&>div]:text-sm [&>div]:leading-7 [&>div>div.font-bold]:text-[15px]">
            <FormattedWarRoomText text={brief.summary_md || "这份简报暂无正文。"} />
          </div>
          {(related.length > 0 || themes.length > 0) && (
            <footer className="mt-6 flex flex-wrap items-center gap-2 border-t border-hairline pt-4 text-xs text-ink2">
              <button className="desk-button !rounded-full" onClick={onPicks}>今日精选 →</button>
              {themes.slice(0, 2).map((c) => (
                <span key={c.catalyst_id} className="max-w-full truncate">{formatIntelText(c.title)}</span>
              ))}
              {related.slice(0, 6).map((p) => (
                <button key={p.pick_id} className="desk-button !rounded-full" onClick={() => onInspect(p.symbol)}>
                  {p.name || shortCode(p.symbol)}
                </button>
              ))}
            </footer>
          )}
        </div>
      </article>
    </div>
  );
}
