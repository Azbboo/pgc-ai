import type { paths } from "@pgc-ai/api-contract";

type Performance = paths["/api/v1/strategy/performance"]["get"]["response"];

// Legacy clients narrow arbitrary response fields after indexing them.
export function readLeaderboard(response: Performance, field: string): unknown[] {
  const rows = response["leaderboard"];
  const fallback = response[field];
  return Array.isArray(rows) ? rows : Array.isArray(fallback) ? fallback : [];
}
