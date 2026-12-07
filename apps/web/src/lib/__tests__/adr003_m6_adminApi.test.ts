import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  buildAuditDiff,
  buildPlaintextCodesCsv,
  escapeCsvCell,
  fmtDateTime,
  fmtLatencyMs,
  fmtSafeFloat,
  fmtSafeInt,
  fmtSafeRate,
  isoToLocalDateTimeInput,
  localDateTimeInputToIso,
  parseNonNegativeInt,
  parseQuotaOverrideValue,
} from "@/components/admin/adminHelpers";
import { adminApi, adminRequest, exportLogsCsv, extractCsvFilename } from "@/lib/adminApi";
import { ApiError } from "@/lib/httpClient";
import { useAuthStore } from "@/stores/useAuthStore";

const ADMIN_USER = {
  user_id: "u-admin-1",
  username: "admin_root",
  display_name: "系统管理员",
  role: "admin",
};

describe("adminApi single-flight 401 refresh, 403 guard & CSV export", () => {
  const originalFetch = globalThis.fetch;

  beforeEach(() => {
    useAuthStore.getState().setAuth(ADMIN_USER, "expired-token");
  });

  afterEach(() => {
    globalThis.fetch = originalFetch;
    useAuthStore.getState().clearAuth();
    vi.restoreAllMocks();
  });

  it("deduplicates concurrent 401 refreshes into a single /auth/refresh call and retries", async () => {
    let refreshCount = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/auth/refresh")) {
        refreshCount += 1;
        return new Response(
          JSON.stringify({ access_token: "fresh-token", user: ADMIN_USER }),
          { status: 200, headers: { "Content-Type": "application/json" } }
        );
      }
      const authHeader = (init?.headers as Record<string, string> | undefined)?.Authorization;
      if (authHeader === "Bearer fresh-token") {
        return new Response(JSON.stringify({ ok: true, path: url }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response(JSON.stringify({ detail: "expired" }), { status: 401 });
    });
    globalThis.fetch = fetchMock as typeof fetch;

    const [r1, r2] = await Promise.all([
      adminRequest<{ ok: boolean }>("/admin/overview"),
      adminRequest<{ ok: boolean }>("/admin/plans"),
    ]);

    expect(r1.ok).toBe(true);
    expect(r2.ok).toBe(true);
    expect(refreshCount).toBe(1);
    expect(useAuthStore.getState().accessToken).toBe("fresh-token");
  });

  it("logs out locally and throws ApiError(401) when refresh fails", async () => {
    globalThis.fetch = vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input);
      if (url.endsWith("/auth/refresh")) {
        return new Response(JSON.stringify({ detail: "revoked" }), { status: 401 });
      }
      return new Response(JSON.stringify({ detail: "unauthorized" }), { status: 401 });
    }) as typeof fetch;

    await expect(adminRequest("/admin/overview")).rejects.toMatchObject({
      status: 401,
      message: "登录状态已失效，请重新登录",
    });
    expect(useAuthStore.getState().accessToken).toBeNull();
    expect(useAuthStore.getState().authUser).toBeNull();
  });

  it("throws ApiError(403) without clearing auth session", async () => {
    globalThis.fetch = vi.fn(async () => {
      return new Response(JSON.stringify({ detail: "forbidden" }), { status: 403 });
    }) as typeof fetch;

    try {
      await adminRequest("/admin/overview");
      expect.unreachable("Expected 403 error");
    } catch (err) {
      expect(err).toBeInstanceOf(ApiError);
      expect((err as ApiError).status).toBe(403);
      expect((err as ApiError).message).toContain("权限不足");
    }
    expect(useAuthStore.getState().accessToken).toBe("expired-token");
    expect(useAuthStore.getState().authUser?.user_id).toBe("u-admin-1");
  });

  it("exports CSV blob without parsing JSON and extracts Content-Disposition filename", async () => {
    const csvText = "\ufefflog_id,action\n1,plan_update\n";
    globalThis.fetch = vi.fn(async () => {
      return new Response(csvText, {
        status: 200,
        headers: {
          "Content-Type": "text/csv; charset=utf-8",
          "Content-Disposition": 'attachment; filename="audit_logs_20261202_080000.csv"',
        },
      });
    }) as typeof fetch;

    const { blob, filename } = await exportLogsCsv({ category: "admin_action" });
    expect(filename).toBe("audit_logs_20261202_080000.csv");
    const bytes = new Uint8Array(await blob.arrayBuffer());
    expect(Array.from(bytes.slice(0, 3))).toEqual([0xef, 0xbb, 0xbf]);
    expect(await blob.text()).toBe("log_id,action\n1,plan_update\n");
    expect(extractCsvFilename("attachment; filename*=UTF-8''audit%20logs.csv")).toBe("audit logs.csv");
  });

  it("sends PUT /admin/settings without api_key when omitted", async () => {
    let capturedBody = "";
    globalThis.fetch = vi.fn(async (_input: RequestInfo | URL, init?: RequestInit) => {
      capturedBody = String(init?.body ?? "");
      return new Response(
        JSON.stringify({
          registration_mode: "invite_only",
          audit_retention_days: 180,
          llm_config: { llm_configured: true, base_url: "https://api.deepseek.com/v1", model: "deepseek-chat" },
        }),
        { status: 200, headers: { "Content-Type": "application/json" } }
      );
    }) as typeof fetch;

    await adminApi.updateSettings({
      registration_mode: "invite_only",
      audit_retention_days: 180,
      llm_config: { base_url: "https://api.deepseek.com/v1", model: "deepseek-chat" },
    });
    const parsed = JSON.parse(capturedBody) as { llm_config?: Record<string, unknown> };
    expect("api_key" in (parsed.llm_config ?? {})).toBe(false);
  });
});

describe("adminHelpers formatting and audit diff safety", () => {
  it("guards NaN, Infinity, null, undefined, and divide-by-zero cleanly", () => {
    expect(fmtSafeInt(NaN)).toBe("0");
    expect(fmtSafeInt(Infinity, "--")).toBe("--");
    expect(fmtSafeInt(1234)).toBe("1,234");
    expect(fmtSafeFloat(undefined, 1, "--")).toBe("--");
    expect(fmtSafeFloat(12.345, 2)).toBe("12.35");
    expect(fmtSafeRate(5, 0)).toBe("0.0%");
    expect(fmtSafeRate(NaN, 10)).toBe("0.0%");
    expect(fmtSafeRate(3, 12)).toBe("25.0%");
    expect(fmtLatencyMs(-1)).toBe("--");
    expect(fmtLatencyMs(42.6)).toBe("43 ms");
    expect(fmtDateTime(null)).toBe("--");
    expect(fmtDateTime("2026-12-02T08:15:30Z")).toBe("2026-12-02 08:15:30");
    expect(fmtDateTime("2026-12-02T08:15:30Z", true)).toBe("12-02 08:15");
  });

  it("parses structured before/after diffs and survives malformed inputs", () => {
    const diff = buildAuditDiff(
      JSON.stringify({ status: "active", role: "trader" }),
      JSON.stringify({ status: "disabled", role: "trader", reason: "abuse" })
    );
    expect(diff.structured).toBe(true);
    expect(diff.entries.find((e) => e.key === "status")?.changed).toBe(true);
    expect(diff.entries.find((e) => e.key === "role")?.changed).toBe(false);
    expect(diff.entries.find((e) => e.key === "reason")?.beforeText).toBe("—");

    const bad = buildAuditDiff("not-json{{{", null);
    expect(bad.structured).toBe(false);
    expect(bad.rawBefore).toBe("not-json{{{");
    expect(bad.rawAfter).toBe("无");
  });

  it("builds UTF-8 BOM CSV for plaintext codes with RFC 4180 quoting and formula escaping", () => {
    const csv = buildPlaintextCodesCsv("BATCH-1", ["CODE-A", "CODE-B"]);
    expect(csv.startsWith("\ufeffbatch_no,code")).toBe(true);
    expect(csv).toContain('"BATCH-1","CODE-A"');
    expect(csv).toContain('"BATCH-1","CODE-B"');

    const dangerous = buildPlaintextCodesCsv('=CMD(),A"B', [
      "CODE-1",
      "+SUM(1,2)",
      "-1+1",
      "@AUTO",
      "\tTAB",
      "\rCR",
    ]);
    const lines = dangerous.split("\n");
    expect(lines[1]).toBe('"\'=CMD(),A""B","CODE-1"');
    expect(lines[2]).toBe('"\'=CMD(),A""B","\'+SUM(1,2)"');
    expect(lines[3]).toBe('"\'=CMD(),A""B","\'-1+1"');
    expect(lines[4]).toBe('"\'=CMD(),A""B","\'@AUTO"');
    expect(lines[5]).toBe('"\'=CMD(),A""B","\'\tTAB"');
    expect(lines[6]).toBe('"\'=CMD(),A""B","\'\rCR"');
    expect(escapeCsvCell('a,"b"')).toBe('"a,""b"""');
  });

  it("ignores Object.prototype keys in buildAuditDiff so beforeText is never undefined", () => {
    const diff = buildAuditDiff(
      JSON.stringify({}),
      JSON.stringify({ constructor: "evil", toString: "safe" })
    );
    expect(diff.structured).toBe(true);
    const ctorEntry = diff.entries.find((e) => e.key === "constructor");
    expect(ctorEntry).toBeDefined();
    expect(typeof ctorEntry?.beforeText).toBe("string");
    expect(ctorEntry?.beforeText).toBe("—");
    expect(ctorEntry?.afterText).toBe("evil");
    expect(ctorEntry?.changed).toBe(true);

    const toStringEntry = diff.entries.find((e) => e.key === "toString");
    expect(toStringEntry?.beforeText).toBe("—");
    expect(toStringEntry?.afterText).toBe("safe");
    expect(toStringEntry?.changed).toBe(true);
  });

  it("round-trips UTC/naive ISO timestamps <-> datetime-local input without timezone drift", () => {
    const utcIso = "2026-12-20T12:00:00Z";
    const localInput = isoToLocalDateTimeInput(utcIso);
    const d = new Date(utcIso);
    const pad = (n: number) => String(n).padStart(2, "0");
    const expectedLocal = `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
    expect(localInput).toBe(expectedLocal);
    expect(localDateTimeInputToIso(localInput)).toBe("2026-12-20T12:00:00.000Z");

    // Naive UTC string from backend without trailing Z
    const naiveLocal = isoToLocalDateTimeInput("2026-12-20T12:00:00");
    expect(naiveLocal).toBe(expectedLocal);
    expect(localDateTimeInputToIso(naiveLocal)).toBe("2026-12-20T12:00:00.000Z");

    // Offset timestamp
    expect(localDateTimeInputToIso(isoToLocalDateTimeInput("2026-12-20T20:00:00+08:00"))).toBe(
      "2026-12-20T12:00:00.000Z"
    );

    // Invalid / empty dates never throw RangeError
    expect(isoToLocalDateTimeInput("")).toBe("");
    expect(isoToLocalDateTimeInput("not-a-date")).toBe("");
    expect(isoToLocalDateTimeInput(null)).toBe("");
    expect(localDateTimeInputToIso("")).toBeNull();
    expect(localDateTimeInputToIso("   ")).toBeNull();
    expect(localDateTimeInputToIso("not-a-date")).toBeNull();
    expect(localDateTimeInputToIso("2026-02-31T12:00")).toBeNull();
  });

  it("rejects empty/whitespace/invalid quota inputs instead of coercing to 0", () => {
    for (const invalid of ["", "   ", "-1", "1.5", "NaN", "Infinity", "true", "1e2"]) {
      expect(parseNonNegativeInt(invalid)).toBeNull();
      expect(parseQuotaOverrideValue("ai_calls_per_day", invalid)).toBeNull();
    }
    expect(parseNonNegativeInt("0")).toBe(0);
    expect(parseNonNegativeInt(" 42 ")).toBe(42);
    expect(parseQuotaOverrideValue("ai_calls_per_day", "0")).toBe(0);
    expect(parseQuotaOverrideValue("ai_calls_per_day", "500")).toBe(500);

    // Feature keys require boolean string
    for (const fk of [
      "ashare_basic",
      "public_review",
      "advanced_screener",
      "us_options_basic",
      "us_options_full",
      "priority_compute",
    ]) {
      expect(parseQuotaOverrideValue(fk, "true")).toBe(true);
      expect(parseQuotaOverrideValue(fk, "false")).toBe(false);
      expect(parseQuotaOverrideValue(fk, "")).toBeNull();
      expect(parseQuotaOverrideValue(fk, "500")).toBeNull();
    }
  });
});
