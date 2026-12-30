import * as Dialog from "@radix-ui/react-dialog";
import { useState } from "react";
import { useQuery, useQueryClient, type QueryKey } from "@tanstack/react-query";
import { Download, X } from "lucide-react";
import { matrixQuery } from "@/lib/screenerQueries";
import { AuctionTailBadge } from "@/components/screener/AuctionTailBadge";
import {
  HISTORICAL_LEGACY_LABEL,
  auctionImportSnapshotKey,
  canRunLiveAuctionActions,
  filterV6ImportCandidates,
  isValidIsoDay,
  resolveAuctionQuantScore,
  verifyActiveTodayPlanDay,
} from "@/components/screener/auctionPresentation";
import type { AuctionCandidateItem, AuctionMatrixPayload } from "@/types/callAuction";
import { code, pct, tone, type Save } from "./model";
import css from "./Plan.module.css";

interface ImportBodyProps {
  day: string;
  deskQueryKey?: QueryKey;
  snapshotKey: string;
  queryKey: QueryKey;
  rows: AuctionCandidateItem[];
  busy: boolean;
  validSnapshot: boolean;
  isFetching: boolean;
  isLoading: boolean;
  isError: boolean;
  isCorrupted: boolean;
  isLegacyReadonly: boolean;
  isDateMismatch: boolean;
  onRetry: () => void;
  save: Save;
  onClose: () => void;
}

function TodayPlanAuctionImportBody({
  day,
  deskQueryKey,
  snapshotKey,
  queryKey,
  rows,
  busy,
  validSnapshot,
  isFetching,
  isLoading,
  isError,
  isCorrupted,
  isLegacyReadonly,
  isDateMismatch,
  onRetry,
  save,
  onClose,
}: ImportBodyProps) {
  const [chosen, setChosen] = useState<string[]>([]);
  const client = useQueryClient();
  const symbols = chosen.filter((s) => rows.some((r) => r.symbol === s));
  const canSubmit = validSnapshot && !isFetching && !busy && symbols.length > 0;

  return (
    <>
      <div className={css.candidates}>
        {isError ? (
          <button type="button" onClick={onRetry}>读取失败，点击重试</button>
        ) : isLoading ? (
          <p>正在读取竞价记录…</p>
        ) : isCorrupted ? (
          <p role="status">原始竞价记录不完整，暂不可导入</p>
        ) : isLegacyReadonly ? (
          <p role="status">{HISTORICAL_LEGACY_LABEL}，暂不支持导入今日预案</p>
        ) : isDateMismatch ? (
          <p role="status">竞价快照日期与当前预案日不一致，暂不可导入</p>
        ) : !rows.length ? (
          <p>该日暂无竞价候选</p>
        ) : (
          rows.map((r) => {
            const score = resolveAuctionQuantScore(r);
            return (
              <label key={r.symbol}>
                <input
                  type="checkbox"
                  disabled={busy || !validSnapshot}
                  checked={symbols.includes(r.symbol)}
                  onChange={(e) =>
                    setChosen(
                      e.target.checked
                        ? [...symbols, r.symbol]
                        : symbols.filter((s) => s !== r.symbol)
                    )
                  }
                />
                <span><strong>{r.name}</strong> <small>{code(r.symbol)}</small></span>
                <AuctionTailBadge item={r} />
                <span data-tone={tone(r.auc_pct_chg)}>{pct(r.auc_pct_chg)}</span>
                <b>{score != null ? `${score.toFixed(1)} 分` : "--"}</b>
              </label>
            );
          })
        )}
      </div>
      <footer>
        <button
          type="button"
          disabled={!rows.length || busy || !validSnapshot || isFetching}
          onClick={() =>
            setChosen(symbols.length === rows.length ? [] : rows.map((r) => r.symbol))
          }
        >
          {symbols.length && symbols.length === rows.length ? "取消全选" : "全选"}
        </button>
        <button
          type="button"
          disabled={!canSubmit}
          className={css.primary}
          onClick={async () => {
            if (!verifyActiveTodayPlanDay(client, day, deskQueryKey)) {
              setChosen([]);
              return;
            }
            const cachedQuery = client.getQueryCache().find({ queryKey, exact: true });
            if (
              !cachedQuery ||
              cachedQuery.state.status !== "success" ||
              cachedQuery.state.error != null ||
              cachedQuery.state.fetchStatus === "fetching"
            ) {
              setChosen([]);
              return;
            }
            const latest = cachedQuery.state.data as AuctionMatrixPayload | undefined;
            const latestValid = canRunLiveAuctionActions({
              matrix: latest,
              expectedDate: day,
              isHistoricalView: false,
              isPlaceholderData: false,
              isError: false,
            });
            const latestKey = auctionImportSnapshotKey(day, latest, latestValid, false);
            if (!canSubmit || !latestValid || latestKey !== snapshotKey) {
              setChosen([]);
              return;
            }
            const verifiedRows = filterV6ImportCandidates(latest);
            const verified = symbols.filter((s) => verifiedRows.some((r) => r.symbol === s));
            if (!verified.length) {
              setChosen([]);
              return;
            }
            if (await save({ kind: "add", body: { symbols: verified, origin_tag: "09:25竞价" } })) {
              setChosen([]);
              onClose();
            }
          }}
        >
          加入今日预案（{symbols.length}）
        </button>
      </footer>
    </>
  );
}

export function TodayPlanAuctionImportModal({ day, deskQueryKey, busy, save }: {
  day: string; deskQueryKey?: QueryKey; busy: boolean; save: Save;
}) {
  const [open, setOpen] = useState(false);
  const queryOpts = matrixQuery(day, "all", null);
  const matrix = useQuery({ ...queryOpts, enabled: open });
  const data = matrix.data;
  const validSnapshot = canRunLiveAuctionActions({
    matrix: data,
    expectedDate: day,
    isHistoricalView: false,
    isPlaceholderData: matrix.isPlaceholderData,
    isError: matrix.isError,
  });
  const snapshotKey = auctionImportSnapshotKey(day, data, validSnapshot, matrix.isError);
  const rows = validSnapshot ? filterV6ImportCandidates(data) : [];
  const isLegacyReadonly = Boolean(data && (data.scorer_version !== "v6" || data.is_historical_replay));
  const isCorrupted = data?.display_state === "corrupted_archive";
  const isDateMismatch = Boolean(data && (!isValidIsoDay(data.trade_date) || data.trade_date !== day));

  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Trigger><Download size={14} />从 09:25 竞价导入</Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className={css.scrim} />
        <Dialog.Content className={css.modal}>
          <div className={css.modalTitle}>
            <Dialog.Title>从 09:25 竞价导入</Dialog.Title>
            <Dialog.Close aria-label="关闭竞价导入"><X size={17} /></Dialog.Close>
          </div>
          <Dialog.Description>
            <time className="font-mono-num">{day}</time> · 按竞价评分从高到低，勾选后加入观察备选
          </Dialog.Description>
          <TodayPlanAuctionImportBody
            key={open ? snapshotKey : "closed"}
            day={day}
            deskQueryKey={deskQueryKey}
            snapshotKey={snapshotKey}
            queryKey={queryOpts.queryKey}
            rows={rows}
            busy={busy}
            validSnapshot={validSnapshot}
            isFetching={matrix.isFetching}
            isLoading={matrix.isLoading}
            isError={matrix.isError}
            isCorrupted={isCorrupted}
            isLegacyReadonly={isLegacyReadonly}
            isDateMismatch={isDateMismatch}
            onRetry={() => void matrix.refetch()}
            save={save}
            onClose={() => setOpen(false)}
          />
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
