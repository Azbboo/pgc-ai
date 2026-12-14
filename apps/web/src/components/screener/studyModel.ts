import type { components } from "@pgc-ai/api-contract";
import { calendarState, nextSession } from "@/lib/domesticSession";
import { ApiError, request } from "@/lib/httpClient";

export const metrics = {
  pct: ["涨幅", "%"],
  amount: ["成交额", "亿"],
  price: ["收盘价", "元"],
  volume_ratio: ["量比", "倍"],
  turnover: ["换手率", "%"],
  flow: ["主力净流入", "亿"],
  change5: ["五日涨幅", "%"],
  gap5: ["距五日线", "%"],
  gap20: ["距二十日线", "%"],
} as const;
export const operators = { gte: "不低于", gt: "大于", lte: "不高于", lt: "小于" } as const;
type Schema = components["schemas"];

export type Clause = Schema["Criterion"];
export type Field = Clause["field"];
export type Op = Clause["op"];
export type Block = Schema["Block"];
export type Study = Required<Schema["Study"]>;
export type StudyPick = Schema["StudyPick"] & { status: "waiting" | "settled" | "missing" };
export type StudyDay = Omit<Schema["StudyDay"], "picks"> & { picks: StudyPick[] };
export type StudyResult = Omit<Schema["StudyResult"], "days"> & { study: Study; days: StudyDay[] };
export type SavedStudy = Schema["SavedStudy"] & { study: Study };
export type Ranking = Schema["RankingPreference"];

export const horizons = [1, 3, 5, 10, 20] as const satisfies readonly Study["horizon"][];
export function studyHorizon(value: number) {
  const horizon = horizons.find((day) => day === value);
  if (!horizon) throw new Error("观察周期可选 1、3、5、10、20 个交易日。");
  return horizon;
}

const base = "/strategy/lab";
export const lab = {
  days: (signal?: AbortSignal) => request<string[]>(base + "/days", { signal }),
  run: (study: Study, signal?: AbortSignal) =>
    request<StudyResult>(base + "/run", {
      method: "POST",
      body: JSON.stringify(study),
      signal,
    }),
  list: (key?: string, signal?: AbortSignal) =>
    request<SavedStudy[]>(base + "/studies" + (key ? "?key=" + encodeURIComponent(key) : ""), { signal }),
  open: (saved: SavedStudy, signal?: AbortSignal) =>
    request<SavedStudy & { result: StudyResult }>(
      base + "/studies/" + encodeURIComponent(saved.experiment_id) + "?revision=" + saved.revision,
      { signal }
    ),
  save: (label: string, result: StudyResult, prev?: SavedStudy) =>
    request<SavedStudy>(base + "/studies", {
      method: "POST",
      body: JSON.stringify({
        label,
        experiment_id: prev?.experiment_id ?? crypto.randomUUID().replaceAll("-", ""),
        revision: prev?.revision ?? 0,
        study: result.study,
        digest: result.digest,
      }),
    }),
  archive: (item: SavedStudy) =>
    request<SavedStudy>(base + "/studies", {
      method: "POST",
      body: JSON.stringify({
        experiment_id: item.experiment_id,
        revision: item.revision,
        action: item.archived ? "restore" : "archive",
      }),
    }),
  preference: (signal?: AbortSignal) => request<Ranking>(base + "/ranking", { signal }),
  consent: (input: Ranking) =>
    request<Ranking>(base + "/ranking", { method: "PUT", body: JSON.stringify(input) }),
};

export const fail = (e: unknown) =>
  e instanceof ApiError &&
  [409, 404, 403, 422].includes(e.status) &&
  /^[\u4e00-\u9fff]/.test(e.message) &&
  !/[A-Za-z_]/.test(e.message)
    ? e.message
    : "暂时未能完成，请核对条件后重试。";

const fields: [Field, RegExp][] = [
  ["gap20", /^(?:距离?|偏离)(?:20|二十)日(?:均)?线/],
  ["gap5", /^(?:距离?|偏离)(?:5|五)日(?:均)?线/],
  ["change5", /^(?:近)?(?:5|五)日(?:累计)?涨(?:跌)?幅/],
  ["pct", /^(?:今日|当日|日)?(?:涨跌幅|上涨幅度|涨幅|上涨)/],
  ["amount", /^(?:今日|当日|日)?成交(?:金额|额)/],
  ["price", /^(?:收盘价|价格|股价|现价)/],
  ["volume_ratio", /^量比/],
  ["turnover", /^换手率?/],
  ["flow", /^主力(?:资金)?净(?:流入|额|买入)/],
];
export function parseField(source: string): Field | undefined {
  return fields.find(([, re]) => source.replace(re, "") === "" && re.test(source))?.[0];
}

const words: [Op, RegExp][] = [
  ["gte", /^(?:>=|≥|不小于|不低于|大于等于|至少|达到)/],
  ["lte", /^(?:<=|≤|不大于|不高于|小于等于|不超过|至多|最多)/],
  ["gt", /^(?:>|高于|大于|超过|超出|超|多于)/],
  ["lt", /^(?:<|低于|小于|少于|不足)/],
];
const numberUnit = /^([+-]?(?:\d+(?:\.\d*)?|\.\d+))(%|亿元?|万元?|倍|元)?/;

export function numeric(field: Field, source: string) {
  const match = source.match(numberUnit);
  if (!match) return null;
  const unit = match[2];
  let value = Number(match[1]);
  if (metrics[field][1] === "亿") {
    if (!unit) return null;
    if (unit?.startsWith("万")) value /= 10000;
    else if (unit === "元") value /= 1e8;
    else if (unit && !unit.startsWith("亿")) return null;
  } else if (unit && unit !== metrics[field][1]) return null;
  if (!Number.isFinite(value) || Math.abs(value) > 100000) return null;
  return { value, rest: source.slice(match[0].length) };
}

function part(chunk: string): Clause[] | null {
  const price = chunk.replace(/^(?:价格|股价|现价|收盘价)/, "");
  const line =
    price.match(/^(站上|高于|低于)(五|5|20|二十)日(?:均)?线$/) ??
    price.match(/^(站在|在)(五|5|20|二十)日(?:均)?线(?:上方|之上)$/);
  if (line)
    return [
      {
        field: ["五", "5"].includes(line[2]) ? "gap5" : "gap20",
        op: line[1].endsWith("低于") ? "lt" : "gt",
        value: 0,
      },
    ];
  const found = fields.find(([, re]) => re.test(chunk));
  if (!found) return null;
  const [field, re] = found;
  const rest = chunk.replace(re, "");
  const operator = words.find(([, rx]) => rx.test(rest));
  if (operator) {
    const parsed = numeric(field, rest.replace(operator[1], ""));
    return parsed && !parsed.rest ? [{ field, op: operator[0], value: parsed.value }] : null;
  }
  const raw = rest.replace(/^(?:在|介于)/, "");
  const range = raw.match(
    /^([+-]?(?:\d+(?:\.\d*)?|\.\d+))([到至~—-][+-]?(?:\d+(?:\.\d*)?|\.\d+)(亿元?|万元?|元)(?:之间)?)$/
  );
  const first = numeric(field, range && metrics[field][1] === "亿" ? range[1] + range[3] + range[2] : raw);
  if (!first) return null;
  if (/^(及)?(以上|以下)$/.test(first.rest)) {
    return [{ field, op: first.rest.endsWith("以上") ? "gte" : "lte", value: first.value }];
  }
  if (!/^[到至~—-]/.test(first.rest)) return null;
  const upper = numeric(field, first.rest.slice(1).replace(/之间$/, ""));
  if (!upper || upper.rest || upper.value < first.value) return null;
  return [
    { field, op: "gte", value: first.value },
    { field, op: "lte", value: upper.value },
  ];
}

export function normalizeStudy(text: string) {
  return text
    .normalize("NFKC")
    .replace(/\s+/g, "")
    .replace(/负(?=\d)/g, "-")
    .replace(/百分之([+-]?(?:\d+(?:\.\d*)?|\.\d+))/g, "$1%");
}

/** Only a full parse may replace the visual tree. Unknown clauses cannot silently broaden a query. */
export function parseStudy(text: string): Block[] {
  const clean = normalizeStudy(text)
    .replace(/^(请)?(帮我)?(筛选出?|选出|找出|筛出|只看|选择|找)?/, "")
    .replace(/[。.]$/, "")
    .replace(/(的)?(个股|股票|标的)$/, "");
  const groups = clean.split(/,?或(?:者)?|；|;/);
  if (!clean || groups.length > 4) throw new Error("请输入 1 至 4 组条件。");
  return groups.map((group) => {
    const clauses: Clause[] = [];
    for (const chunk of group.split(/(?:,|、)?(?:并且|同时|而且|以及|且|并|和)|,|、/)) {
      const parsed = part(chunk);
      if (!parsed)
        throw new Error(
          "未识别「" + (chunk.slice(0, 30) || "空条件") + "」，请补全字段、比较关系和数值。原条件已保留。"
        );
      clauses.push(...parsed);
    }
    if (clauses.length > 8) throw new Error("每组最多 8 项条件，请精简后再试。");
    return { clauses };
  });
}

// Keep very small thresholds editable in decimal notation, including one yuan in 亿.
function decimal(value: number) {
  if (!Number.isFinite(value)) return "待填写";
  const [digits, power] = Math.abs(value).toString().split("e-");
  return power
    ? (value < 0 ? "-" : "") + "0." + "0".repeat(Number(power) - 1) + digits.replace(".", "")
    : String(value);
}

export function describe(groups: Block[]): string {
  return groups
    .map((g) =>
      g.clauses
        .map((c) => metrics[c.field][0] + operators[c.op] + decimal(c.value) + metrics[c.field][1])
        .join("，")
    )
    .join(" 或 ");
}

export function beginStudy(days: string[]): Study {
  return {
    groups: parseStudy("涨幅大于3%，成交额大于10亿"),
    start: days[Math.min(days.length - 1, 19)] ?? "",
    end: days[0] ?? "",
    rank: "amount",
    descending: true,
    daily_limit: 5,
    horizon: 1,
    cost_bps: 0,
  };
}

export function studySessions(start: string, end: string) {
  if (start > end || calendarState(start) !== "trading" || calendarState(end) !== "trading") return [];
  const days = [start];
  let day = start;
  while (day < end && days.length <= 60) {
    const next = nextSession(day);
    if (!next) return [];
    days.push(next);
    day = next;
  }
  return days;
}

export const lowerBound = (clause: Clause) => clause.op === "gt" || clause.op === "gte";
export function checkGroups(groups: Block[]) {
  if (!groups.length || groups.length > 4) return "请保留 1 至 4 组条件。";
  for (const [i, { clauses }] of groups.entries()) {
    if (!clauses.length || clauses.length > 8) return "每组需要 1 至 8 项条件。";
    for (const lo of clauses.filter(lowerBound)) {
      if (
        clauses.some(
          (hi) =>
            lo.field === hi.field &&
            !lowerBound(hi) &&
            (lo.value > hi.value || (lo.value === hi.value && (lo.op === "gt" || hi.op === "lt")))
        )
      ) {
        return "第 " + (i + 1) + " 组的" + metrics[lo.field][0] + "上下限冲突，请修改。";
      }
    }
  }
  return "";
}

export function invalid(spec: Study, days: string[]): string {
  if (!spec.start || !spec.end || !days.includes(spec.start) || !days.includes(spec.end))
    return "请选择已有收盘行情的交易日。";
  const span = studySessions(spec.start, spec.end);
  if (!span.length || span.length > 60) return "请选择先后有序的日期，最多 60 个交易日。";
  if (!Number.isInteger(spec.daily_limit) || spec.daily_limit < 1 || spec.daily_limit > 20)
    return "每天取 1 至 20 只，数量应为整数。";
  if (!horizons.includes(spec.horizon)) return "观察周期可选 1、3、5、10、20 个交易日。";
  if (!Number.isInteger(spec.cost_bps) || spec.cost_bps < 0 || spec.cost_bps > 200)
    return "总成本请输入 0 至 200 个基点。";
  if (spec.groups.some((g) => g.clauses.some((c) => !Number.isFinite(c.value) || Math.abs(c.value) > 100000)))
    return "请核对各条件数值。";
  return checkGroups(spec.groups);
}
