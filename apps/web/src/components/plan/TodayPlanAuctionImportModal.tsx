import * as Dialog from "@radix-ui/react-dialog";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Download, X } from "lucide-react";
import { matrixQuery } from "@/lib/screenerQueries";
import { AuctionTailBadge } from "@/components/screener/AuctionTailBadge";
import { code, pct, tone, type Save } from "./model";
import css from "./Plan.module.css";

export function TodayPlanAuctionImportModal({ day, busy, save }: {
  day: string; busy: boolean; save: Save;
}) {
  const [open, setOpen] = useState(false);
  const [chosen, setChosen] = useState<string[]>([]);
  const matrix = useQuery({ ...matrixQuery(day, "all", null), enabled: open });
  const rows = (matrix.data?.candidates ?? []).filter((row) => Number.isFinite(row.hunter_score))
    .sort((a,b) => b.hunter_score - a.hunter_score).slice(0, 20);
  const symbols = chosen.filter((s) => rows.some((r) => r.symbol === s));
  return (
    <Dialog.Root open={open} onOpenChange={(value) => { setOpen(value); setChosen([]); }}>
      <Dialog.Trigger><Download size={14}/>从 09:25 竞价导入</Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className={css.scrim} />
        <Dialog.Content className={css.modal}>
          <div className={css.modalTitle}>
            <Dialog.Title>从 09:25 竞价导入</Dialog.Title>
            <Dialog.Close aria-label="关闭竞价导入"><X size={17}/></Dialog.Close>
          </div>
          <Dialog.Description>
            <time className="font-mono-num">{day}</time> · 按竞价评分从高到低，勾选后加入观察备选
          </Dialog.Description>
          <div className={css.candidates}>
            {matrix.isError ? <button onClick={() => matrix.refetch()}>读取失败，点击重试</button>
              : matrix.isLoading ? <p>正在读取竞价记录…</p> : !rows.length ? <p>该日暂无竞价候选</p>
              : rows.map((r) => <label key={r.symbol}>
                <input type="checkbox" disabled={busy} checked={symbols.includes(r.symbol)}
                  onChange={(e) => setChosen(e.target.checked
                    ? [...symbols, r.symbol] : symbols.filter((s) => s !== r.symbol))}/>
                <span><strong>{r.name}</strong> <small>{code(r.symbol)}</small></span>
                <AuctionTailBadge item={r}/>
                <span data-tone={tone(r.auc_pct_chg)}>{pct(r.auc_pct_chg)}</span>
                <b>{r.hunter_score.toFixed(1)} 分</b>
              </label>)}
          </div>
          <footer>
            <button disabled={!rows.length || busy} onClick={() => setChosen(
              symbols.length === rows.length ? [] : rows.map((r) => r.symbol))}>
              {symbols.length && symbols.length === rows.length ? "取消全选" : "全选"}
            </button>
            <button disabled={!symbols.length || busy || matrix.isFetching || matrix.isError} className={css.primary}
              onClick={async () => {
                if (await save({ kind: "add", body: { symbols, origin_tag: "09:25竞价" } })) setOpen(false);
              }}>加入今日预案（{symbols.length}）</button>
          </footer>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
