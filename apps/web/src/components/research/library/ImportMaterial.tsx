"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Clipboard, Files, FileText, ChartCandlestick, UploadCloud } from "lucide-react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { fail, lab } from "@/components/screener/studyModel";
import { checkTime } from "../notebookModel";
import { library, useWrite, type Draft, type Kind, type Material } from "./client";
import s from "./Library.module.css";

const options = [
  ["text", "本人文档", FileText],
  ["note", "研究笔记", Files],
  ["clip", "个人剪报", Clipboard],
  ["chart", "日线图表", ChartCandlestick],
] as const;

export function ImportMaterial({
  owner,
  done,
  cancel,
  previous,
  initial,
}: {
  owner: string;
  done: (m: Material) => void;
  cancel: () => void;
  previous?: Material;
  initial?: Draft;
}) {
  const active = useTerminalStore((state) => state.activeSymbol);
  const [kind, setKind] = useState<Kind>(initial?.kind ?? "text");
  const [title, setTitle] = useState(previous?.title ?? initial?.title ?? "");
  const [source, setSource] = useState(
    previous?.source.replace(/^本人摘录( · )?/, "") ?? initial?.source ?? ""
  );
  const [body, setBody] = useState(previous?.body ?? initial?.body ?? "");
  const [remark, setRemark] = useState("");
  const [stock, setStock] = useState(!!previous?.symbol || !!initial?.symbol);
  const [selection, setSelection] = useState("");
  const [page, setPage] = useState(0);
  const [day, setDay] = useState("");
  const [error, setError] = useState("");
  const [approved, setApproved] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const days = useQuery({
    queryKey: ["lab-days"],
    queryFn: ({ signal }) => lab.days(signal),
    enabled: kind === "chart",
  });
  const query = useQuery({
    queryKey: ["user", owner, "library", "import", kind, page],
    queryFn: ({ signal }) => library.listSources(kind, page * 30, signal),
    enabled: kind === "clip" || kind === "note",
  });
  const save = useWrite((d: Draft) => library.save(d, previous), done);
  async function open(item: File) {
    setError("");
    setApproved(false);
    if (!/\.(md|txt|csv|tsv)$/i.test(item.name) || item.size > 1024 * 1024)
      return setError("请选择 1 兆以内的纯文本文档。");
    try {
      const bytes = await item.arrayBuffer();
      let text;
      try {
        text = new TextDecoder("utf-8", { fatal: true }).decode(bytes);
      } catch {
        text = new TextDecoder("gb18030", { fatal: true }).decode(bytes);
      }
      if (!text.trim() || text.includes("\0") || text.length > 80000)
        return setError("正文为空、格式不正确或超过 8 万字，请先整理文档。");
      setBody(text.trim());
      setSource(item.name.slice(0, 260));
      setTitle(item.name.replace(/\.[^.]+$/, "").slice(0, 140));
    } catch {
      setError("无法读取，请粘贴有权使用的正文。");
    }
  }
  const symbol = previous?.symbol || initial?.symbol || active;
  const date = day || days.data?.[0] || "";
  const isLinked = kind === "note" || kind === "clip";
  const isText = kind === "text" || kind === "answer";
  const valid = title.trim() && (isLinked ? selection : kind === "chart" ? date && symbol : !!body.trim());
  return (
    <form
      onSubmit={(e) => {
        e.preventDefault();
        if (!valid || !approved || save.isPending) return;
        save.mutate({
          title,
          kind,
          source: isText ? source : "",
          source_id: kind === "chart" ? date : isLinked ? selection : "",
          symbol: kind === "chart" || (stock && isText) ? symbol : null,
          body: isLinked ? "" : isText ? body : remark,
        });
      }}
    >
      <div className={s.head}>
        <strong>{previous ? "修订第 " + previous.revision + " 版" : "收进资料库"}</strong>
        <button type="button" disabled={save.isPending} className="desk-button" onClick={cancel}>
          取消
        </button>
      </div>
      <fieldset
        className="mt-4 min-w-0 space-y-4"
        disabled={save.isPending}
        onChange={(e) => {
          if (
            !(e.target instanceof HTMLInputElement) ||
            e.target.type !== "checkbox" ||
            e.target.name !== "rights"
          )
            setApproved(false);
        }}
      >
        {!previous && !initial && (
          <div className="flex flex-wrap gap-1.5">
            {options.map(([k, label, Icon]) => (
              <button
                type="button"
                key={k}
                className="desk-button"
                aria-pressed={kind === k}
                onClick={() => {
                  setKind(k);
                  setSelection("");
                  setPage(0);
                  setError("");
                  setApproved(false);
                  setTitle("");
                }}
              >
                <Icon size={15} />
                {label}
              </button>
            ))}
          </div>
        )}
        {isLinked && (
          <>
            <div className="max-h-64 space-y-1 overflow-auto">
              {query.data?.map((item) => (
                <button
                  className={s.line}
                  type="button"
                  key={item.id}
                  aria-pressed={selection === item.id}
                  onClick={() => {
                    setSelection(item.id);
                    setTitle((item.title || "个人剪报").slice(0, 140));
                    setApproved(false);
                  }}
                >
                  <b>{item.title || "未命名剪报"}</b>
                  <span className="font-mono-num">
                    {item.symbol?.slice(0, 6)}　{checkTime(item.created_at)}
                  </span>
                </button>
              ))}
              {query.isError ? (
                <button type="button" className="desk-button" onClick={() => void query.refetch()}>
                  读取失败，重试
                </button>
              ) : (
                !query.data?.length && (
                  <p className="text-ink2">{query.isLoading ? "读取中…" : "本页没有可选资料"}</p>
                )
              )}
            </div>
            {(page > 0 || query.data?.length === 30) && (
              <div className={s.head}>
                <button
                  type="button"
                  disabled={!page}
                  className="desk-button"
                  onClick={() => setPage(page - 1)}
                >
                  上一页
                </button>
                <button
                  type="button"
                  disabled={query.data?.length !== 30}
                  className="desk-button"
                  onClick={() => setPage(page + 1)}
                >
                  下一页
                </button>
              </div>
            )}
          </>
        )}
        {kind === "chart" && (
          <label className={s.field}>
            当前股票 {symbol?.slice(0, 6)} · 截至收盘
            <PrecisionSelect
              variant="field"
              value={date}
              onChange={setDay}
              options={(days.data ?? []).map((d) => [d, d] as const)}
            />
            {!date && <span>暂无可用收盘行情</span>}
          </label>
        )}
        {isText && (
          <>
            <input
              className="hidden"
              type="file"
              ref={file}
              accept=".txt,.md,.csv,.tsv"
              aria-label="从设备选择文档"
              onChange={(e) => {
                const doc = e.target.files?.[0];
                if (doc) void open(doc);
                e.target.value = "";
              }}
            />
            <button
              type="button"
              onClick={() => file.current?.click()}
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault();
                const doc = e.dataTransfer.files[0];
                if (doc) void open(doc);
              }}
              className="grid w-full place-items-center gap-1 rounded-subtle bg-subtle px-3 py-5 text-ink2 hover:text-optic"
            >
              <UploadCloud size={24} className="mb-1 text-optic" />
              <b className="text-ink1">拖入或选取文本、笔记或表格文本</b>
              先在本机打开，确认后仅保存预览中的正文与来源
            </button>
            <label className={s.field}>
              来源
              <input
                value={source}
                maxLength={260}
                onChange={(e) => setSource(e.target.value)}
                placeholder="署名、出处、披露时间或文件名"
              />
            </label>
            {symbol && (
              <label className="flex items-center gap-2">
                <input type="checkbox" checked={stock} onChange={() => setStock(!stock)} />
                关联 <b className="font-mono-num">{symbol.slice(0, 6)}</b>
              </label>
            )}
          </>
        )}
        <label className={s.field}>
          资料标题
          <input
            required
            maxLength={140}
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            placeholder="便于日后检索的标题"
          />
        </label>
        {!isLinked && (
          <label className={s.field}>
            {isText ? "正文" : "图表备注（可选）"}
            <textarea
              required={isText}
              rows={isText ? 8 : 3}
              maxLength={80000}
              placeholder="可直接粘贴研究内容"
              value={isText ? body : remark}
              onChange={(e) => (isText ? setBody : setRemark)(e.target.value)}
            />
            <span className="text-right font-mono-num">{(isText ? body : remark).length} / 80000</span>
          </label>
        )}
        <label className="flex items-start gap-2 text-ink2">
          <input
            name="rights"
            className="mt-1"
            type="checkbox"
            checked={approved}
            onChange={(e) => setApproved(e.target.checked)}
          />
          已核对并有权使用，保存到本人资料库。
          {isLinked ? "保留当前副本，原记录后续修改不会同步。" : "选入研究任务前不会用作研究依据。"}
        </label>
        {(error || save.isError) && (
          <p role="alert" className="text-gold">
            {error || fail(save.error)}
          </p>
        )}
        <button className={s.primary} disabled={!valid || !approved}>
          {save.isPending ? "保存中…" : previous ? "确认保存新版本" : "确认收录"}
        </button>
      </fieldset>
    </form>
  );
}
