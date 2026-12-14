import type { paths, ApiQualityCase } from "@pgc-ai/api-contract";

export type Check = paths["/api/v1/admin/quality"]["get"]["response"]["checks"][number];
export type Case = ApiQualityCase;
export type Scope = "all" | "issues" | "tracked" | "CN_A" | "US";
export const labels = {
  pass: "通过",
  attention: "待核对",
  error: "异常",
  unknown: "缺依据",
  idle: "时段外",
} satisfies Record<Check["state"], string>;

export const pages: Record<string, string> = {
  "/": "看盘",
  "/screener": "选股",
  "/research": "个股研究",
  "/trade": "交易",
  "/theme": "主线",
  "/echelon": "梯队",
  "/atlas": "行业图谱",
  "/replay": "回放",
  "/us/stocks": "美股看盘",
  "/us/options": "期权链",
  "/us/flow": "期权异动",
  "/us/lab": "沙盘",
  "/us/review": "美股复盘",
  "/admin/data": "行情同步",
};

export function needsAttention(x: Check) {
  return x.state === "unknown" || x.state === "error" || x.state === "attention";
}

export function visible(checks: Check[], scope: Scope, cases: Case[]) {
  if (scope === "tracked")
    return checks.filter((c) => cases.some((r) => r.check_key === c.key && r.state === "open"));
  if (scope === "issues") return checks.filter(needsAttention);
  return checks.filter((c) => scope === "all" || (c.market ?? "CN_A") === scope);
}

export function sampleHref(c: Check, symbol?: string | null) {
  if (!symbol) return;
  if (c.market === "US")
    return "/us/" + (c.key === "us_quotes" ? "stocks" : "options") + "?symbol=" + encodeURIComponent(symbol);
  return "/?symbol=" + encodeURIComponent(symbol);
}

export function measured(c: Check) {
  if (!c.total || c.total <= 0 || c.matched == null || c.matched < 0 || c.matched > c.total) return "";
  return c.matched.toLocaleString("zh-CN") + " / " + c.total.toLocaleString("zh-CN");
}

export function when(value: string) {
  const time = new Date(value);
  if (!Number.isFinite(time.getTime())) return "时间待核";
  return time.toLocaleString("zh-CN", {
    timeZone: "Asia/Shanghai",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
  });
}
