"use client";

import { useEffect, useRef, useState } from "react";
import * as Dialog from "@/components/shared/ControlledDialog";
import { Columns3, Download, Plus, Upload, X } from "lucide-react";
import type { ApiStressRequest, ApiStressResponse } from "@pgc-ai/api-contract";
import { fmtIvPct, fmtUsd } from "@/lib/usOptionsHelpers";
import { usApi } from "@/lib/usApi";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { pinCandidate, validateComparison, type ComparisonProps } from "./stressPlan";
import { stressStamp as signature, readStressFile } from "./stressFile";
import { StressEditor } from "./StressEditor";
import { StressMatrix } from "./StressMatrix";

type Inputs = ApiStressRequest;
const base =
  "inline-flex h-8 shrink-0 items-center justify-center gap-1 rounded-subtle px-2.5 font-medium disabled:opacity-45";
const muted = base + " bg-subtle text-ink2 hover:text-ink1";

function download(a: Inputs) {
  const file = new Blob([signature + JSON.stringify(a, null, 2)], { type: "application/octet-stream" });
  const url = URL.createObjectURL(file);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = "PGC-" + a.underlying + "-" + a.valuation_date + ".pgcstress";
  anchor.click();
  URL.revokeObjectURL(url);
}

function useComparison() {
  const [input, setInput] = useState<Inputs>();
  const [simulation, setSimulation] = useState<{ request: Inputs; report?: ApiStressResponse; error?: string }>();
  const invalid = input ? validateComparison(input) : "";
  const [retry, setRetry] = useState(0);
  useEffect(() => {
    if (!input || invalid) return;
    let alive = true;
    const id = window.setTimeout(
      () =>
        usApi
          .compareLab(input)
          .then((report) => {
            if (alive) setSimulation({ request: input, report });
          })
          .catch((e) => {
            if (alive)
              setSimulation({ request: input, error: e instanceof Error ? e.message : "复算未完成，请重新尝试" });
          }),
      200
    );
    return () => {
      alive = false;
      window.clearTimeout(id);
    };
  }, [input, invalid, retry]);
  return {
    input,
    change: setInput,
    retry: () => {
      setSimulation(undefined);
      setRetry((x) => x + 1);
    },
    error: invalid || (simulation?.request === input ? simulation?.error : null),
    report: simulation?.request === input ? simulation?.report : null,
  };
}

export function StressLab(props: ComparisonProps) {
  const toast = useTerminalStore((s) => s.pushToast);
  const [pinned, setPinned] = useState<Inputs>();
  const [original, setOriginal] = useState<Inputs>();
  const [importing, setImporting] = useState(false);
  const file = useRef<HTMLInputElement>(null);
  const { input, change, report, error, retry } = useComparison();
  const count = pinned?.candidates.length ?? 0;
  const enabled = props.valid && count < 4 && (!pinned || pinned.valuation_date === props.day);
  const prior = pinned?.valuation_date === props.day ? pinned : undefined;
  const [imported, setImported] = useState(false);
  const show = (next: Inputs, fromFile = false) => {
    setImported(fromFile);
    setOriginal(next);
    change(next);
  };
  const detached = !!input && (input.underlying !== props.symbol || input.valuation_date !== props.day);
  function pin() {
    if (!enabled) return;
    const next = pinCandidate(props, prior);
    const issue = validateComparison(next);
    if (issue) {
      toast({ title: issue, tone: "warn" });
      return;
    }
    const recent = next.candidates.at(-1);
    if (prior?.candidates.some((c) => JSON.stringify(c.legs) === JSON.stringify(recent?.legs))) {
      toast({ title: "相同组合已在比较中", tone: "info" });
      show(prior);
      return;
    }
    setPinned(next);
    toast({
      title: "已保留第 " + next.candidates.length + " 套组合",
      description: "可以更改沙盘组合后再加入，或直接打开压力测试。",
      tone: "success",
    });
  }
  async function load(f?: File) {
    if (!f) return;
    setImporting(true);
    try {
      if (f.size > 96_000) throw new Error();
      const inputs = readStressFile(await f.text());
      show(inputs, true);
    } catch {
      toast({ title: "无法读取复算文件", description: "请核对文件格式、合约及估值日期。", tone: "warn" });
    } finally {
      setImporting(false);
    }
  }
  return (
    <>
      <button
        type="button"
        disabled={!enabled || importing}
        className={muted}
        onClick={pin}
        title="记录当前合约及参数，最多比较四组"
      >
        <Plus size={14} />
        加入比较
      </button>
      <button
        type="button"
        disabled={(!props.valid && !pinned) || importing}
        className={base + " bg-optic/10 text-optic hover:bg-optic/20"}
        onClick={() => show(pinned ?? pinCandidate(props))}
      >
        <Columns3 size={14} />
        压力测试{count > 0 && <b className="font-mono-num">{count}</b>}
      </button>
      <input
        className="hidden"
        ref={file}
        type="file"
        accept=".pgcstress"
        aria-label="选择复算文件"
        onChange={(e) => {
          void load(e.target.files?.[0]);
          e.target.value = "";
        }}
      />
      <button
        type="button"
        disabled={importing}
        className={muted}
        title="打开复算文件"
        aria-label="打开复算文件"
        onClick={() => file.current?.click()}
      >
        <Upload size={14} />
      </button>
      <Dialog.Root
        open={!!input}
        onOpenChange={(v) => {
          if (!v) change(undefined);
        }}
      >
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-[75] bg-black/60 backdrop-blur-sm" />
          {input && original && (
            <Dialog.Content className="fixed left-1/2 top-1/2 z-[76] flex max-h-[92dvh] w-[96vw] max-w-[1260px] -translate-x-1/2 -translate-y-1/2 flex-col rounded-card bg-panel p-4 text-xs shadow-2xl md:p-5">
              <div className="mb-2 flex flex-wrap items-center justify-between gap-1">
                <Dialog.Title className="flex items-center gap-2 text-base font-semibold">
                  <Columns3 size={17} className="text-optic" /> {input.underlying} · 压力测试
                </Dialog.Title>
                <Dialog.Close aria-label="关闭压力测试" className={muted}>
                  <X size={16} />
                </Dialog.Close>
              </div>
              <Dialog.Description className="font-mono-num mb-3 text-ink2">
                估值日 {input.valuation_date} 美东 · {input.source_label} ·{" "}
                {input.spot !== original.spot ? "已改用假设价格" : "按同一标的价估值"}
                {imported && (
                  <span className="mt-1 block text-gold">
                    文件内的报价按假设复算，未与当前行情核验。
                    {detached ? "标的或估值日不同，单独查看。" : pinned ? "保留会替换原比较。" : ""}
                  </span>
                )}
              </Dialog.Description>
              <div className="grid min-h-0 flex-1 gap-5 overflow-auto overscroll-contain lg:grid-cols-[minmax(350px,0.88fr)_minmax(0,1.4fr)]">
                <div className="min-w-0">
                  <div className="mb-4 space-y-1">
                    {input.candidates.map((c, i) => (
                      <div className="flex items-start rounded-subtle bg-rail px-2 py-1.5" key={c.name}>
                        <details className="min-w-0 flex-1">
                          <summary className="cursor-pointer py-1">
                            <b>{c.name}</b>
                            <span className="ml-2 text-ink2">{c.legs.length} 腿</span>
                            {c.legs.some((l) => l.basis === "assumed") && (
                              <span className="ml-2 text-gold">含假设</span>
                            )}
                          </summary>
                          {c.legs.map((l, j) => (
                            <div key={j} className="font-mono-num my-1 break-all rounded-subtle bg-panel p-2">
                              <span className={l.side === "BUY" ? "text-up" : "text-down"}>
                                {l.side === "BUY" ? "买" : "卖"} {l.contracts}
                              </span>{" "}
                              {l.occ_symbol}
                              <div className="text-ink2">
                                {l.basis === "assumed" ? "输入假设" : "同源报价"} · {fmtUsd(l.entry_price)} ·
                                隐含波动率 {fmtIvPct(l.iv)}
                              </div>
                            </div>
                          ))}
                        </details>
                        {input.candidates.length > 1 && (
                          <button
                            className="grid size-7 place-items-center text-ink2"
                            aria-label={"移除方案 " + (i + 1)}
                            onClick={() =>
                              change({ ...input, candidates: input.candidates.filter((_, j) => j !== i) })
                            }
                          >
                            <X size={13} />
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                  <StressEditor input={input} onChange={change} original={original} />
                </div>
                {report ? (
                  <StressMatrix report={report} />
                ) : (
                  <div
                    role="status"
                    className="flex min-h-36 items-center justify-center gap-3 rounded-subtle bg-rail text-ink2"
                  >
                    {error || "正在计算，请确认所有输入已填完"}
                    {error && (
                      <button type="button" className={muted} onClick={retry}>
                        重算
                      </button>
                    )}
                  </div>
                )}
              </div>
              <div className="mt-3 flex flex-wrap items-center gap-1.5">
                {pinned && !imported && (
                  <button
                    type="button"
                    onClick={() => {
                      setPinned(undefined);
                      change(undefined);
                    }}
                    className="h-8 text-ink2 hover:text-up"
                  >
                    清空比较
                  </button>
                )}
                <span className="mr-auto text-ink2 max-md:hidden">
                  复算文件含全部输入，当前组合保持不变。
                </span>
                <button
                  type="button"
                  className={muted}
                  disabled={!report}
                  onClick={() => report && download(report.inputs)}
                >
                  <Download size={13} />
                  保存复算文件
                </button>
                <button
                  type="button"
                  disabled={!report && !detached}
                  className={base + " bg-optic font-bold text-[var(--control-ink)]"}
                  onClick={() => {
                    if (!detached && report) setPinned(report.inputs);
                    change(undefined);
                  }}
                >
                  {detached ? "返回沙盘" : imported && pinned ? "替换比较" : "保留比较"}
                </button>
              </div>
            </Dialog.Content>
          )}
        </Dialog.Portal>
      </Dialog.Root>
    </>
  );
}
