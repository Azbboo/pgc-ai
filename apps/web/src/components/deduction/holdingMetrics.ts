import type { HoldingConfidenceStatus } from "@/types/terminal";

export function fmtYiWan(yi: number): string {
  const abs = Math.abs(yi);
  const sign = yi < 0 ? "-" : "";
  if (abs >= 1) return `${sign}${abs.toFixed(2)}亿`;
  return `${sign}${Math.round(abs * 10000)}万`;
}

export function statusMeta(status: HoldingConfidenceStatus) {
  if (status === "ACTIVE") {
    return { label: "高置信在场", cls: "border-up/50 bg-up/15 text-up" };
  }
  if (status === "WATCH") {
    return { label: "持仓观察", cls: "border-gold/50 bg-gold/15 text-gold" };
  }
  return { label: "疑似已离场", cls: "border-hairline bg-subtle text-ink2" };
}
