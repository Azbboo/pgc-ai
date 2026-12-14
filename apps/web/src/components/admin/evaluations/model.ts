import type {
  ApiAssessmentMethod,
  ApiJudgment,
  ApiAssessmentReport,
  ApiQualityScore,
  ApiRecentAssessment,
  ApiRoundResult,
} from "@pgc-ai/api-contract";

const date = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hourCycle: "h23",
});
export const stamp = (value: string) => date.format(new Date(value));
export const describe = (m: ApiAssessmentMethod) =>
  m.name + (m.model ? " · " + m.model : m.available ? " · 本地规则" : " · 服务未配置");
export const outcomes = { yes: "成立", no: "不成立", unknown: "资料不足" } satisfies Record<
  ApiJudgment["verdict"],
  string
>;
export const states = {
  queued: "排队中",
  running: "正在评测",
  complete: "已结束",
  cancelled: "已停止",
  expired: "已超时",
} satisfies Record<ApiRecentAssessment["state"], string>;
export const issues = {
  no_response: "未收到模型回答",
  format: "作答格式不完整",
  permission: "管理员权限已变动",
  budget: "达到平台预算上限",
  changed: "模板、模型或计价已变动",
  timeout: "执行超时",
  cancelled: "已手动停止",
  expired: "已过截止时间",
  service: "服务异常",
} satisfies Record<NonNullable<ApiRoundResult["issue"]>, string>;
export const active = (r?: ApiRecentAssessment) => r?.state === "running" || r?.state === "queued";
export const cost = (n: number | null) =>
  n == null ? "—" : n > 0 && n < 0.000001 ? "< ¥0.000001" : "¥" + n.toFixed(6);
export const elapsed = (n: number | null) =>
  n == null
    ? "—"
    : n >= 1000
      ? (n / 1000).toFixed(2) + " 秒"
      : n < 0.1
        ? "< 0.1 毫秒"
        : n.toFixed(1) + " 毫秒";
export const evidence = (ids: number[]) => (ids.length ? ids.map((i) => "〔" + i + "〕").join("") : "无引证");
export const score = (n: number, total: number) => (total > 0 ? +((n * 100) / total).toFixed(1) + "%" : "—");

export function lines(s: ApiQualityScore, model: boolean) {
  const rate = (n: number, d: number) => [score(n, d), n + " / " + d] as const;
  return [
    rate(s.facts, s.all_facts),
    rate(s.cited, s.needs_citations),
    rate(s.counters, s.processed),
    rate(s.timely, s.processed),
    rate(s.gaps, s.processed),
    [s.omitted, "共 " + s.total + " 题"],
    [s.unexpected, "项多余引用"],
    [s.failed, "共 " + s.processed + " 例"],
    [elapsed(s.median_ms), "有计时的案例"],
    model ? [cost(s.cost), "已计 " + s.priced + " 例"] : ["本地执行", "无模型调用"],
  ] as const;
}

export function misses(report: ApiAssessmentReport, index: number) {
  return report.results.some(
    (r) => r.case === index && (!!r.issue || r.details.some((d) => !d.correct || !d.traceable))
  );
}
