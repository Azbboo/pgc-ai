"use client";

import { useEffect, useRef, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { useQueryClient } from "@tanstack/react-query";
import { FileUp, ScanLine, X } from "lucide-react";
import type { ApiImportRequest } from "@pgc-ai/api-contract";
import { ApiError, request } from "@/lib/httpClient";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { acceptJournal } from "./journalCache";
import { labels, type Journal } from "./journal";
import {
  guessColumns,
  mapRows,
  parseTable,
  personalBatches,
  type Grid,
  type Mapping,
  type Preview,
} from "./importTable";
import { notesTable, openStatement, readImage } from "./localStatement";
import { ImportPreview } from "./ImportPreview";
import { ImportMapping } from "./ImportMapping";
import { BookCaption } from "./BookControl";
import css from "./TradeDesk.module.css";

const modes = { table: "表格", note: "文字或截图", undo: "导入记录" };
type Mode = keyof typeof modes;
type Review = { result: Preview; body: ApiImportRequest };

export function TradeImport({ journal, disabled }: { journal: Journal; disabled: boolean }) {
  const [open, setOpen] = useState(false);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const hidden = useTerminalStore((s) => s.privacyMode);
  if (!owner || !token || hidden) return null;
  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Trigger
        type="button"
        disabled={disabled}
        className="desk-button"
        aria-label="导入成交"
        title="导入成交与撤销批次"
      >
        <FileUp size={15} />
        <span className="hidden sm:inline">导入</span>
      </Dialog.Trigger>
      {open && (
        <ImportDialog
          key={owner + journal.account}
          journal={journal}
          owner={owner}
          token={token}
          close={() => setOpen(false)}
        />
      )}
    </Dialog.Root>
  );
}

function ImportDialog({
  journal,
  owner,
  token,
  close,
}: {
  journal: Journal;
  owner: string;
  token: string;
  close: () => void;
}) {
  const [mode, setMode] = useState<Mode>("table");
  const [text, setText] = useState("");
  const [progress, setProgress] = useState("");
  const [error, setError] = useState("");
  const [data, setData] = useState<Grid | null>(null);
  const [mapping, setMapping] = useState<Mapping>({});
  const [check, setCheck] = useState<Review | null>(null);
  const [image, setImage] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const scroll = useRef<HTMLDivElement>(null);
  const abort = useRef<AbortController | null>(null);
  const cache = useQueryClient();
  const account = journal.account;
  const batches = personalBatches(journal.fills);
  const undo = mode === "undo";
  const note = mode === "note";
  const stale = !!check && check.body.revision !== journal.revision;
  const blocked = busy || !!progress;
  useEffect(() => () => abort.current?.abort(), []);

  const reset = (next: Mode) => {
    setMode(next);
    setText("");
    setImage(null);
    setData(null);
    setCheck(null);
    setError("");
  };
  const identify = () => {
    try {
      const source = note ? notesTable(text) : parseTable(text);
      setData(source);
      setMapping(guessColumns(source.headers));
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "请检查文件和字段。");
    }
  };

  async function load(file?: File) {
    if (!file || blocked) return;
    const task = new AbortController();
    abort.current = task;
    setProgress(note ? "准备本地识别…" : "正在读取…");
    setError("");
    setText("");
    setImage(note ? file : null);
    try {
      const source = note
        ? await readImage(file, task.signal, (p) => {
            if (!task.signal.aborted) setProgress(p);
          })
        : await openStatement(file);
      if (task.signal.aborted) return;
      if (source.trim()) setText(source);
      else setError("未读出有效文字，请核对原件后手动填写。");
    } catch (err) {
      if (!task.signal.aborted) {
        const safe = err instanceof Error && /^请|^截图|^文件/.test(err.message);
        setError(safe ? err.message : "未读出有效内容，请复制成交明细或手动填写。");
      }
    } finally {
      if (!task.signal.aborted) setProgress("");
    }
  }
  async function send(body: ApiImportRequest) {
    if (busy || owner !== useAuthStore.getState().authUser?.user_id) return;
    const committing = body.action === "commit";
    const queryKey = ["trade-journal", owner, account, journal.book_id ?? "main"];
    setBusy(true);
    setError("");
    try {
      const result = await request<Preview>("/user/trades/import", {
        method: "POST",
        token,
        body: JSON.stringify({ ...body, book_id: journal.book_id ?? "main" }),
      });
      if (owner !== useAuthStore.getState().authUser?.user_id) return;
      if (result.committed && result.journal) {
        if (!(await acceptJournal(cache, owner, result.journal))) return;
        useTerminalStore
          .getState()
          .pushToast({ title: (undo ? "已撤销 " : "已导入 ") + result.count + " 笔成交", tone: "success" });
        close();
      } else if (!committing) {
        setCheck({ body, result });
        scroll.current?.scrollTo(0, 0);
      }
    } catch (err) {
      const conflict = err instanceof ApiError && err.status === 409;
      if (conflict || committing) {
        await cache.invalidateQueries({ queryKey });
        setCheck(null);
      }
      setError(
        conflict
          ? "账本或本批内容已有变化，请重新核对。"
          : committing
            ? "无法确认结果，请先刷新账本核对导入记录。"
            : "读取失败，请检查网络和字段后重试。"
      );
    } finally {
      setBusy(false);
    }
  }
  function verify() {
    if (!data) return;
    try {
      const rows = mapRows(data, mapping);
      void send({ account, rows, revision: journal.revision, action: "preview" });
    } catch (e) {
      setError(e instanceof Error ? e.message : "请核实字段。");
    }
  }
  const parsed = note
    ? text
        .split(/\r?\n/g)
        .map((l) => l.trim())
        .filter(Boolean)
    : undefined;
  return (
    <Dialog.Portal>
      <Dialog.Overlay className="fixed inset-0 z-[120] bg-black/50" />
      <Dialog.Content
        className="pgc-pop-in fixed left-1/2 top-1/2 z-[121] flex max-h-[94dvh] w-[min(920px,96vw)] -translate-x-1/2 -translate-y-1/2 flex-col rounded-card bg-panel text-xs leading-5 text-ink1 shadow-2xl"
        onEscapeKeyDown={(e) => {
          if (busy) e.preventDefault();
        }}
        onPointerDownOutside={(e) => e.preventDefault()}
      >
        <div className="flex flex-wrap items-center justify-between gap-2 p-4 pb-2">
          <Dialog.Title className="text-[15px] font-semibold">
            {check ? (undo ? "核对撤销范围" : "核对成交") : data ? "核对字段" : "导入成交"} ·{" "}
            {labels[account]}
          </Dialog.Title>
          <Dialog.Close aria-label="关闭导入" className="desk-button" disabled={busy}>
            <X size={16} />
          </Dialog.Close>
        </div>
        <Dialog.Description className="mb-3 px-4 text-ink2">
          {account === "actual" && <BookCaption market="CN_A" id={journal.book_id} />}A 股 · 人民币 ·
          北京时间　
          {undo ? "仅列出仍有有效成交的批次。" : "先在本机整理，预览时提交所选字段。确认后记入当前账本。"}
        </Dialog.Description>
        <div ref={scroll} className="desk-scroll min-h-0 flex-1 overflow-auto px-4">
          <fieldset className="min-w-0 space-y-3 pb-3" disabled={busy}>
            {check ? (
              <ImportPreview
                check={check.result}
                rows={check.body.rows}
                undo={undo}
                revise={(skip) => void send({ ...check.body, skip })}
              />
            ) : data ? (
              <ImportMapping
                data={data}
                raw={parsed}
                mapping={mapping}
                assign={setMapping}
                change={setData}
              />
            ) : (
              <>
                <div className={css.segments + " w-fit"}>
                  {(Object.keys(modes) as Mode[]).map((k) => (
                    <button
                      key={k}
                      disabled={!!progress}
                      aria-pressed={k === mode}
                      onClick={() => {
                        if (k !== mode) reset(k);
                      }}
                    >
                      {modes[k]}
                    </button>
                  ))}
                </div>
                {undo ? (
                  !batches.length ? (
                    <p className="rounded-subtle bg-subtle p-4 text-ink2">当前账本没有可以撤销的批次。</p>
                  ) : (
                    batches.map((b) => (
                      <div
                        key={b.batch}
                        className="flex flex-wrap items-center justify-between gap-2 rounded-subtle bg-subtle p-3"
                      >
                        <span>
                          <b>
                            第 {b.lastSeq} 条所在批次 · {b.count} 笔
                          </b>
                          <span className="ml-3 text-ink2">
                            {b.first.name}　{b.first.at.slice(0, 10)} 至 {b.last.at.slice(0, 10)}
                          </span>
                        </span>
                        <button
                          className={css.secondary}
                          onClick={() =>
                            void send({
                              account,
                              revision: journal.revision,
                              action: "preview",
                              undo_batch: b.batch,
                            })
                          }
                        >
                          核对并撤销
                        </button>
                      </div>
                    ))
                  )
                ) : (
                  <>
                    <label className="flex cursor-pointer flex-wrap items-center justify-center gap-2 rounded-subtle bg-subtle p-5 text-optic hover:bg-optic/10">
                      {note ? <ScanLine size={18} /> : <FileUp size={18} />}
                      {note ? "选择成交截图，在本机识别" : "选择表格文件"}
                      <span className="text-ink2">
                        {note ? "仅识别图片中的文字" : "工作簿首张表、逗号或制表符分隔文本"}
                      </span>
                      <input
                        className="sr-only"
                        type="file"
                        aria-label={note ? "选择成交截图" : "选择表格文件"}
                        accept={note ? "image/png,image/jpeg,image/webp" : ".xlsx,.csv,.tsv,.txt"}
                        disabled={!!progress}
                        onChange={(e) => {
                          void load(e.target.files?.[0]);
                          e.target.value = "";
                        }}
                      />
                    </label>
                    {progress && (
                      <div role="status" className="text-center text-optic">
                        {progress}
                        <button
                          className="desk-button ml-2"
                          onClick={() => {
                            abort.current?.abort();
                            setProgress("");
                          }}
                        >
                          停止读取
                        </button>
                      </div>
                    )}
                    <label className={css.field}>
                      {note
                        ? "或每行描述一笔成交，写清日期、时间、代码、方向、单价和股数"
                        : "或粘贴含列名的成交明细，最多 200 笔"}
                      <textarea
                        rows={8}
                        maxLength={1000000}
                        value={text}
                        onChange={(e) => setText(e.target.value)}
                        disabled={!!progress}
                        placeholder={
                          note
                            ? "格式　年-月-日 时:分　股票代码　买入或卖出　数量股　成交价…　总费用…"
                            : "股票代码，成交日期，成交时间，方向，成交价，成交数量，总费用，成交编号"
                        }
                      />
                    </label>
                  </>
                )}
              </>
            )}
            {image && !check && <SourceImage file={image} />}
          </fieldset>
        </div>
        <div className="space-y-2 p-4 pt-2">
          {(stale || error) && (
            <p className="text-gold" role="alert">
              {stale ? "账本已变化，请返回重新预览。" : error}
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            {check || data ? (
              <button
                className={css.secondary}
                disabled={blocked}
                onClick={() => {
                  setError("");
                  if (check) setCheck(null);
                  else setData(null);
                  scroll.current?.scrollTo(0, 0);
                }}
              >
                {check ? (undo ? "返回记录" : "返回修改") : "返回原文"}
              </button>
            ) : (
              <Dialog.Close className={css.secondary} disabled={busy}>
                取消
              </Dialog.Close>
            )}
            {check ? (
              <button
                className={css.primary + " disabled:opacity-40"}
                disabled={blocked || stale || !check.result.receipt}
                onClick={() =>
                  void send({
                    ...check.body,
                    action: "commit",
                    confirmed: true,
                    receipt: check.result.receipt,
                  })
                }
              >
                {busy ? "处理中…" : undo ? "确认撤销本批" : "确认导入 " + check.result.count + " 笔"}
              </button>
            ) : (
              !undo && (
                <button
                  className={css.primary + " disabled:opacity-40"}
                  disabled={blocked || !text.trim()}
                  onClick={data ? verify : identify}
                >
                  {busy ? "正在核对…" : data ? "预览并对账" : "整理字段"}
                </button>
              )
            )}
          </div>
        </div>
      </Dialog.Content>
    </Dialog.Portal>
  );
}

function SourceImage({ file }: { file: File }) {
  const [url, setUrl] = useState("");
  useEffect(() => {
    if (!["image/png", "image/jpeg", "image/webp"].includes(file.type) || file.size > 6 * 1024 * 1024) return;
    const next = URL.createObjectURL(file);
    setUrl(next);
    return () => URL.revokeObjectURL(next);
  }, [file]);
  return url ? (
    <details>
      <summary className="cursor-pointer text-optic">查看本机原图</summary>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img alt="待核对的本机成交截图" className="mt-2 max-w-full" src={url} />
    </details>
  ) : null;
}
