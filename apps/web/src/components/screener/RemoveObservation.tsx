"use client";

import * as Dialog from "@radix-ui/react-dialog";
import { Trash2 } from "lucide-react";
import { useState } from "react";
import type { ResearchPoolItem } from "@/types/terminal";

export function RemoveObservation({
  item,
  remove,
}: {
  item: ResearchPoolItem;
  remove: (row: ResearchPoolItem) => Promise<boolean>;
}) {
  const [record, setRecord] = useState<ResearchPoolItem>();
  const [busy, setBusy] = useState(false);
  const stale = record && (record.pool_id !== item.pool_id || record.version !== item.version);
  const closed = ["EXITED", "ELIMINATED"].includes(item.lifecycle_stage || "");
  return (
    <Dialog.Root
      open={!!record}
      onOpenChange={(open) => {
        if (!busy) setRecord(open ? item : undefined);
      }}
    >
      <Dialog.Trigger
        type="button"
        title="移出作战池"
        aria-label={"移出作战池 · " + item.name}
        className="grid size-8 shrink-0 place-content-center rounded-lg text-ink2 hover:bg-subtle hover:text-up max-sm:size-11"
      >
        <Trash2 size={15} />
      </Dialog.Trigger>
      {record && (
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-[132] bg-black/60 backdrop-blur-sm" />
          <Dialog.Content className="pgc-pop-in fixed left-1/2 top-1/2 z-[133] grid max-h-[92dvh] w-[min(412px,94vw)] -translate-x-1/2 -translate-y-1/2 gap-4 overflow-y-auto rounded-3xl bg-panel p-5 text-xs leading-6 text-ink1 shadow-2xl">
            <Dialog.Title className="text-base font-semibold">从作战池移出 {record.name}？</Dialog.Title>
            <Dialog.Description className="text-ink2">
              这条观察的仓位设置、跟踪结果和防守记录会一并删除，无法恢复。已记成交、单独保存的预案、自选和盯盘提醒都会保留。
            </Dialog.Description>
            {stale ? (
              <p role="alert" className="text-gold">
                这条记录已更新，请返回核对最新内容。
              </p>
            ) : (
              !closed && (
                <p className="rounded-[var(--desk-round)] bg-subtle px-4 py-3">
                  {record.lifecycle_stage === "HOLDING"
                    ? "已结束跟踪时，可用「标记了结」保留记录。"
                    : "暂时不想看时，可用「观察淘汰」收起，以后还能恢复。"}
                </p>
              )
            )}
            <div className="flex flex-wrap justify-end gap-2">
              <Dialog.Close className="desk-button max-sm:!h-11" disabled={busy}>
                返回
              </Dialog.Close>
              <button
                type="button"
                className="desk-button !bg-up/10 !text-up max-sm:!h-11"
                disabled={busy || stale}
                onClick={async () => {
                  if (stale || busy) return;
                  setBusy(true);
                  try {
                    if (await remove(record)) setRecord(undefined);
                  } finally {
                    setBusy(false);
                  }
                }}
              >
                {busy ? "正在移出…" : "确认移出"}
              </button>
            </div>
          </Dialog.Content>
        </Dialog.Portal>
      )}
    </Dialog.Root>
  );
}
