"use client";

import * as Dialog from "@/components/shared/ControlledDialog";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Archive, ArrowRight, Check, FlaskConical, FolderOpen, History, Plus, X } from "lucide-react";
import { useState } from "react";
import { useGuestAuthGate } from "@/hooks/useAuthRedirect";
import { memberUserId } from "@/lib/authSession";
import { useAuthStore } from "@/stores/useTerminalStore";
import { StudyEditor } from "./StudyEditor";
import { StudyResults } from "./StudyResults";
import {
  beginStudy,
  describe,
  fail,
  invalid,
  lab,
  type SavedStudy,
  type Study,
  type StudyResult,
} from "./studyModel";
import css from "./Study.module.css";

export default function StrategyLab({ open, close }: { open: boolean; close: () => void }) {
  const id = useAuthStore((s) => s.authUser?.user_id);
  const member = memberUserId(id);
  const calendar = useQuery({
    queryKey: ["study-days"],
    queryFn: ({ signal }) => lab.days(signal),
    staleTime: 60_000,
    enabled: open,
    retry: false,
  });
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(value) => {
        if (!value) close();
      }}
    >
      {calendar.data?.length ? (
        <Workbench key={member} owner={member} days={calendar.data} active={open} close={close} />
      ) : (
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-[124] bg-black/50" />
          <Dialog.Content className={css.shell}>
            <div className="flex items-center justify-between">
              <Dialog.Title className="text-base font-bold text-ink1">条件实验室</Dialog.Title>
              <Dialog.Close className="desk-button" aria-label="关闭实验室">
                <X size={16} />
              </Dialog.Close>
            </div>
            <Dialog.Description>
              {calendar.isFetching ? "正在读取交易日…" : "暂无可用的收盘行情。"}
            </Dialog.Description>
            {!calendar.isFetching && (
              <button className="desk-button" onClick={() => void calendar.refetch()}>
                重试
              </button>
            )}
          </Dialog.Content>
        </Dialog.Portal>
      )}
    </Dialog.Root>
  );
}

function Workbench({
  owner,
  days,
  active,
  close,
}: {
  owner: string;
  days: string[];
  active: boolean;
  close: () => void;
}) {
  const [spec, setSpec] = useState<Study>(() => beginStudy(days));
  const [past, setPast] = useState<Study[]>([]);
  const [future, setFuture] = useState<Study[]>([]);
  const [draft, setDraft] = useState<string | null>(null);
  const [label, setLabel] = useState("");
  const [view, setView] = useState<"form" | "results">("form");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [record, setRecord] = useState<SavedStudy>();
  const [baseline, setBaseline] = useState<StudyResult>();
  const [result, setResult] = useState<StudyResult>();
  const [library, setLibrary] = useState(false);
  const [history, setHistory] = useState("");
  const openGuest = useGuestAuthGate();
  const client = useQueryClient();
  const listing = useQuery({
    queryKey: ["member-studies", owner, history],
    queryFn: ({ signal }) => lab.list(history || undefined, signal),
    enabled: !!owner && active && library,
    retry: false,
  });

  const replace = (next: Study, before: Study[] = [], after: Study[] = []) => {
    setPast(before.slice(-20));
    setFuture(after);
    setSpec(next);
    setResult(undefined);
    setError("");
    setNotice("");
  };
  const update = (next: Study) => {
    if (JSON.stringify(spec) === JSON.stringify(next)) {
      setError("");
      return;
    }
    replace(next, [...past, spec]);
  };
  const undo = past.length
    ? () => replace(past[past.length - 1], past.slice(0, -1), [spec, ...future])
    : undefined;
  const redo = future.length ? () => replace(future[0], [...past, spec], future.slice(1)) : undefined;
  const reset = () => {
    setLibrary(false);
    setHistory("");
    setView("form");
    replace(beginStudy(days));
    setDraft(null);
    setRecord(undefined);
    setLabel("");
    setBaseline(undefined);
  };
  const signIn = () => {
    close();
    openGuest("登录后可以保存自己的选股实验和回测记录。");
  };
  const task = async (key: string, operation: () => Promise<void>) => {
    if (busy) return;
    setBusy(key);
    setError("");
    setNotice("");
    try {
      await operation();
    } catch (e) {
      setError(fail(e));
    } finally {
      setBusy("");
    }
  };
  const check = invalid(spec, days);
  const run = () =>
    task("run", async () => {
      const next = await lab.run(spec);
      setResult(next);
      setView("results");
    });
  const invalidate = () => client.invalidateQueries({ queryKey: ["member-studies", owner] });
  const save = (copy = false) =>
    task("save", async () => {
      if (!result || draft !== null) return;
      if (!owner) return signIn();
      if (!label.trim()) {
        setError("请为这次实验起个名字。");
        return;
      }
      const next = await lab.save(label, result, copy ? undefined : record);
      setRecord(next);
      setBaseline(result);
      setNotice("已保存「" + next.label + "」第 " + next.revision + " 版");
      await invalidate();
    });
  const read = (saved: SavedStudy, past: boolean) =>
    task("open", async () => {
      const opened = await lab.open(saved);
      setRecord(past || saved.archived ? undefined : saved);
      replace(opened.study);
      setBaseline(opened.result);
      setResult(opened.result);
      setLabel(saved.label);
      setDraft(null);
      setView("results");
      setLibrary(false);
      setNotice(
        (past || saved.archived ? "旧版只读，可另存副本 · " : "") + "已打开第 " + saved.revision + " 版"
      );
    });
  const archive = (saved: SavedStudy) =>
    task("archive", async () => {
      await lab.archive(saved);
      if (saved.experiment_id === record?.experiment_id) setRecord(undefined);
      setNotice(saved.archived ? "已恢复到实验册" : "已归档，可以在实验册中恢复");
      await invalidate();
    });
  const locked = Boolean(busy);
  return (
    <Dialog.Portal>
      <Dialog.Overlay className="fixed inset-0 z-[124] bg-black/50 backdrop-blur-sm" />
      <Dialog.Content
        className={css.shell}
        aria-busy={locked}
        onOpenAutoFocus={(e) => {
          e.preventDefault();
          (e.currentTarget as HTMLElement | null)?.focus();
        }}
      >
        <div className="flex shrink-0 flex-wrap items-center justify-between gap-1">
          <div>
            <Dialog.Title className="flex items-center gap-2 text-base font-bold text-ink1">
              <FlaskConical className="text-optic" size={19} />
              条件实验室
            </Dialog.Title>
            <Dialog.Description className="mt-1 hidden text-[11px] sm:block">
              按收盘数据筛选，最多验证 60 个交易日。仅计算所选条件。
            </Dialog.Description>
          </div>
          <div className="flex items-center gap-1">
            <button className="desk-button" disabled={locked} onClick={reset}>
              <Plus size={15} />
              新建
            </button>
            <button
              className="desk-button"
              disabled={locked}
              aria-pressed={library}
              onClick={() => {
                if (!owner) return signIn();
                setLibrary(!library);
                setHistory("");
                setError("");
              }}
            >
              <FolderOpen size={15} />
              {library ? "返回编辑" : "实验册"}
            </button>
            <Dialog.Close aria-label="关闭实验室" className="desk-button bg-subtle">
              <X size={16} />
            </Dialog.Close>
          </div>
        </div>
        {(error || notice) && (
          <p
            role="status"
            className={"flex items-center gap-1 text-[12px] " + (error ? "text-gold" : "text-optic")}
          >
            {!error && <Check size={14} />}
            {error || notice}
          </p>
        )}
        {library ? (
          <div className={css.scroll}>
            {history && (
              <button className="desk-button mb-2" onClick={() => setHistory("")}>
                返回全部实验
              </button>
            )}
            {listing.isLoading ? (
              "正在打开实验册…"
            ) : listing.isError ? (
              <button className="desk-button" onClick={() => void listing.refetch()}>
                读取失败，重新打开
              </button>
            ) : !listing.data?.length ? (
              <p className="rounded-[var(--desk-round)] bg-subtle p-6">
                尚未保存实验。验证条件后输入名字，即可保存当次回测。
              </p>
            ) : (
              <ol className="space-y-2">
                {listing.data.map((item) => (
                  <li
                    key={item.experiment_id + item.revision}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-[var(--desk-round)] bg-subtle px-4 py-3"
                  >
                    <button
                      className="min-w-0 flex-1 basis-64 space-y-1 text-left hover:text-optic"
                      disabled={locked}
                      onClick={() => void read(item, !!history)}
                    >
                      <p className="break-all text-[13px] font-semibold text-ink1">
                        {item.label}
                        <span className="ml-2 text-[11px] font-normal text-ink2">
                          第 {item.revision} 版 {item.archived ? "· 已归档" : ""}
                        </span>
                      </p>
                      <p className="font-mono-num tabular-nums text-[11px]">
                        {item.study.start} — {item.study.end} · 每日 {item.study.daily_limit} 只 · 观察{" "}
                        {item.study.horizon} 日
                      </p>
                      <p className="break-all leading-5">{describe(item.study.groups)}</p>
                    </button>
                    <div className="flex flex-wrap gap-1">
                      {!history && (
                        <>
                          <button
                            className="desk-button"
                            disabled={locked}
                            onClick={() => setHistory(item.experiment_id)}
                          >
                            <History size={14} />
                            历史版本
                          </button>
                          <button
                            className="desk-button"
                            disabled={locked}
                            onClick={() => void archive(item)}
                          >
                            <Archive size={14} />
                            {item.archived ? "恢复" : "归档"}
                          </button>
                        </>
                      )}
                      <button
                        className="desk-button"
                        disabled={locked}
                        onClick={() => void read(item, !!history)}
                      >
                        打开
                        <ArrowRight size={13} />
                      </button>
                    </div>
                  </li>
                ))}
              </ol>
            )}
          </div>
        ) : (
          <>
            <div className="flex shrink-0 gap-1 md:hidden">
              <button className="desk-button" aria-pressed={view === "form"} onClick={() => setView("form")}>
                编辑条件
              </button>
              <button
                className="desk-button"
                disabled={!result || draft !== null}
                aria-pressed={view === "results"}
                onClick={() => setView("results")}
              >
                查看结果
              </button>
            </div>
            <div className={css.body} data-pane={view}>
              <div className={css.left}>
                <div className={css.scroll}>
                  <StudyEditor
                    spec={spec}
                    days={days}
                    draft={draft}
                    setDraft={setDraft}
                    update={update}
                    undo={undo}
                    redo={redo}
                    warn={setError}
                    busy={locked}
                  />
                </div>
                <div className={css.foot}>
                  <span className="mr-auto text-[11px]">
                    {check || (draft !== null ? "请先生成条件" : "按交易日逐日重算")}
                  </span>
                  <button
                    className={css.primary}
                    disabled={locked || !!check || draft !== null}
                    onClick={() => void run()}
                  >
                    {busy === "run" ? "正在验证…" : result ? "重新验证" : "验证条件"}
                  </button>
                </div>
              </div>
              <div className={css.right}>
                <div className={css.scroll}>
                  {result && draft === null ? (
                    <StudyResults
                      key={result.digest}
                      result={result}
                      saved={result === baseline}
                      prior={result !== baseline ? baseline : undefined}
                    />
                  ) : (
                    <div className="flex h-full flex-col justify-center gap-5 px-4 sm:px-9">
                      <div className="flex items-center gap-2 font-medium text-optic">
                        <FlaskConical size={22} />
                        {draft !== null ? "文字待确认" : "本次验证"}
                      </div>
                      <div className="space-y-3">
                        {spec.groups.map((group, i) => (
                          <p key={i} className="break-all text-base font-medium leading-7 text-ink1">
                            {i > 0 && <span className="mr-2 text-sm text-gold">或</span>}
                            {describe([group])}
                          </p>
                        ))}
                      </div>
                      <p className="leading-6">
                        在 {spec.start} 至 {spec.end} 的收盘行情中，每天最多取{" "}
                        {Number.isFinite(spec.daily_limit) ? spec.daily_limit : "—"} 只，观察随后{" "}
                        {spec.horizon} 个交易日的变化。截止日后的行情不参与计算。
                      </p>
                    </div>
                  )}
                </div>
                {result && draft === null && (
                  <div className={css.foot}>
                    <input
                      value={label}
                      aria-label="实验名称"
                      maxLength={48}
                      placeholder="实验名称"
                      className="flex-1 basis-40"
                      disabled={locked}
                      onChange={(e) => setLabel(e.target.value)}
                    />
                    {record && (
                      <button className="desk-button" disabled={locked} onClick={() => void save(true)}>
                        另存副本
                      </button>
                    )}
                    <button className={css.primary} disabled={locked} onClick={() => void save()}>
                      {busy === "save" ? "保存中…" : record ? "保存新版" : "保存实验"}
                    </button>
                  </div>
                )}
              </div>
            </div>
          </>
        )}
      </Dialog.Content>
    </Dialog.Portal>
  );
}
