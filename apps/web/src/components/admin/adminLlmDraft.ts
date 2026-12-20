import type { ApiAdminLlmHubResponse, ApiProfileOutput } from "@pgc-ai/api-contract";
import { testLlmConnection, type VersionedHubUpdate } from "@/lib/adminLlmApi";
import { ApiError } from "@/lib/httpClient";
import { readable } from "@/components/advisor/advisorTypes";

export type Profile = ApiProfileOutput & { api_key?: string };
export type Draft = Omit<ApiAdminLlmHubResponse, "profiles"> & { profiles: Profile[] };
export type TestResult = { ok: boolean; text: string; fingerprint: string; conflict?: boolean };

export function hasConflict(draft: Draft | undefined, latest: Draft | undefined) {
  return !!draft && !!latest && (draft.version ?? 0) !== (latest.version ?? 0);
}

// Local component state only. Never send, persist or render this identity.
function fingerprint(row: Profile, version: number) {
  return [row.protocol, row.base_url, row.model, hasKey(row), row.api_key ?? "", version].join("|");
}

export function currentResult(row: Profile, version = 0, result?: TestResult) {
  return hasKey(row) && result?.fingerprint === fingerprint(row, version) ? result : undefined;
}

export function newProfile(): Profile {
  const bytes = crypto.getRandomValues(new Uint8Array(4));
  const id = "prof_" + Array.from(bytes, (v) => v.toString(16).padStart(2, "0")).join("");
  return { id, display_name: "", protocol: "openai", base_url: "", model: "", enabled: true, has_api_key: false };
}

export function hasKey(row: Profile) {
  return row.api_key === undefined ? row.has_api_key : !!row.api_key;
}

export function move<T>(rows: T[], index: number, offset: number) {
  const result = rows.slice();
  if (index >= 0 && index < rows.length && index + offset >= 0 && index + offset < rows.length) {
    result.splice(index + offset, 0, ...result.splice(index, 1));
  }
  return result;
}

export function upsertProfile(draft: Draft, row: Profile): Draft {
  const profiles = draft.profiles.slice();
  const index = profiles.findIndex((p) => p.id === row.id);
  profiles[index < 0 ? profiles.length : index] = row;
  return { ...draft, profiles };
}

export function removeProfile(draft: Draft, id: string): Draft {
  return {
    ...draft,
    profiles: draft.profiles.filter((row) => row.id !== id),
    scene_bindings: Object.fromEntries(Object.entries(draft.scene_bindings).map(([k, v]) => [k, v === id ? "" : v])),
    fallback_order: draft.fallback_order.filter((v) => v !== id),
  };
}

export function savePayload({ profiles, scene_bindings, fallback_order, version = 0 }: Draft): VersionedHubUpdate {
  return {
    expected_version: version,
    profiles: profiles.map(({ id, display_name, base_url, model, protocol, note, enabled, api_key }, sort_order) =>
      ({ id, display_name, base_url, model, protocol, note, enabled, sort_order, ...(api_key !== undefined && { api_key }) })
    ),
    scene_bindings,
    fallback_order,
  };
}

export async function checkConnection(row: Profile, version = 0): Promise<TestResult> {
  const identity = fingerprint(row, version);
  if (!hasKey(row)) return { fingerprint: identity, ok: false, text: "请先填写访问密钥" };
  const { protocol, base_url, model, api_key } = row;
  const stale = {
    fingerprint: identity, ok: false, conflict: true, text: "配置版本已更新，请先加载最新配置后再测通",
  };
  try {
    const result = await testLlmConnection({
      protocol, base_url, model,
      ...(api_key === undefined ? { profile_id: row.id, expected_version: version } : { api_key }),
    });
    if (api_key === undefined && result.version !== version) return stale;
    return {
      fingerprint: identity, ok: result.ok,
      text: result.ok ? `连通正常 · ${result.latency_ms}ms` : readable(result.message_cn),
    };
  } catch (error) {
    if (error instanceof ApiError && error.status === 409) return stale;
    return { fingerprint: identity, ok: false, text: "未能连通，请核对配置后重试" };
  }
}
