import type { AuctionMatrixPayload } from "@/types/callAuction";

const labels: Record<string, string> = {
  pending: "量化秒出 · AI 评分中",
  ready: "AI 双通道已就绪",
  degraded: "AI 通道受限 · 量化定格",
  quant_only: "量化规则定格",
  historical: "历史复核",
  recomputed: "实时量化复算 · 未定格",
};

export function AuctionAiBadge({ status, label, compact = false }: {
  status?: AuctionMatrixPayload["ai_status"];
  label?: string;
  compact?: boolean;
}) {
  if (!status || !Object.hasOwn(labels, status)) return null;
  const full = label === "量化秒出 · 等待定格" || label === "AI 单通道已就绪" ? label : labels[status];
  const text = compact && status === "ready" ? "AI 已就绪"
    : compact && status === "degraded" ? "AI 受限 · 量化定格" : full;
  const tone = status === "ready" ? "bg-optic/10 text-optic"
    : status === "pending" || status === "degraded" ? "bg-gold/10 text-gold" : "bg-subtle text-ink2";
  return (
    <span role="status" title={full}
      className={`inline-flex w-fit shrink-0 items-center gap-1 whitespace-nowrap rounded px-1.5 py-0.5 text-[10.5px] font-medium max-lg:order-3 ${tone}`}>
      {status === "pending" && <span aria-hidden className="h-1.5 w-1.5 rounded-full bg-gold motion-safe:animate-pulse" />}
      {text}
    </span>
  );
}
