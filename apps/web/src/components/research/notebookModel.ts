import type { ResearchHorizon, ResearchNote } from "@/lib/researchNotesApi";

export const periods = { general: "综合", short: "短线", trend: "趋势" } as const;
export const horizons = Object.keys(periods) as ResearchHorizon[];
export type Filter = ResearchHorizon | "all";

export function draftKey(symbol: string, horizon: ResearchHorizon) {
  return horizon === "general" ? symbol : symbol + "/" + horizon;
}

export function trackingHref(note: Pick<ResearchNote, "id" | "symbol">) {
  return "/research?" + new URLSearchParams({ tab: "tasks", symbol: note.symbol, note: note.id });
}

export function beforeDecision(note: ResearchNote, day = note.tracking?.as_of) {
  return predatesDecision(note.updated_at ?? note.created_at, day);
}

export function predatesDecision(saved: string, day?: string | null) {
  if (!day) return false;
  const stamp = Date.parse(saved);
  return Number.isFinite(stamp) && stamp > Date.parse(day + "T15:00:00+08:00");
}

export function filterNotes(
  notes: ResearchNote[],
  tasks: boolean,
  horizon: Filter,
  symbol: string | null,
  focused?: string
) {
  const visible = notes.filter(
    (n) =>
      (!tasks || n.tracking) &&
      (!focused || n.id === focused) &&
      (!symbol || n.symbol === symbol) &&
      (horizon === "all" || (n.horizon ?? "general") === horizon)
  );
  if (tasks) {
    const rank = (n: ResearchNote) =>
      !n.tracking?.active ? 3 : n.tracking.status === "due" ? 0 : n.last_attempt?.issue ? 1 : 2;
    visible.sort((a, b) => rank(a) - rank(b) || (a.deadline ?? "z").localeCompare(b.deadline ?? "z"));
  }
  return visible;
}

export function followUp(note: ResearchNote, source?: { as_of: string; evidence: string }) {
  const day = source?.as_of ?? note.tracking?.as_of;
  const evidence = source?.evidence || note.tracking?.evidence || note.evidence;
  const scope = source ? "只按以下已留存的当日资料复查，不引用后续走势。" : "列出支持证据、反证和资料缺口。";
  return [
    "核对" + periods[note.horizon ?? "general"] + "判断。" + scope,
    beforeDecision(note, day) && "该收盘记录早于当前判断，仅作历史参照。",
    "原判断：" + note.thesis.slice(0, 140),
    note.counter && "失效条件：" + note.counter.slice(0, 75),
    evidence && (day ? "收盘记录 " + day : "原始依据") + "：" + evidence.slice(0, 95),
  ]
    .filter(Boolean)
    .join("\n")
    .slice(0, 400);
}

export function checkTime(iso: string | null) {
  if (!iso || !Number.isFinite(Date.parse(iso))) return "时间未留存";
  return new Intl.DateTimeFormat("sv-SE", {
    timeZone: "Asia/Shanghai",
    hourCycle: "h23",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(new Date(iso));
}

/** Preserve a share of every non-empty section when several long fields share a single excerpt. */
export function challengeBackground(note: Partial<ResearchNote>, selection?: string, quote?: string) {
  const fields = [
    ["标题", note.title],
    ["我的判断（待核验）", note.thesis],
    ["已知反证", note.opposing],
    ["失效条件", note.counter],
    ["原始依据", note.evidence],
    ["来源", note.sources?.map((s) => checkTime(s.first_seen) + " " + s.source + " · " + s.title).join("\n")],
    ["带入线索", selection],
    ["日线记录", quote],
  ].flatMap(([label, value]) => (value?.trim() ? [{ label: label + "　", value: value.trim() }] : []));
  let remaining = 2000 - fields.reduce((n, f) => n + f.label.length + 1, 0);
  const limits = new Map<string, number>();
  [...fields]
    .sort((a, b) => a.value.length - b.value.length)
    .forEach(({ label, value }, i) => {
      const n = Math.min(value.length, Math.floor(remaining / (fields.length - i)));
      limits.set(label, n);
      remaining -= n;
    });
  let clipped = false;
  const excerpt = fields
    .map(({ label, value }) => {
      const n = limits.get(label) ?? 0;
      if (value.length <= n) return label + value;
      clipped = true;
      return label + value.slice(0, n - 1).replace(/[\uD800-\uDBFF]$/, "") + "…";
    })
    .join("\n");
  return { excerpt, clipped };
}
