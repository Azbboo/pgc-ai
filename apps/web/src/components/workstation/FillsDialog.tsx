import Link from "next/link";
import * as Dialog from "@/components/shared/ControlledDialog";
import type { Fill } from "@/components/trade/journal";
import { fmtPrice } from "@/lib/formatters";

export function FillsDialog({
  open = true,
  day,
  fills,
  close,
}: {
  open?: boolean;
  day: string;
  fills: Fill[];
  close: () => void;
}) {
  const first = fills[0];
  const valid = open && Boolean(day) && fills.length > 0 && first?.seq != null;
  return (
    <Dialog.Root
      open={valid}
      onOpenChange={(o) => {
        if (!o) close();
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-[120] bg-black/40" />
        <Dialog.Content className="fixed left-1/2 top-1/2 z-[121] max-h-[85dvh] w-[min(390px,95vw)] -translate-x-1/2 -translate-y-1/2 overflow-auto rounded-card bg-panel p-4 text-xs text-ink1 shadow-2xl">
          <Dialog.Title className="text-sm font-semibold">
            {valid ? `${first.name} · ${day}` : "成交记录"}
          </Dialog.Title>
          <Dialog.Description className="my-2 text-ink2">
            {valid ? `真实记录 · 北京时间 · 共 ${fills.length} 笔` : "正在返回图表…"}
          </Dialog.Description>
          {valid &&
            fills.map((f) => (
              <article key={f.seq} className="my-2 space-y-2 rounded-xl bg-subtle p-3">
                <p className="font-mono-num">
                  {f.at.slice(11, 19)}　{f.side === "buy" ? "买入" : "卖出"}　{f.quantity} 股 ×{" "}
                  {fmtPrice(f.price, 4)} 元
                </p>
                <p>费用　{f.fee == null ? "未记录" : fmtPrice(f.fee) + " 元"}</p>
                <p className="break-words">{f.reason || "未填写理由"}</p>
                {f.plan_snapshot && <p className="break-words text-ink2">当时的计划　{f.plan_snapshot.goal}</p>}
              </article>
            ))}
          {valid && (
            <div className="flex justify-between">
              <Dialog.Close className="desk-button">回到图表</Dialog.Close>
              <Link
                className="desk-button !text-optic"
                href={
                  "/trade?tab=fills" +
                  (first.book_id && first.book_id !== "main" ? "&book=" + first.book_id : "") +
                  "#fill-" +
                  first.seq
                }
              >
                核对成交 →
              </Link>
            </div>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
