"use client";

import type { ApiAlertAssessment } from "@pgc-ai/api-contract";
import { optionsFor, outcomes, ReminderAssessment } from "./ReminderAssessment";
import { Challenge, CountercheckView } from "./Challenge";
import { Principles } from "@/components/research/library/Memory";
import { useRef, useState, type ReactNode } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, ChevronRight, X } from "lucide-react";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { api } from "@/lib/api";
import { ApiError } from "@/lib/httpClient";
import type { ResearchNote } from "@/lib/researchNotesApi";
import type { Plan } from "./journal";
import {
  levelLabel,
  planError,
  planTime,
  proposal,
  resultLabel,
  type PlanChange,
  type PlanRecord,
  type Result,
  type Terms,
} from "./planModel";
import { PlanComparison, PreparationEvidence } from "./PlanComparison";
import { fromReport, type Report, type PreparationSeed } from "./planDraft";
import { ReportPicker, ReportEvidence } from "./PlanStudies";
import { PlanEditor, TermsView } from "./PlanEditor";
import { useCommitPlan, usePlanHistory } from "./usePlans";
import css from "./TradeDesk.module.css";

type Intent = "edit" | "history" | "check" | "archive";
type Details = {
  plan?: Plan;
  note?: ResearchNote;
  symbol?: string;
  initial?: Terms;
  changeLabel?: string;
  preparation?: PreparationSeed;
  report?: Report;
  intent?: Intent;
  preview?: boolean;
};

export function PlanButton({ children, className, ...seed }: Details & { children: ReactNode; className?: string }) {
  const [open, setOpen] = useState<{ owner: string; data: Details } | null>(null);
  const identity = useAuthStore((s) => s.authUser?.user_id);
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideResearch || s.hideSymbols);
  const gate = useGuestAuthGate();
  return (
    <Dialog.Root
      open={!!open && identity === open.owner && !hidden}
      onOpenChange={(visible) => {
        if (!visible) return setOpen(null);
        if (!identity) return gate("登录后可保存多种情景和交易计划");
        if (hidden) return useTerminalStore.getState().pushToast({ title: "请先关闭交易隐私遮挡", tone: "info" });
        setOpen({ owner: identity, data: seed });
      }}
    >
      <Dialog.Trigger type="button" className={className ?? "desk-button !text-optic"}>
        {children}
      </Dialog.Trigger>
      {open && open.owner === identity && !hidden && <PlanDialog {...open.data} close={() => setOpen(null)} />}
    </Dialog.Root>
  );
}

const titles = { edit: "制定预案", check: "核验情景", history: "计划沿革", archive: "归档预案" };
const actions = { connect: "调整共用入口", save: "已确认", check: "核验", restore: "恢复", archive: "归档" };

function ReviewLog({ record }: { record: PlanRecord }) {
  const i = record.checked_scenario;
  if (i == null) return null;
  const s = record.terms.scenarios[i],
    check = record.checks[String(i)];
  if (!s || !check) return null;
  return (
    <div className="space-y-2">
      <p>
        {s.label} · {check.quote ? check.quote.day + " 收盘 " + check.quote.price : "未取得收盘记录"}
      </p>
      {s.conditions.map((condition, j) => (
        <p key={j}>
          <span className="mr-2 text-optic">{resultLabel[check.results[j]]}</span>
          {condition}
        </p>
      ))}
      {check.alert && (
        <p className="text-optic">
          {levelLabel[check.alert.field]}提醒 · {outcomes[check.alert.outcome]}
        </p>
      )}
      {check.memo && <p>{check.memo}</p>}
    </div>
  );
}

function History({ book, restore }: { book: PlanRecord; restore: (r: PlanRecord) => void }) {
  const query = usePlanHistory(book.plan_id);
  if (query.isPending) return <p>读取中…</p>;
  const records = query.data?.pages.flat() ?? [];
  return (
    <div className="space-y-3">
      {query.isError && (
        <button className="desk-button" onClick={() => void query.refetch()}>
          读取失败，再试一次
        </button>
      )}
      {records.map((r) => (
        <details key={r.revision} className="rounded-subtle bg-subtle p-3" open={r.revision === book.revision}>
          <summary className="cursor-pointer text-[13px]">
            第 {r.revision} 条　{actions[r.action]}
            {r.restored_from ? "自第 " + r.restored_from + " 条" : ""}
            <time className="font-mono-num ml-2 text-xs text-ink2">{planTime(r.recorded_at)}</time>
          </summary>
          <div className="mt-3 space-y-3">
            {r.action === "check" ? <ReviewLog record={r} /> : <TermsView terms={r.terms} />}
            {r.action === "connect" && !r.entries?.length && <p className="text-ink2">已解除全部入口</p>}
            {!!r.entries?.length && <p className="text-ink2">当时共用　{r.entries.map((e) => e.source).join("、")}</p>}
            {r.report && <ReportEvidence report={r.report} />}
            {r.preparation && <PreparationEvidence note={r.preparation} />}
            {r.challenge && <CountercheckView value={r.challenge} />}
            {r.note && (
              <details className="break-words text-ink2">
                <summary className="cursor-pointer">来源笔记　{r.note.title}</summary>
                <p className="mt-2">原判断　{r.note.thesis}</p>
                <p>原反证　{r.note.counter_evidence || "未记录"}</p>
              </details>
            )}
            {r.origin && (
              <p className="break-words text-ink2">
                来源计划　{r.origin.source} · {r.origin.goal}
              </p>
            )}
            {(r.action === "save" || r.action === "restore") && r.revision !== book.generation && (
              <button className={css.secondary} onClick={() => restore(r)}>
                核对并恢复此版
              </button>
            )}
            {book.action === "archive" && r.revision === book.generation && (
              <button className={css.secondary} onClick={() => restore(r)}>
                恢复跟踪
              </button>
            )}
          </div>
        </details>
      ))}
      {query.hasNextPage && (
        <button className="desk-button" disabled={query.isFetchingNextPage} onClick={() => void query.fetchNextPage()}>
          更早记录
        </button>
      )}
    </div>
  );
}

export function PlanDialog({
  close,
  initial,
  changeLabel,
  preparation,
  report,
  symbol = "",
  plan,
  note,
  intent = "edit",
  preview: firstPreview,
}: Details & { close: () => void }) {
  const book = plan?.book;
  const [id] = useState(
    () =>
      book?.plan_id ??
      Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("")
  );
  const [shareOrigin, setShareOrigin] = useState(true);
  const [original] = useState(() => initial ?? proposal(symbol, plan, note));
  const [study, setStudy] = useState(report ? { source: report, before: original } : null);
  const [draft, setDraft] = useState(() => (report ? fromReport(original, report) : original));
  const [preview, setPreview] = useState(!!firstPreview);
  const [restore, setRestore] = useState<PlanRecord | null>(null);
  const [index, setIndex] = useState(draft.primary);
  const sc = draft.scenarios[index];
  const [results, setResults] = useState<Record<number, Result[]>>({});
  const [memos, setMemos] = useState<Record<number, string>>({});
  const rules = useTerminalStore((s) => s.monitorRules);
  const [assessment, setAssessment] = useState<ApiAlertAssessment>();
  const options = intent === "check" && index === draft.primary ? optionsFor(book, rules) : [];
  const invalidRule =
    assessment && !options.some((o) => o.rule_id === assessment.rule_id && o.field === assessment.field);
  const answers = results[index] ?? sc.conditions.map(() => "unknown" as const);
  const commit = useCommitPlan(close);
  const client = useQueryClient();
  const scroll = useRef<HTMLDivElement>(null);
  const error = intent === "edit" ? planError(draft) : "";
  const history = intent === "history" && !restore;
  const [validation, setValidation] = useState("");
  const change = (event: PlanChange) => {
    if (!commit.isPending) commit.mutate(event);
  };
  function submit() {
    if (error) {
      setValidation(error);
      return;
    }
    const base = { plan_id: id, revision: book?.revision ?? 0, confirmed: true };
    if (restore) return change({ ...base, action: "restore", from_revision: restore.revision });
    if (intent === "archive") return change({ ...base, action: "archive" });
    if (intent === "check") {
      if (!invalidRule)
        change({
          ...base,
          action: "check",
          scenario: index,
          results: answers,
          memo: memos[index] ?? "",
          alert: assessment,
        });
      return;
    }
    if (!preview) {
      setPreview(true);
      scroll.current?.scrollTo(0, 0);
      return;
    }
    change({
      ...base,
      action: "save",
      terms: draft,
      report: study ? { key: study.source.key, revision: study.source.revision } : undefined,
      preparation: preparation ? { target: preparation.target, receipt: preparation.receipt } : undefined,
      ...(!book && plan ? { origin: plan.id, origin_version: plan.version, share_origin: shareOrigin } : {}),
    });
  }
  const conflict = commit.error instanceof ApiError && commit.error.status === 409;
  const stock = useQuery({
    queryKey: ["plan-symbol", draft.symbol.split(".")[0]],
    enabled: !!draft.symbol && !plan?.name,
    queryFn: () => api.marketSearch(draft.symbol.split(".")[0], 6),
    staleTime: 30_000,
    retry: false,
  });
  const name = plan?.name || stock.data?.find((item) => item.symbol === draft.symbol)?.name || draft.symbol;
  return (
    <Dialog.Portal>
      <Dialog.Overlay className="fixed inset-0 z-[120] bg-black/55" />
      <Dialog.Content
        className="pgc-pop-in fixed left-1/2 top-1/2 z-[121] flex max-h-[94dvh] w-[min(600px,96vw)] -translate-x-1/2 -translate-y-1/2 flex-col rounded-card bg-panel text-xs leading-5 text-ink1 shadow-2xl"
        onPointerDownOutside={(e) => e.preventDefault()}
        onEscapeKeyDown={(e) => {
          if (commit.isPending) e.preventDefault();
        }}
      >
        <div className="p-4 pb-2">
          <div className="flex items-center justify-between">
            <Dialog.Title className="text-[15px] font-semibold">
              {restore ? "恢复计划" : preview ? "核对预案" : titles[intent]}　{name}
            </Dialog.Title>
            <Dialog.Close disabled={commit.isPending} aria-label="关闭预案" className="desk-button">
              <X size={16} />
            </Dialog.Close>
          </div>
          <Dialog.Description className="mt-1 text-ink2">
            {restore
              ? "将所选内容保存为新版本，原记录保留，条件需重新核验。"
              : intent === "archive"
                ? "将从在跟计划移除，共用入口将解除，原记录和成交保留。恢复后可重新关联。"
                : intent === "check"
                  ? "只保存所选情景的本次核验，不创建成交或提醒。"
                  : history
                    ? "按北京时间排列，最近的变更在上方。"
                    : "确认前仅为草稿。保存预案不会下单、记账或自动开启提醒。"}
          </Dialog.Description>
          {changeLabel && (
            <p className="font-mono-num mt-2 rounded-subtle bg-gold/10 px-3 py-1.5 text-gold">
              图上调整　{changeLabel}
              {error ? " · " + error : ""}
            </p>
          )}
        </div>
        <div ref={scroll} className="desk-scroll min-h-0 flex-1 overflow-y-auto px-4 pb-4">
          {preparation && <PreparationEvidence note={preparation} />}
          {study && <ReportEvidence report={study.source} />}
          {intent === "edit" &&
            !preview &&
            !!draft.symbol &&
            (study ? (
              <button
                className="mb-3 text-optic"
                onClick={() => {
                  setDraft(study.before);
                  setStudy(null);
                  setValidation("");
                }}
              >
                撤回建议并恢复引入报告前的草稿
              </button>
            ) : (
              <ReportPicker
                key={draft.symbol}
                symbol={draft.symbol}
                select={(source) => {
                  setStudy({ source, before: draft });
                  setDraft(fromReport(draft, source));
                  setValidation("");
                }}
              />
            ))}
          {restore?.report && <ReportEvidence report={restore.report} />}
          {restore ? (
            <>
              {book && <PlanComparison before={book.terms} after={restore.terms} />}
              {restore.preparation && <PreparationEvidence note={restore.preparation} />}
              <TermsView terms={restore.terms} />
            </>
          ) : history && book ? (
            <History
              book={book}
              restore={(r) => {
                setRestore(r);
                scroll.current?.scrollTo(0, 0);
              }}
            />
          ) : intent === "check" ? (
            <div className="space-y-3">
              <div className="flex flex-wrap gap-1">
                {draft.scenarios.map((s, i) => (
                  <button
                    className="desk-button"
                    key={i}
                    aria-pressed={index === i}
                    onClick={() => {
                      if (i !== index) setAssessment(undefined);
                      setIndex(i);
                    }}
                  >
                    {s.label}
                  </button>
                ))}
              </div>
              {plan?.quote && (
                <p className="font-mono-num text-ink2">
                  {plan.quote.day} 收盘 {plan.quote.price}
                </p>
              )}
              {sc.conditions.map((condition, i) => (
                <div key={i} className="flex flex-wrap items-center justify-between gap-2 rounded-subtle bg-subtle p-3">
                  <p className="min-w-0 flex-1 basis-44 break-words">{condition}</p>
                  <div className={css.segments}>
                    {(["unknown", "yes", "no"] as const).map((k) => (
                      <button
                        key={k}
                        aria-pressed={answers[i] === k}
                        onClick={() => setResults({ ...results, [index]: answers.map((a, j) => (i === j ? k : a)) })}
                      >
                        {resultLabel[k]}
                      </button>
                    ))}
                  </div>
                </div>
              ))}
              <p>原定应对　{sc.response}</p>
              <p className="text-gold">失效条件　{draft.invalidation}</p>
              <ReminderAssessment options={options} value={assessment} onChange={setAssessment} />
              <label className={css.field}>
                核验说明
                <textarea
                  maxLength={300}
                  rows={3}
                  value={memos[index] ?? ""}
                  onChange={(e) => setMemos({ ...memos, [index]: e.target.value })}
                  placeholder="记录信息来源和未确认事项"
                />
              </label>
            </div>
          ) : preview || intent === "archive" ? (
            <>
              {preview && plan && !book && (
                <p className="mb-3 rounded-subtle bg-optic/10 p-2 text-optic">
                  {shareOrigin
                    ? "与" + plan.source + "共用，修改预案时同步显示。原始价位与提醒保留。"
                    : "将另存为独立预案，原入口不变。"}
                </p>
              )}
              {preview && !!plan?.shared_entries?.length && (
                <p className="mb-3 text-optic">同步至　{plan.shared_entries.map((e) => e.source).join("、")}</p>
              )}
              {preview && <Principles symbol={draft.symbol} />}
              {preview && plan && <PlanComparison before={proposal(draft.symbol, plan)} after={draft} />}
              {book && preview && (
                <details className="mb-3">
                  <summary className="cursor-pointer text-optic">对照原版 · 第 {book.generation} 条</summary>
                  <TermsView terms={book.terms} />
                </details>
              )}
              <TermsView terms={draft} />
              {preview && <Challenge terms={draft} />}
            </>
          ) : (
            <>
              {note && <p className="mb-3 text-ink2">来自 {note.title}，独立保存，不修改原记录。</p>}
              {plan && !book && (
                <label className="mb-3 flex cursor-pointer gap-2 rounded-subtle bg-optic/10 p-2.5">
                  <input
                    type="checkbox"
                    className="mt-1 self-start"
                    checked={shareOrigin}
                    onChange={(e) => setShareOrigin(e.target.checked)}
                  />
                  <span>
                    与{plan.source}共用这份预案
                    <span className="block text-ink2">
                      {shareOrigin ? "两处都能修改和核验。保留原始价位及已设提醒。" : "将另存为一份独立预案。"}
                    </span>
                  </span>
                </label>
              )}
              <PlanEditor
                terms={draft}
                key={study?.source.key}
                locked={!!(plan || note || symbol || study)}
                update={(t) => {
                  setDraft(t);
                  setValidation("");
                }}
              />
            </>
          )}
        </div>
        {!history && (
          <div className="p-4 pt-2">
            {(validation || commit.error) && (
              <p role="alert" className="mb-2 text-gold">
                {validation ||
                  (conflict
                    ? preparation
                      ? "清单或计划已变化，请刷新后再核对。"
                      : "计划或提醒已更新，请重新核对后再提交。"
                    : "未能保存，检查输入和网络后重试。")}
              </p>
            )}
            <div className="flex items-center gap-2">
              {restore ? (
                <button className={css.secondary} onClick={() => setRestore(null)}>
                  返回历史
                </button>
              ) : preview ? (
                <button className={css.secondary} onClick={() => setPreview(false)}>
                  返回修改
                </button>
              ) : (
                <button className={css.secondary} onClick={close} disabled={commit.isPending}>
                  取消
                </button>
              )}
              {conflict ? (
                <button
                  className={css.primary}
                  onClick={() => {
                    for (const key of ["trade-journal", "personal-plans", "plan-history", "close-preparation"])
                      void client.invalidateQueries({ queryKey: [key] });
                    close();
                  }}
                >
                  放弃草稿并刷新
                </button>
              ) : (
                <button className={css.primary} disabled={commit.isPending || !!invalidRule} onClick={submit}>
                  {commit.isPending
                    ? "保存中…"
                    : restore
                      ? "确认恢复"
                      : intent === "archive"
                        ? "确认归档"
                        : intent === "check"
                          ? "确认核验"
                          : preview
                            ? "确认保存预案"
                            : "核对预案"}
                  {preview ? <Check size={14} /> : <ChevronRight size={14} />}
                </button>
              )}
            </div>
          </div>
        )}
      </Dialog.Content>
    </Dialog.Portal>
  );
}
