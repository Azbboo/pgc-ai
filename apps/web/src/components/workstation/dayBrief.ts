import type { ApiDisciplineNotice } from "@pgc-ai/api-contract";
import { cnSession, nextSession } from "@/lib/domesticSession";
import { pulseValue } from "@/lib/marketPulse";
import type { RollingDayPulse } from "@/types/core";
import type { ResearchNote } from "@/lib/researchNotesApi";
import { thesisLabels, type Fill, type Journal, type Plan } from "@/components/trade/journal";
import { cycleHistory, latestThesis } from "@/components/trade/reviewMetrics";
import { fmtPrice } from "@/lib/formatters";

export type DeskStart = "chart" | "overview" | "session";

export function chinaClock(now: Date) {
  const { day, phase } = cnSession(now);
  return { day, phase };
}

// This preference only applies to a fresh visit, never a timer over an active task.
export function startView(start: DeskStart, now: Date) {
  if (start === "session") {
    const { phase } = chinaClock(now);
    if (phase === "竞价" || phase === "等待开盘")
      return { watchPanel: "chart" as const, leftTab: "auction" as const };
    if (["盘前", "盘后", "周末", "休市", "午间"].includes(phase)) return { watchPanel: "overview" as const };
  }
  return { watchPanel: start === "overview" ? ("overview" as const) : ("chart" as const) };
}

export function adjacent(day?: RollingDayPulse, prev?: RollingDayPulse) {
  return !!day?.iso && !!prev?.iso && nextSession(day.iso, -1) === prev.iso;
}

export function readPulse(day?: RollingDayPulse, prev?: RollingDayPulse) {
  const up = pulseValue(day, "zt"),
    down = pulseValue(day, "dt");
  const turnover = pulseValue(day, "amtYi"),
    earlier = adjacent(day, prev) ? pulseValue(prev, "amtYi") : null;
  const pct = turnover != null && earlier && earlier > 0 ? (turnover / earlier - 1) * 100 : null;
  const change =
    pct == null || !Number.isFinite(pct)
      ? ""
      : Math.abs(pct) < 0.05
        ? "成交额基本持平"
        : "成交额较前日" + (pct > 0 ? "增加 " : "减少 ") + fmtPrice(Math.abs(pct), 1) + "%";
  const limits = [up != null ? up + " 家涨停" : "", down != null ? down + " 家跌停" : ""]
    .filter(Boolean)
    .join("，");
  return [change, limits].filter(Boolean).join("，") || "等待可核对的市场快照";
}

export type BriefEvent = {
  id: string;
  symbol: string;
  label: string;
  text: string;
  badge?: string;
  source?: string;
  date: string;
  link: string;
  priority: number;
  type: "position" | "plan" | "research" | "limit";
};

// Strip only leading machine metadata. Keep user notes and bracketed evidence intact.
function planSummary(plan: Plan) {
  const source = plan.source?.trim();
  const badge = plan.status?.trim();
  const metadata = new Set([source, badge, "AI精选自动"]);
  let text = plan.goal?.trim() || "";
  while (text) {
    const withoutGrade = text.replace(/^【[SAB]级(?:\s*[·・][^】]*)?】[\s·]*/u, "");
    const separator = withoutGrade.indexOf("·");
    if (separator < 0 || !metadata.has(withoutGrade.slice(0, separator).trim())) {
      text = withoutGrade;
      break;
    }
    text = withoutGrade.slice(separator + 1).trimStart();
  }
  return { source: source === badge ? undefined : source, badge, text };
}

export function personalBrief(
  journal: Journal | undefined,
  plans: Plan[],
  notes: ResearchNote[],
  limits: ApiDisciplineNotice[] = []
) {
  const rows: BriefEvent[] = [];
  if (journal?.account === "actual") {
    for (const issue of limits) {
      if (issue.rule_type === "invalid_thesis") continue; // includes the review's book below
      rows.push({
        id: ["exposure", issue.rule_type, issue.name, issue.symbol].join("/"),
        type: "limit",
        priority: 0,
        label: issue.rule_type === "industry_limit" ? "行业集中" : "单股集中",
        text: issue.message,
        date: "全部真实组合",
        symbol: issue.symbol,
        link: "/trade?" + new URLSearchParams({ tab: "risk", book: issue.book_id, focusStock: issue.symbol }),
      });
    }
    // Closing a position in one book must retire its review even while another book holds the stock.
    const books = new Map<string, Fill[]>();
    for (const f of journal.fills) {
      const key = f.book_id ?? "main";
      if (!books.has(key)) books.set(key, []);
      books.get(key)!.push(f);
    }
    const active = [...books.values()].flatMap((fills) =>
      cycleHistory(fills, journal.adjustments).filter((c) => c.quantity > 0)
    );
    for (const p of journal.positions) {
      const held = active.filter((c) => c.symbol === p.symbol);
      const assessments = held.map((c) => latestThesis(c.rows));
      const review =
        assessments.find((f) => f?.thesis === "invalid") ??
        assessments.find((f) => f?.thesis && f.thesis !== "valid") ??
        assessments[0];
      const book = review?.book_id ?? held[0]?.rows[0].book_id ?? p.book_ids?.[0];
      const thesis = review?.thesis;
      const recheck = thesis && thesis !== "valid";
      const price = p.close;
      const quoted = Boolean(journal.as_of && price && price > 0 && Number.isFinite(price));
      const pnl = quoted && p.unrealized != null && Number.isFinite(p.unrealized) ? p.unrealized : null;
      const mark =
        (p.factor_day ? p.factor_day + " 复权因子变化，核对送转与分红 · " : "") +
        ((p.book_ids?.length ?? held.length) > 1 ? "多组合合计 · " : "") +
        (quoted
          ? "持仓收盘 " + fmtPrice(price) + (pnl == null ? "" : " · 浮动盈亏 " + fmtPrice(pnl) + " 元")
          : "持仓缺少对应日收盘价");
      rows.push({
        id: "holding/" + p.symbol,
        symbol: p.symbol,
        type: "position",
        label: p.name || p.symbol.slice(0, 6),
        date: journal.as_of || "日期待核对",
        text: recheck ? "本人复核 · " + thesisLabels[thesis] + " · " + mark : mark,
        priority: thesis === "invalid" ? 0 : recheck || p.factor_day || (pnl != null && pnl < 0) ? 1 : 3,
        link:
          "/trade?" +
          new URLSearchParams({
            tab: recheck || p.factor_day ? "risk" : "positions",
            book: book ?? "main",
            focusStock: p.symbol,
          }),
      });
    }
  }
  for (const plan of plans) {
    const risk = ["跌破防守", "收盘不高于防守价"].includes(plan.status);
    const important = ["已触发", "到达区间", "触及目标", "收盘已达目标价", "收盘在区间内"].includes(
      plan.status
    );
    const at = plan.book?.recorded_at ?? plan.saved_at;
    const date = plan.quote?.day || (at && cnSession(new Date(at)).day) || "日期待核对";
    rows.push({
      id: plan.id,
      symbol: plan.symbol,
      type: "plan",
      label: plan.name || plan.symbol.slice(0, 6),
      ...planSummary(plan),
      date,
      priority: risk ? 0 : important ? 1 : 2,
      link: "/trade?tab=plans&focusPlan=" + encodeURIComponent(plan.id),
    });
  }
  for (const note of notes) {
    const t = note.tracking;
    if (note.last_attempt?.issue || !t?.active || !t.as_of || !["updated", "due"].includes(t.status))
      continue;
    rows.push({
      id: "note/" + note.id,
      symbol: note.symbol,
      type: "research",
      label: note.symbol.slice(0, 6),
      text: [t.status === "due" ? "到期复核" : "跟踪更新", note.title, t.evidence].join(" · "),
      date: t.as_of,
      priority: t.status === "due" ? 2 : 4,
      link:
        "/research?tab=tasks&symbol=" +
        encodeURIComponent(note.symbol) +
        "&note=" +
        encodeURIComponent(note.id),
    });
  }
  const rank = { limit: 0, position: 1, plan: 2, research: 3 };
  return rows.sort(
    (a, b) => a.priority - b.priority || rank[a.type] - rank[b.type] || b.date.localeCompare(a.date)
  );
}

export function personalFocus(entries: BriefEvent[]) {
  const first = entries[0];
  if (first?.priority === 0) return "先查风险";
  if (first?.type === "position" && first.priority === 1) return "复核持仓";
  if (first?.type === "research" && first.priority === 2) return "到期核验";
  if (entries.some((row) => row.type === "plan")) return "先看计划";
  if (entries.some((row) => row.type === "position")) return "查看持仓";
  return "观察机会";
}
