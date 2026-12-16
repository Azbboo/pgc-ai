"use client";

import { memo, useState } from "react";
import type { ApiBarrageMessageItem, ApiBarrageMuteRequest } from "@pgc-ai/api-contract";
import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { barrageApi } from "@/lib/barrageApi";
import { useBarrageStore } from "@/stores/useBarrageStore";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { localTime, mentionList, ReactButton, stances, StockChip } from "./BarrageParts";

type Duration = NonNullable<ApiBarrageMuteRequest["duration"]>;

export function Moderation({ id }: { id: string }) {
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [duration, setDuration] = useState<Duration>("24h");
  const [reason, setReason] = useState("");
  const toast = useTerminalStore((s) => s.pushToast);

  async function moderate(remove: boolean) {
    if (busy || useAuthStore.getState().authUser?.role !== "admin") return;
    setBusy(true);
    try {
      if (remove) {
        await barrageApi.deleteMessage(id);
        useBarrageStore.getState().removeMessage(id);
        toast({ title: "弹幕已撤回", tone: "success" });
      } else {
        await barrageApi.mute({ message_id: id, duration, reason: reason.trim() });
        setOpen(false);
        toast({ title: "已禁言该发言者", tone: "success" });
      }
    } catch {
      toast({ title: remove ? "撤回失败，请稍后再试" : "禁言失败，请核对发言者", tone: "warn" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <button type="button" disabled={busy} onClick={() => moderate(true)}
        className="py-1 text-ink2 hover:text-statusDanger">撤回</button>
      <button type="button" disabled={busy} aria-expanded={open} onClick={() => setOpen(!open)}
        className="py-1 text-ink2 hover:text-statusDanger">禁言</button>
      {open && (
        <div className="flex w-full flex-wrap items-center gap-2 rounded-lg border border-hairline bg-rail p-2">
          <PrecisionSelect<Duration> aria-label="禁言时长" variant="compact" value={duration} onChange={setDuration}
            options={[["10m", "10 分钟"], ["24h", "24 小时"], ["permanent", "永久"]]} />
          <input aria-label="禁言原因" className="h-7 min-w-20 flex-1 rounded border border-hairline bg-panel px-2"
            placeholder="原因（选填）" maxLength={160} value={reason} onChange={(e) => setReason(e.target.value)} />
          <button type="button" disabled={busy} onClick={() => moderate(false)}
            className="rounded-md bg-statusDanger/10 px-2 py-1.5 font-medium text-statusDanger">确认禁言</button>
        </div>
      )}
    </>
  );
}

export const BarrageMessage = memo(function BarrageMessage({ item }: { item: ApiBarrageMessageItem }) {
  const admin = useAuthStore((s) => s.authUser?.role === "admin");
  const stance = stances[item.stance];
  return (
    <article className="border-b border-hairline px-4 py-3 last:border-0 hover:bg-subtle/30">
      <div className="flex items-center gap-1.5 text-[11px] text-ink2">
        <span className={"h-1.5 w-1.5 shrink-0 rounded-full " + stance.dot} />
        <span className="shrink-0">{stance.label}</span>
        <span className="mx-0.5 h-2.5 border-l border-line-strong" />
        <span className="truncate font-semibold text-ink1">{item.author_label}</span>
        {item.is_self && <span className="shrink-0 rounded bg-optic/10 px-1 text-optic">我</span>}
        {item.is_anonymous && <span className="shrink-0 rounded bg-subtle px-1">匿名</span>}
        <time className="font-mono-num ml-auto tabular-nums" dateTime={item.created_at}>{localTime(item.created_at)}</time>
      </div>
      <p data-barrage-text="" className="mb-2 mt-1.5 whitespace-pre-wrap break-words text-[13px] leading-5 text-ink1">
        {item.content}
      </p>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1.5 text-[11px]">
        {mentionList(item).map((stock) => <StockChip key={stock.symbol} stock={stock} />)}
        <span className="ml-auto" />
        <ReactButton item={item} />
        {admin && <Moderation id={item.message_id} />}
      </div>
    </article>
  );
});
