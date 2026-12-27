import { useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { Bell } from "lucide-react";
import { AuctionTailBadge } from "@/components/screener/AuctionTailBadge";
import { code, number, pct, seal, tone, type Item, type Save } from "./model";
import css from "./Plan.module.css";

export function TodayPlanRow({ row, selected, select, save, busy, lockRemove = false }: {
  row: Item; selected: boolean; select: (s: string) => void; save: Save; busy: boolean; lockRemove?: boolean;
}) {
  const { symbol, low, high, stop, tier } = row;
  const [confirmed, setConfirmed] = useState<NonNullable<Item["formal_revisions"]>>([]);
  const decision = (decision: "confirm" | "dismiss") => row.ai_pick_id && save({
    kind: "decision", symbol, body: { decision, pick_id: row.ai_pick_id },
  });
  return (
    <li className={css.row} data-selected={selected}>
      <button className={css.pick} aria-pressed={selected} data-plan-symbol={symbol}
        onClick={() => select(symbol)} title={row.sources.join(" · ")}>
        <span className={css.name}>
          <strong>{row.name}</strong><span className="font-mono-num">{code(symbol)}</span>
          <span className={css.source}>{row.origin_label}</span>
          {row.alerts_mounted && <Bell size={12} aria-label="已设提醒" />}
          {row.needs_rejoin && <b>待重加</b>}
          {tier !== "watch" && <b>{tier === "formal" ? "正式预案" : "AI 待核对"}</b>}
        </span>
        <span className={css.readings}>
          <span data-tone={tone(row.auc_pct_chg)}>竞 {pct(row.auc_pct_chg)}</span>
          <span>{seal(row)}</span>
          <AuctionTailBadge item={{ ...row, tail_pattern: row.tail_pattern ?? undefined, tail_summary: row.tail_summary ?? undefined }} />
          <b data-tone={tone(row.cur_pct_chg)}>{number(row.cur_price)}</b>
          <span data-tone={tone(row.after_auc_pct)}>竞后 {pct(row.after_auc_pct)}</span>
        </span>
        <span className={css.range} data-pending={tier === "ai_pending"}>
          <span className={css.trigger} data-trigger={row.trigger_position}>
            {row.trigger_label}{!!row.dist_to_trigger_pct && " " + pct(row.dist_to_trigger_pct)}
          </span>
          {(low || high) ? <span>观察 {number(low)}–{number(high)}</span> : null}
          {stop ? <span>损 {number(stop)}</span> : null}
        </span>
      </button>
      <div className={css.rowActions}>
        {tier === "ai_pending" ? <>
          <button disabled={busy || !row.ai_pick_id} onClick={() => decision("confirm")}>保留</button>
          <button disabled={busy || !row.ai_pick_id} onClick={() => decision("dismiss")}>忽略</button>
        </> : tier === "formal" ? (
          <Dialog.Root onOpenChange={(open) => { if (open && !lockRemove) setConfirmed(row.formal_revisions ?? []); }}>
            <Dialog.Trigger disabled={busy || lockRemove} aria-label={"移出" + row.name}>移出</Dialog.Trigger>
            <Dialog.Portal>
              <Dialog.Overlay className={css.scrim} />
              <Dialog.Content className={css.modal}>
                <Dialog.Title className="text-base font-semibold">移出{row.name}</Dialog.Title>
                <Dialog.Description>
                  仅移出观察会保留正式预案。选择一并归档，将归档该股 {confirmed.length} 份正式预案，版本记录可在历史档案查看。
                </Dialog.Description>
                <footer>
                  <Dialog.Close>取消</Dialog.Close>
                  <Dialog.Close disabled={busy || lockRemove} onClick={() => { if (!lockRemove) void save({ kind: "remove", symbol }); }}>仅移出观察</Dialog.Close>
                  <Dialog.Close className={css.primary} disabled={busy || lockRemove || !confirmed.length}
                    onClick={() => { if (!lockRemove) void save({ kind: "remove", symbol, archive: confirmed }); }}>
                    移出并归档
                  </Dialog.Close>
                </footer>
              </Dialog.Content>
            </Dialog.Portal>
          </Dialog.Root>
        ) : <button disabled={busy || lockRemove} aria-label={"移出" + row.name}
          onClick={() => { if (!lockRemove) void save({ kind: "remove", symbol }); }}>移出</button>}
      </div>
    </li>
  );
}
