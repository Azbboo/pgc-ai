"use client";

import { useRef, useState, type FormEvent } from "react";
import * as Dialog from "@/components/shared/ControlledDialog";
import { X } from "lucide-react";
import { useQueryClient } from "@tanstack/react-query";
import { ApiError, request } from "@/lib/httpClient";
import { publishMemberChange } from "@/hooks/useMemberChanges";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { BookCaption } from "@/components/trade/BookControl";
import { amount } from "@/components/trade/journal";
import {
  bookResult,
  rowsFromForm,
  outcomes,
  resultLabels,
  type Draft,
  type Journal,
  type Line,
  type Preview,
} from "./personalExecution";
import { ExecutionFields } from "./ExecutionFields";
import css from "@/components/trade/TradeDesk.module.css";

const verbs = { open: "记录开仓", close: "平仓与结算", review: "写复盘", void: "撤销记录" };
function Check({ before, next }: { before: Journal; next: Preview }) {
  const change = next.change;
  const group = before.groups.find((g) => "group" in change && change.group === g.group);
  return (
    <section className="space-y-2" aria-label="核对记录">
      <dl className="flex flex-wrap gap-x-4 gap-y-2 rounded-subtle bg-optic/10 p-3 sm:gap-x-8">
        <div>
          <dt className="text-ink2">未结仓位</dt>
          <dd className="font-mono-num mt-1 text-sm">
            {before.open_count} → {next.open_count}
          </dd>
        </div>
        <div className="min-w-0">
          <dt className="text-ink2">已实现盈亏 · 美元</dt>
          <dd className="font-mono-num mt-1 flex flex-wrap gap-x-2 text-sm [overflow-wrap:anywhere]">
            <span>{amount(bookResult(before))}</span>
            <span>→ {amount(bookResult(next))}</span>
          </dd>
        </div>
      </dl>
      {change.kind === "review" && (
        <p className="whitespace-pre-wrap break-words">
          {resultLabels[change.result]} · {change.event_impact || "未记录事件影响"}
          <br />
          {change.note}
        </p>
      )}
      {(change.kind === "open" || change.kind === "close") && (
        <>
          <p className="break-words">
            {change.kind === "open" ? change.symbol + " · " + change.strategy : group?.symbol} · 美东{" "}
            <span className="font-mono-num">{change.at.replace("T", " ")}</span>
            {change.spot && " · 正股价 " + change.spot}
          </p>
          {change.kind === "open" && change.event && <p className="break-words">{change.event}</p>}
          {change.legs.map((item, i) => {
            const leg = "leg" in item ? group?.legs.find((l) => l.leg === item.leg) : item;
            return (
              <div className="rounded-subtle bg-subtle p-3" key={i}>
                <span className="font-mono-num break-all">{leg?.occ || "正股"}</span> ·{" "}
                {leg?.side === "long" ? "多头" : "空头"}
                {"outcome" in item && " · " + outcomes[item.outcome]}
                <p className="font-mono-num">
                  {item.quantity}
                  {leg?.occ ? " 张 × " + leg.multiplier : " 股"} × {item.price} 美元 · 总费用 {item.fee}
                  {item.iv_pct && " · 隐含波动率 " + item.iv_pct + "%"}
                </p>
                {"leg" in item && (
                  <p className="font-mono-num text-ink2">
                    剩余 {leg && "remaining" in leg ? String(leg.remaining) : "—"} →{" "}
                    {next.groups.find((g) => g.group === group?.group)?.legs.find((l) => l.leg === item.leg)
                      ?.remaining ?? "—"}
                  </p>
                )}
              </div>
            );
          })}
          <p className="whitespace-pre-wrap break-words text-ink2">{change.note}</p>
        </>
      )}
      <p className="rounded-subtle bg-gold/10 p-3 text-gold">
        请核对实际发生的记录。确认只会更新个人美元账本，无下单或结算指令。
      </p>
    </section>
  );
}

type Props = {
  owner: string;
  token: string;
  current: Journal;
  draft: Draft;
  close: (focus?: number) => void;
};
export function ExecutionDialog({ owner, token, current, draft, close }: Props) {
  const [before] = useState(current);
  const stale = current.revision !== before.revision;
  const [lines, setLines] = useState<Line[]>([{ key: 0, option: false }]);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const toast = useTerminalStore((s) => s.pushToast);
  const client = useQueryClient();
  const scroll = useRef<HTMLDivElement>(null);
  const { book_id, revision } = before;
  const queryKey = ["us-trades", owner, book_id];
  async function send(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    if (stale || busy || owner !== useAuthStore.getState().authUser?.user_id) return;
    const form = new FormData(e.currentTarget);
    setError("");
    let event;
    try {
      event = preview?.change ?? rowsFromForm(draft, lines, form);
    } catch {
      setError("请勾选本次平仓或结算的持仓。");
      return;
    }
    setBusy(true);
    try {
      const body = preview
        ? { action: "commit", confirmed: true, receipt: preview.receipt }
        : { action: "preview" };
      const next = await request<Preview>("/user/us-trades", {
        method: "POST",
        token,
        body: JSON.stringify({ event, revision, book_id, ...body }),
      });
      if (owner !== useAuthStore.getState().authUser?.user_id) return;
      if (!preview) {
        setPreview(next);
        scroll.current?.scrollTo({ top: 0 });
        return;
      }
      await client.cancelQueries({ queryKey });
      if (owner !== useAuthStore.getState().authUser?.user_id) return;
      client.setQueryData<Journal>(queryKey, (old) => (old && old.revision > next.revision ? old : next));
      void client.invalidateQueries({ queryKey: ["capital-balance", owner] });
      publishMemberChange(owner, "journal");
      toast({
        title: draft.kind === "void" ? "已撤销，持仓已重算" : "已保存到个人美元账本",
        tone: "success",
      });
      close(draft.kind === "open" ? next.revision : "group" in draft ? draft.group.group : undefined);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) void client.invalidateQueries({ queryKey });
      const msg = err instanceof ApiError && [409, 422].includes(err.status) ? err.message : "";
      const safe = msg.match(/[\u4e00-\u9fff][\u4e00-\u9fff，、。]{5,}$/)?.[0];
      setError(
        safe || (!preview ? "请核对成交时间、合约代码、数量和金额。" : "保存结果待核，请关闭并刷新账本。")
      );
      if (preview) void client.invalidateQueries({ queryKey });
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog.Root
      open
      onOpenChange={(v) => {
        if (!v && !busy) close();
      }}
    >
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-[128] bg-black/50" />
        <Dialog.Content className="pgc-pop-in fixed left-1/2 top-1/2 z-[129] flex max-h-[94dvh] w-[min(720px,96vw)] -translate-x-1/2 -translate-y-1/2 flex-col gap-3 rounded-card bg-panel p-4 text-xs leading-5 text-ink1 shadow-2xl sm:p-5">
          <header className="flex shrink-0 items-center gap-2">
            <Dialog.Title className="shrink-0 text-[15px] font-semibold">
              {preview ? "确认" + verbs[draft.kind] : verbs[draft.kind]}
            </Dialog.Title>
            {"group" in draft && (
              <span className="truncate font-mono-num">
                {draft.group.symbol} · {draft.group.strategy}
              </span>
            )}
            <Dialog.Close className="desk-button ml-auto" disabled={busy} aria-label="关闭录入">
              <X size={15} />
            </Dialog.Close>
          </header>
          <Dialog.Description className="text-ink2">
            <BookCaption market="US" id={book_id} />
            个人实盘 · 美元 ·{" "}
            {draft.kind === "void"
              ? draft.label
              : draft.kind === "review"
                ? "新复盘会与历史记录一同保留"
                : "请按实际记录填写，费用为零也需填入。"}
          </Dialog.Description>
          <form onSubmit={send} className="flex min-h-0 flex-col gap-3">
            <div ref={scroll} className="min-h-0 overflow-y-auto overscroll-contain">
              <fieldset
                disabled={busy || !!preview || stale}
                className={preview ? "hidden" : "min-w-0 space-y-3"}
              >
                <ExecutionFields draft={draft} lines={lines} setLines={setLines} />
              </fieldset>
              {preview && <Check before={before} next={preview} />}
            </div>
            {(stale || error) && (
              <p role="alert" className="text-gold">
                {stale ? "账本已在其他窗口更新，请关闭并重新核对。" : error}
              </p>
            )}
            <div className="flex shrink-0 gap-2">
              <button
                type="button"
                disabled={busy}
                className={css.secondary}
                onClick={() => {
                  if (preview) {
                    setPreview(null);
                    setError("");
                  } else close();
                }}
              >
                {preview ? "返回修改" : "取消"}
              </button>
              <button type="submit" className={css.primary + " disabled:opacity-50"} disabled={busy || stale}>
                {busy ? "核对中…" : preview ? "确认" + verbs[draft.kind] : "预览变化"}
              </button>
            </div>
          </form>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
