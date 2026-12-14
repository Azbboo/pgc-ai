import { safeNum } from "@/lib/formatters";

export function fmtSafeInt(val: unknown, fallback = "0"): string {
  const n = safeNum(val, NaN);
  if (!Number.isFinite(n)) return fallback;
  return Math.round(n).toLocaleString("zh-CN");
}

export function fmtSafeFloat(val: unknown, digits = 1, fallback = "--"): string {
  const n = safeNum(val, NaN);
  if (!Number.isFinite(n)) return fallback;
  return n.toFixed(digits);
}

export function fmtSafeRate(numerator: unknown, denominator: unknown, digits = 1): string {
  const num = safeNum(numerator, 0);
  const den = safeNum(denominator, 0);
  if (den <= 0 || !Number.isFinite(num) || !Number.isFinite(den)) return "0.0%";
  const pct = (num / den) * 100;
  return Number.isFinite(pct) ? `${pct.toFixed(digits)}%` : "0.0%";
}

export function fmtLatencyMs(val: unknown): string {
  const n = safeNum(val, NaN);
  if (!Number.isFinite(n) || n < 0) return "--";
  return `${Math.round(n)} ms`;
}

export function fmtDateTime(val: string | null | undefined, compact = false): string {
  if (!val || typeof val !== "string") return "--";
  const clean = val.trim();
  if (!clean) return "--";
  const normalized = clean.replace("T", " ").replace(/Z$/, "");
  if (compact) return normalized.slice(5, 16);
  return normalized.slice(0, 19);
}

export const PLAN_LABELS: Record<string, string> = {
  free: "免费版",
  pro: "专业版",
  vip: "旗舰版",
};

export const ROLE_LABELS: Record<string, string> = {
  trader: "交易员",
  admin: "管理员",
};

export const USER_STATUS_LABELS: Record<string, string> = {
  active: "正常",
  disabled: "已禁用",
};

export const CATEGORY_LABELS: Record<string, string> = {
  auth: "认证安全",
  user_action: "用户操作",
  admin_action: "管理审计",
};

export const OUTCOME_LABELS: Record<string, string> = {
  SUCCESS: "成功",
  FAILED: "失败",
  DENIED: "已拒绝",
  RATE_LIMITED: "触发限流",
};

export const CODE_TYPE_LABELS: Record<string, string> = {
  INVITE: "注册邀请码",
  MEMBERSHIP: "会员激活码",
};

export const CODE_STATUS_LABELS: Record<string, string> = {
  ACTIVE: "可用",
  USED: "已核销",
  EXPIRED: "已过期",
  VOID: "已作废",
};

export const ANNOUNCEMENT_KIND_LABELS: Record<string, string> = {
  BANNER: "顶栏横幅",
  INBOX: "站内信",
};

export const ANNOUNCEMENT_SEVERITY_LABELS: Record<string, string> = {
  INFO: "常规通知",
  WARN: "维护提醒",
  IMPORTANT: "重要公告",
};

export const ANNOUNCEMENT_STATUS_LABELS: Record<string, string> = {
  DRAFT: "草稿",
  PUBLISHED: "已发布",
  ARCHIVED: "已下线",
};

export const REGISTRATION_MODE_LABELS: Record<string, string> = {
  open: "开放注册",
  invite_only: "仅限邀请码",
  closed: "关闭公开注册",
};

export const QUOTA_KEY_LABELS: Record<string, string> = {
  ai_calls_per_hour: "AI 每小时额度",
  ai_calls_per_day: "AI 每日额度",
  max_monitor_rules: "盯盘规则上限",
  max_watchlist: "自选股上限",
  research_pool_monthly: "研选池月额度",
  clips_monthly: "剪报月额度",
};

export const FEATURE_KEY_LABELS: Record<string, string> = {
  ashare_basic: "A股基础看盘",
  public_review: "公开复盘",
  advanced_screener: "高阶选股",
  us_options_basic: "美股期权基础",
  us_options_full: "美股全功能",
  priority_compute: "优先算力",
};

export function labelOf(map: Record<string, string>, key: string | null | undefined, fb = "--"): string {
  if (!key) return fb;
  return map[key] ?? map[key.toLowerCase()] ?? map[key.toUpperCase()] ?? key;
}

export interface DiffEntry {
  key: string;
  beforeText: string;
  afterText: string;
  changed: boolean;
}

function tryParseObject(raw: string | null | undefined): Record<string, unknown> | null {
  if (!raw || typeof raw !== "string") return null;
  const trimmed = raw.trim();
  if (!trimmed) return null;
  try {
    const parsed: unknown = JSON.parse(trimmed);
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
      return parsed as Record<string, unknown>;
    }
  } catch {
    return null;
  }
  return null;
}

function formatDiffVal(val: unknown): string {
  if (val === undefined) return "—";
  if (val === null) return "空";
  if (typeof val === "string") return val;
  if (typeof val === "number" || typeof val === "boolean") return String(val);
  try {
    return JSON.stringify(val) ?? String(val);
  } catch {
    return String(val);
  }
}

export function buildAuditDiff(
  beforeRaw: string | null | undefined,
  afterRaw: string | null | undefined
): {
  entries: DiffEntry[];
  rawBefore: string;
  rawAfter: string;
  structured: boolean;
} {
  const beforeObj = tryParseObject(beforeRaw);
  const afterObj = tryParseObject(afterRaw);
  if (!beforeObj && !afterObj) {
    return {
      entries: [],
      rawBefore: beforeRaw?.trim() || "无",
      rawAfter: afterRaw?.trim() || "无",
      structured: false,
    };
  }
  const keys = Array.from(new Set([...Object.keys(beforeObj ?? {}), ...Object.keys(afterObj ?? {})]));
  const entries: DiffEntry[] = keys.map((key) => {
    const bHas = beforeObj !== null && Object.hasOwn(beforeObj, key);
    const aHas = afterObj !== null && Object.hasOwn(afterObj, key);
    const bVal = bHas ? beforeObj[key] : undefined;
    const aVal = aHas ? afterObj[key] : undefined;
    const beforeText = formatDiffVal(bVal);
    const afterText = formatDiffVal(aVal);
    return {
      key,
      beforeText,
      afterText,
      changed: beforeText !== afterText,
    };
  });
  return {
    entries,
    rawBefore: beforeRaw?.trim() || "无",
    rawAfter: afterRaw?.trim() || "无",
    structured: true,
  };
}

export function triggerBlobDownload(blob: Blob, filename: string): void {
  if (typeof document === "undefined" || typeof URL === "undefined") return;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.style.display = "none";
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function escapeCsvCell(raw: unknown): string {
  let text = raw === null || raw === undefined ? "" : String(raw);
  if (/^[=+\-@\t\r]/.test(text)) {
    text = `'${text}`;
  }
  return `"${text.replace(/"/g, '""')}"`;
}

export function buildPlaintextCodesCsv(batchNo: string, codes: string[]): string {
  const header = "\ufeffbatch_no,code";
  const escapedBatch = escapeCsvCell(batchNo);
  const rows = codes.map((c) => `${escapedBatch},${escapeCsvCell(c)}`);
  return [header, ...rows].join("\n");
}

export const NUMERIC_QUOTA_KEYS = new Set<string>(Object.keys(QUOTA_KEY_LABELS));
export const BOOLEAN_FEATURE_KEYS = new Set<string>(Object.keys(FEATURE_KEY_LABELS));

export function parseNonNegativeInt(raw: string): number | null {
  const trimmed = raw.trim();
  if (!trimmed || !/^\d+$/.test(trimmed)) return null;
  const num = Number(trimmed);
  if (!Number.isSafeInteger(num) || num < 0) return null;
  return num;
}

export function parseQuotaOverrideValue(quotaKey: string, raw: string): number | boolean | null {
  const trimmed = raw.trim();
  if (!trimmed) return null;
  if (BOOLEAN_FEATURE_KEYS.has(quotaKey)) {
    if (trimmed === "true") return true;
    if (trimmed === "false") return false;
    return null;
  }
  if (NUMERIC_QUOTA_KEYS.has(quotaKey)) {
    return parseNonNegativeInt(trimmed);
  }
  if (trimmed === "true") return true;
  if (trimmed === "false") return false;
  return parseNonNegativeInt(trimmed);
}

export function isoToLocalDateTimeInput(iso: string | null | undefined): string {
  if (!iso || typeof iso !== "string") return "";
  const trimmed = iso.trim();
  if (!trimmed) return "";
  const normalized = trimmed.includes(" ") && !trimmed.includes("T") ? trimmed.replace(" ", "T") : trimmed;
  const hasTz = /(?:Z|[+-]\d{2}:?\d{2})$/i.test(normalized);
  const hasTime = /T\d{2}:\d{2}/.test(normalized);
  const candidate = hasTime && !hasTz ? `${normalized}Z` : normalized;
  const d = new Date(candidate);
  if (Number.isNaN(d.getTime())) return "";
  const pad = (n: number) => String(n).padStart(2, "0");
  return (
    `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}` +
    `T${pad(d.getHours())}:${pad(d.getMinutes())}`
  );
}

export function localDateTimeInputToIso(val: string | null | undefined): string | null {
  if (!val || typeof val !== "string") return null;
  const trimmed = val.trim();
  if (!trimmed) return null;
  const localMatch = /^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})(?::(\d{2}))?$/.exec(trimmed);
  if (localMatch) {
    const year = Number(localMatch[1]);
    const month = Number(localMatch[2]);
    const day = Number(localMatch[3]);
    const hour = Number(localMatch[4]);
    const minute = Number(localMatch[5]);
    const second = localMatch[6] ? Number(localMatch[6]) : 0;
    const d = new Date(year, month - 1, day, hour, minute, second, 0);
    if (
      Number.isNaN(d.getTime()) ||
      d.getFullYear() !== year ||
      d.getMonth() !== month - 1 ||
      d.getDate() !== day ||
      d.getHours() !== hour ||
      d.getMinutes() !== minute ||
      d.getSeconds() !== second
    ) {
      return null;
    }
    return d.toISOString();
  }
  const d = new Date(trimmed);
  return Number.isNaN(d.getTime()) ? null : d.toISOString();
}

export function syncSource(value?: string | null) {
  switch (value?.toLowerCase()) {
    case "meoz_live":
      return "市场行情";
    case "seed":
    case "demo":
    case "demo_seed":
      return "样例";
    case "offline":
    case "cached":
      return "本地记录";
    default:
      return "待核对";
  }
}
export function syncStatus(value?: string | null) {
  switch (value?.toLowerCase()) {
    case "success":
      return "成功";
    case "failed":
      return "失败";
    case "running":
      return "进行中";
    case "partial":
      return "部分完成";
    default:
      return "待核对";
  }
}
