import type { StrategyArenaPickItem } from "@/types/terminal";

export type CandidateScope = "all" | "focus" | "core";

type Evidence = { name: string; supports: boolean; detail: string };

export type CandidateEvaluation = {
  hits: number;
  groups: Evidence[];
  count: number;
  level: CandidateScope;
  reason: string;
  adjustment?: string;
  preference?: string;
};

export type CandidateSet = Record<CandidateScope, StrategyArenaPickItem[]> & {
  evaluations: Map<string, CandidateEvaluation>;
};

type Context = {
  blocked: boolean;
  protection?: string;
  demoted: boolean;
  preferredStage: boolean;
  stageLabel: string;
  interests?: ReadonlySet<string>;
};

function isFiniteNumber(n: unknown): n is number {
  return typeof n === "number" && Number.isFinite(n);
}

function evidenceFor(item: StrategyArenaPickItem, ctx: Context): Evidence[] {
  const f = item.factors ?? {};
  const { price, pct_chg: change, sector_zt_count: leaders } = item;
  const ma5 = item.levels?.ma5;
  const ma10 = item.levels?.ma10;
  const rising = isFiniteNumber(change) && change > 0;
  const trend = isFiniteNumber(ma5) && isFiniteNumber(ma10) && ma10 > 0 && ma5 > ma10 && price >= ma10;
  const priceDetail = [
    isFiniteNumber(change) ? `涨跌 ${change.toFixed(2)}%` : "缺涨跌幅",
    trend ? "五日线高于十日线，现价守住十日线" : "",
    isFiniteNumber(f.vol_mult) && f.vol_mult > 0 ? `量比 ${f.vol_mult.toFixed(2)}` : "",
  ]
    .filter(Boolean)
    .join(" · ");

  // Use one reported net flow. Turnover, volume and repeated strategy badges are not extra flows.
  const flow = [
    { name: "主力净额", value: f.main_net_yi },
    { name: "个股净额", value: f.mf_net_yi },
    { name: "龙虎榜净额", value: f.net_yi },
  ].find((entry) => isFiniteNumber(entry.value));
  const flowKnown =
    flow &&
    isFiniteNumber(flow.value) &&
    isFiniteNumber(item.amount_yi) &&
    item.amount_yi > 0 &&
    Math.abs(flow.value) <= item.amount_yi;
  const stageSupported = Boolean(ctx.stageLabel && ctx.preferredStage && !ctx.blocked);
  return [
    { name: "量价", supports: rising || trend, detail: priceDetail },
    {
      name: "资金",
      supports: !!flowKnown && isFiniteNumber(flow.value) && flow.value > 0,
      detail:
        flow && !flowKnown
          ? "资金与成交额不符，待核"
          : flow && isFiniteNumber(flow.value)
            ? `${flow.name} ${Number(flow.value.toPrecision(4))} 亿`
            : "缺个股资金净额",
    },
    {
      name: "板块",
      supports: isFiniteNumber(leaders) && leaders >= 2,
      detail: isFiniteNumber(leaders) && leaders >= 0 ? `板块涨停 ${leaders} 只` : "缺板块涨停数",
    },
    {
      name: "环境",
      supports: stageSupported,
      detail: ctx.blocked
        ? item.protection || ctx.protection || "触发策略保护"
        : !ctx.stageLabel
          ? "缺市场阶段"
          : `${ctx.stageLabel} · ${stageSupported ? "符合策略偏好" : "不在策略偏好阶段"}`,
    },
  ];
}

function evaluate(item: StrategyArenaPickItem, ctx: Context): CandidateEvaluation {
  const groups = evidenceFor(item, {
    ...ctx,
    blocked: ctx.blocked || Boolean(item.selection_blocked),
    preferredStage: item.preferred_stage ?? ctx.preferredStage,
  });
  const count = groups.filter((group) => group.supports).length;
  const supplemented = item.factors?.is_sector_member === true;
  const uniqueHits = new Set(item.matched_strategies?.map((s) => s.strategy_id)).size;
  const reported = item.hit_strategy_count;
  const hits = supplemented
    ? 0
    : uniqueHits || (isFiniteNumber(reported) && reported > 0 ? Math.floor(reported) : 1);
  let reason = "";
  if (supplemented) reason = "仅为板块成员";
  else if (item.insufficient_history) reason = "历史行情或对照不全";
  else if (ctx.blocked || item.selection_blocked)
    reason = item.protection || ctx.protection || "触发策略保护";
  else if (ctx.demoted) reason = "策略处于观察期";
  else if (item.risk_unverified) reason = "风险待核对";
  else if (item.unified_grade === "AVOID" || item.factors?.break_risk === "高") reason = "风险尚未解除";
  else if (item.fundamental_warnings?.length) reason = "基本面待核验";
  else if (
    !isFiniteNumber(item.price) ||
    item.price <= 0 ||
    !isFiniteNumber(item.pct_chg) ||
    !isFiniteNumber(item.amount_yi) ||
    item.amount_yi <= 0 ||
    !isFiniteNumber(item.score)
  )
    reason = "行情或评分不全";
  else if (count < 2) reason = "不足两组证据";
  else if (!groups[1].supports && !groups[2].supports) reason = "缺资金或板块支持";
  const adjustment =
    item.selection_guard && item.selection_guard.weight < 1 ? item.selection_guard.reason : undefined;
  return { groups, count, hits, reason, level: "all", adjustment };
}

function adjustedScore(row: StrategyArenaPickItem) {
  return row.score * (row.selection_guard?.weight ?? 1);
}

export function favorInterests(items: StrategyArenaPickItem[], interests?: ReadonlySet<string>) {
  if (!interests?.size) return items;
  const peers = items.filter((item) => interests.has(item.industry));
  const discovery = items.filter((item) => !interests.has(item.industry));
  if (!peers.length || !discovery.length) return items;
  // Within each group the original order is stable. At least one in three slots stays open to discovery.
  const result = [];
  let a = 0,
    b = 0;
  while (a < peers.length || b < discovery.length) {
    if (a >= peers.length || (b < discovery.length && result.length % 3 === 1)) result.push(discovery[b++]);
    else result.push(peers[a++]);
  }
  return result;
}

/** Apply thresholds before display sorting. Never relax evidence requirements to fill a quota. */
export function selectCandidates(rows: readonly StrategyArenaPickItem[], ctx: Context): CandidateSet {
  const result: CandidateSet = { all: [], focus: [], core: [], evaluations: new Map() };
  for (const item of rows) {
    if (result.evaluations.has(item.symbol)) continue;
    result.all.push(item);
    result.evaluations.set(item.symbol, evaluate(item, ctx));
  }
  const ranked = result.all
    .map((item) => ({ item, evaluation: result.evaluations.get(item.symbol)! }))
    .filter((row) => !row.evaluation.reason)
    .sort(
      (a, b) =>
        b.evaluation.count - a.evaluation.count ||
        adjustedScore(b.item) - adjustedScore(a.item) ||
        a.item.rank_idx - b.item.rank_idx ||
        a.item.symbol.localeCompare(b.item.symbol)
    );
  const focusIndustries = new Map<string, number>();
  const coreIndustries = new Map<string, number>();
  for (const { item, evaluation } of ranked) {
    const sector = item.industry?.trim();
    const industry =
      !sector || ["未知", "未分类", "其他", "A股", "--"].includes(sector) ? item.symbol : sector;
    const seenFocus = focusIndustries.get(industry) ?? 0;
    const seenCore = coreIndustries.get(industry) ?? 0;
    if (result.focus.length >= 20) evaluation.reason = "重点已满 20 只";
    else if (seenFocus >= 4) evaluation.reason = "同行业重点已满";
    else {
      result.focus.push(item);
      focusIndustries.set(industry, seenFocus + 1);
      evaluation.level = "focus";
      if (item.core_paused || item.selection_guard?.level === "pause") evaluation.reason = "策略暂停进入核心";
      else if (evaluation.count < 3) evaluation.reason = "核心需三组证据";
      else if (result.core.length >= 5) evaluation.reason = "核心已满 5 只";
      else if (seenCore >= 2) evaluation.reason = "同行业核心已满";
      else {
        result.core.push(item);
        coreIndustries.set(industry, seenCore + 1);
        evaluation.level = "core";
      }
    }
  }
  if (ctx.interests?.size) {
    // Reorder already-qualified names only. Turning off consent recovers the public set and order.
    result.focus = favorInterests(result.focus, ctx.interests);
    result.core = favorInterests(result.core, ctx.interests);
    for (const item of result.focus) {
      const label = ctx.interests.has(item.industry) ? "与自选或待买预案同行业" : "保留探索";
      result.evaluations.get(item.symbol)!.preference = label;
    }
  }
  return result;
}
