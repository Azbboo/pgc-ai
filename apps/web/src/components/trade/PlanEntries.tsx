"use client";

import { formatPoolText } from "@/lib/poolLabels";

import * as Dialog from "@radix-ui/react-dialog";
import Link from "next/link";
import { Link2, X } from "lucide-react";
import { useState } from "react";
import { ApiError } from "@/lib/httpClient";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { amount, recordPlanHref, type Plan } from "./journal";
import { entryName, entryRevision, resolveEntry, sameEntries } from "./planBindings";
import { PlanButton } from "./PlanDialog";
import { planTime } from "./planModel";
import { useCommitPlan, usePlans } from "./usePlans";
import css from "./TradeDesk.module.css";

function PriceLine({ item }: { item: Plan }) {
  return (
    <span className="flex flex-wrap gap-x-3 text-ink2">
      <span>
        观察{" "}
        <b className="font-mono-num font-medium text-gold">
          {amount(item.low)}
          {item.low !== item.high && " – " + amount(item.high)}
        </b>
      </span>
      <span>
        防守 <b className="font-mono-num font-medium">{amount(item.stop)}</b>
      </span>
      <span>
        目标 <b className="font-mono-num font-medium">{amount(item.target)}</b>
      </span>
    </span>
  );
}

function Selection({
  current,
  origin,
  sources,
  stale,
  refresh,
  close,
}: {
  current: Plan;
  origin: Plan;
  sources: Plan[];
  stale: boolean;
  refresh: () => void;
  close: () => void;
}) {
  const book = current.book!;
  const [picked, setPicked] = useState(() =>
    sources.filter(
      (p) => p.bound_to === current.id || (!p.bound_to && p.id === origin.id && p.version === origin.version)
    )
  );
  const commit = useCommitPlan(close);
  const conflict = commit.error instanceof ApiError && commit.error.status === 409;
  const expired = (book.entries ?? []).filter(
    (e) => !sources.some((s) => s.id === e.id && s.version === e.version && s.bound_to === current.id)
  );
  const changed = !sameEntries(picked, book.entries ?? []);
  return (
    <>
      <div className="my-3 space-y-1 rounded-subtle bg-optic/10 p-3">
        <div className="flex flex-wrap justify-between gap-1 text-optic">
          <b>共用后跟随这份预案</b>
          <span className="font-mono-num">
            第 {book.generation} 条 · {planTime(book.terms_at ?? book.recorded_at)}
          </span>
        </div>
        <div className="break-words font-medium">{current.goal}</div>
        <PriceLine item={current} />
        <p className="break-words text-ink2">{book.terms.scenarios[book.terms.primary].response}</p>
      </div>
      {expired.length > 0 && (
        <p role="status" className="mb-3 text-gold">
          {expired.map(entryName).join("、")}已变化或移除。保存时清除原关联，如需继续共用，请重新勾选。
        </p>
      )}
      <fieldset className="space-y-1.5" disabled={stale || conflict || commit.isPending}>
        <legend>勾选要共用的入口，取消勾选即可解除。</legend>
        {sources.map((item) => {
          const busy = !!item.bound_to && item.bound_to !== current.id;
          const selected = picked.some((e) => e.id === item.id);
          return (
            <label
              key={item.id}
              className={
                "flex gap-2.5 rounded-subtle p-3 " +
                (busy ? "opacity-70" : selected ? "cursor-pointer bg-optic/10" : "cursor-pointer bg-subtle")
              }
            >
              <input
                type="checkbox"
                disabled={busy}
                checked={selected}
                className="mt-1 h-4 w-4 shrink-0"
                onChange={(e) =>
                  setPicked(e.target.checked ? [...picked, item] : picked.filter((s) => s.id !== item.id))
                }
              />
              <span className="min-w-0 flex-1 break-words">
                <span className="font-semibold">{entryName(item)}</span>
                {busy ? (
                  <span className="ml-2 text-gold">请先从原预案解除</span>
                ) : (
                  item.bound_to && <span className="ml-2 text-optic">{selected ? "已共用" : "将解除"}</span>
                )}
                <span className="block text-ink2">{item.goal || "未填写观察理由"}</span>
                <PriceLine item={item} />
              </span>
            </label>
          );
        })}
        {!sources.length && <p className="text-ink2">待买预案与核心计划中还没有这只股票。</p>}
      </fieldset>
      <div className="sticky bottom-0 mt-3 bg-panel py-3">
        {stale || conflict ? (
          <p role="alert" className="mb-2 text-gold">
            入口或预案已变更，请刷新后再确认。
          </p>
        ) : (
          commit.isError && (
            <p role="alert" className="mb-2 text-gold">
              未保存，请核对选择后重试。
            </p>
          )
        )}
        {picked.length > 8 && (
          <p role="alert" className="text-gold">
            一份预案最多共用 8 个入口。
          </p>
        )}
        <div className="flex justify-end gap-2">
          <Dialog.Close className={css.secondary} disabled={commit.isPending}>
            取消
          </Dialog.Close>
          {stale || conflict ? (
            <button className={css.primary} disabled={commit.isPending} onClick={refresh}>
              重新核对
            </button>
          ) : (
            <button
              className={css.primary}
              disabled={!changed || picked.length > 8 || commit.isPending}
              onClick={() =>
                commit.mutate({
                  action: "connect",
                  confirmed: true,
                  plan_id: book.plan_id,
                  revision: book.revision,
                  entries: picked.map(({ id, version }) => ({ id, version })),
                })
              }
            >
              {commit.isPending ? "保存中…" : picked.length ? "确认共用" : "确认解除"}
            </button>
          )}
        </div>
      </div>
    </>
  );
}

function EntryPicker({
  origin,
  plans,
  refresh,
  close,
}: {
  origin: Plan;
  plans: Plan[];
  refresh: () => void;
  close: () => void;
}) {
  const [frozen] = useState(plans);
  const books = frozen.filter((p) => p.book);
  const sources = frozen.filter((p) => !p.book);
  const initial = resolveEntry(frozen, origin.id, origin.symbol);
  const [id, setId] = useState(origin.book ? origin.id : initial?.book ? initial.id : "");
  const current = books.find((p) => p.id === id);
  const stale = entryRevision(frozen) !== entryRevision(plans);
  if ((!origin.book && !initial) || (origin.book && !current))
    return <p className="py-4 text-gold">预案已移除或归档，请返回预案页核对。</p>;
  return (
    <>
      {!origin.book && !initial?.book && current && (
        <button className="desk-button !text-optic" onClick={() => setId("")}>
          重选预案
        </button>
      )}
      {!origin.book && !initial?.book && !current && (
        <fieldset className="mt-3 space-y-2">
          <legend>选择已有预案</legend>
          {!books.length && <p className="pb-4 text-ink2">还没有这只股票的预案。返回入口后可直接制定。</p>}
          {books.map((p) => (
            <label key={p.id} className="flex cursor-pointer items-start gap-2 rounded-subtle bg-subtle p-3">
              <input
                type="radio"
                name="shared-plan"
                checked={p.id === id}
                onChange={() => setId(p.id)}
                className="mt-1"
              />
              <span className="min-w-0 break-words">
                {p.goal}{" "}
                <span className="font-mono-num text-ink2">
                  {planTime(p.book!.terms_at ?? p.book!.recorded_at)}
                </span>
                <PriceLine item={p} />
              </span>
            </label>
          ))}
        </fieldset>
      )}
      {current ? (
        <Selection
          key={id}
          origin={origin}
          current={current}
          sources={sources}
          stale={stale}
          refresh={refresh}
          close={close}
        />
      ) : (
        stale && (
          <button className={css.secondary} onClick={refresh}>
            重新核对
          </button>
        )
      )}
    </>
  );
}

export function PlanEntries({ plan }: { plan: Plan }) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideResearch || s.hideSymbols);
  const [start, setStart] = useState<{ owner: string; plan: Plan } | null>(null);
  const visible = !!start && owner === start.owner && !hidden;
  if (!owner || hidden) return null;
  return (
    <Dialog.Root open={visible} onOpenChange={(v) => setStart(v ? { owner, plan } : null)}>
      <Dialog.Trigger type="button" className="desk-button gap-1">
        <Link2 size={14} />
        {plan.book ? "共用入口" : "关联已有预案"}
      </Dialog.Trigger>
      {visible && (
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-[120] bg-black/50" />
          <Dialog.Content className="pgc-pop-in desk-scroll fixed left-1/2 top-1/2 z-[121] max-h-[92dvh] w-[min(500px,96vw)] -translate-x-1/2 -translate-y-1/2 overflow-y-auto rounded-card bg-panel px-4 pt-4 text-xs leading-5 text-ink1 shadow-2xl">
            <div className="flex items-center justify-between">
              <Dialog.Title className="text-sm font-semibold">共用预案　{start.plan.name}</Dialog.Title>
              <Dialog.Close aria-label="关闭共用入口" className="desk-button">
                <X size={16} />
              </Dialog.Close>
            </div>
            <Dialog.Description className="mt-1 text-ink2">
              修改和核验会同步至所选入口，记成交时直接带入预案。原始观察、价格提醒和历史成交保留。
            </Dialog.Description>
            <EntryOverlay origin={start.plan} close={() => setStart(null)} />
          </Dialog.Content>
        </Dialog.Portal>
      )}
    </Dialog.Root>
  );
}

function EntryOverlay({ origin, close }: { origin: Plan; close: () => void }) {
  const [epoch, setEpoch] = useState(0);
  const query = usePlans(false, true, true);
  return query.isError ? (
    <button className="desk-button my-4" onClick={() => void query.refetch()}>
      读取失败，重试
    </button>
  ) : !query.data ? (
    <p className="py-4">正在核对入口…</p>
  ) : (
    <EntryPicker
      key={epoch}
      origin={origin}
      plans={query.data.filter((p) => p.symbol === origin.symbol)}
      refresh={() => void query.refetch().then(() => setEpoch((n) => n + 1))}
      close={close}
    />
  );
}

export function PlanEntryStrip({
  query,
  id,
  symbol,
  lockedAt,
  label = "记成交",
  showRecord = true,
}: {
  query: ReturnType<typeof usePlans>;
  id: string;
  symbol: string;
  lockedAt?: string | null;
  label?: string;
  showRecord?: boolean;
}) {
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  if (hidden || !query.isEnabled) return null;
  const plans = query.data ?? [];
  const item = resolveEntry(plans, id, symbol);
  const raw = plans.find((p) => p.id === id && p.symbol === symbol);
  if (query.isLoading) return <span className="text-ink2">核对预案中…</span>;
  if (query.isError || !item || (lockedAt && raw?.saved_at !== lockedAt))
    return (
      <button type="button" className="desk-button" onClick={() => void query.refetch()}>
        重新核对预案
      </button>
    );
  const check = item.book?.checks[String(item.book.terms.primary)];
  const detached =
    !item.book && plans.some((p) => p.symbol === symbol && p.book?.entries?.some((e) => e.id === id));
  const canLink = plans.some((p) => p.book && p.symbol === symbol);
  return (
    <div
      className={
        "flex w-full flex-wrap items-center gap-1.5 text-[11px] " +
        "max-sm:[&>button]:min-h-10 max-sm:[&>a]:min-h-10 " +
        (item.book ? "rounded-subtle bg-optic/[0.07] p-2.5" : "")
      }
    >
      {item.book ? (
        <>
          <div className="w-full break-words leading-5">
            <Link
              href={"/trade?tab=plans&focusPlan=" + encodeURIComponent(item.id)}
              className="font-semibold text-optic hover:underline"
            >
              共用预案 · 第 {item.book.generation} 条
            </Link>
            <span className="ml-2 text-ink2">{id.startsWith("slot:") ? "原盯盘价保留" : "原观察价保留"}</span>
            <p className="line-clamp-2">{formatPoolText(item.goal)}</p>
            <PriceLine item={item} />
            {check && (
              <span className="text-ink2">
                已核验 <span className="font-mono-num">{planTime(check.checked_at)}</span>
              </span>
            )}
          </div>
          <PlanButton plan={item}>修改预案</PlanButton>
          <PlanButton plan={item} intent="check">
            逐项核验
          </PlanButton>
        </>
      ) : (
        <>
          {detached && <p className="w-full text-gold">原入口已变化，重新核对后可继续共用。</p>}
          <PlanButton plan={item}>制定预案</PlanButton>
        </>
      )}
      {canLink && <PlanEntries plan={item} />}
      {showRecord && (
        <Link href={recordPlanHref(item)} className="desk-button !text-optic">
          {label}
        </Link>
      )}
    </div>
  );
}
