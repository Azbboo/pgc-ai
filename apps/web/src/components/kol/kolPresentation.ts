import type { KolReviewStance } from "@/types/terminal";

export function stanceBadge(stance: KolReviewStance) {
  if (stance === "BULL") return { label: "看多", cls: "border-up/50 bg-up/15 text-up" };
  if (stance === "PULLBACK") return { label: "低吸", cls: "border-gold/50 bg-gold/15 text-gold" };
  if (stance === "BEAR") return { label: "避险", cls: "border-down/50 bg-down/15 text-down" };
  return { label: "分歧", cls: "border-hairline bg-subtle text-ink2" };
}

export function reliabilityStyle(tag: string) {
  if (tag === "反向明灯") return "border-purpleWarn/60 bg-purpleWarn/15 text-purpleWarn";
  if (tag === "实盘强手") return "border-up/45 bg-up/15 text-up";
  if (tag === "稳健观察") return "border-gold/45 bg-gold/15 text-gold";
  return "border-hairline bg-subtle text-ink2";
}

export function safeHttpUrl(url: string): string | null {
  const clean = String(url || "").trim();
  return clean.startsWith("https://") || clean.startsWith("http://") ? clean : null;
}
