"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { Play, Plus, RefreshCw } from "lucide-react";
import Link from "next/link";
import type { ApiAssessmentCatalog, ApiStartAssessment } from "@pgc-ai/api-contract";
import { active, describe, stamp, states } from "./model";
import { useEvaluation } from "./useEvaluation";
import { Comparison } from "./Comparison";
import { ExerciseView } from "./ExerciseView";
import css from "./style.module.css";

type Actions = ReturnType<typeof useEvaluation>["act"];
const newKey = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(16)), (n) => n.toString(16).padStart(2, "0")).join("");

function Authorize({
  act,
  change,
  label,
  children,
}: {
  act: Actions;
  change: string | ApiStartAssessment;
  label: string;
  children: React.ReactNode;
}) {
  const [open, setOpen] = useState(false);
  const cancel = typeof change === "string";
  return (
    <Dialog.Root
      open={open}
      onOpenChange={(v) => {
        if (!act.isPending) {
          act.reset();
          setOpen(v);
        }
      }}
    >
      <Dialog.Trigger className={cancel ? "desk-button" : css.main} disabled={act.isPending}>
        {!cancel && <Play size={13} />}
        {label}
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-[130] bg-black/50" />
        <Dialog.Content className="pgc-pop-in fixed left-1/2 top-1/2 z-[131] max-h-[92dvh] w-[min(420px,95vw)] -translate-x-1/2 -translate-y-1/2 space-y-4 overflow-y-auto rounded-[20px] bg-panel p-5 text-xs leading-6 text-ink1 shadow-2xl">
          <Dialog.Title className="text-sm font-semibold">
            {cancel ? "停止这次评测？" : "核对评测范围"}
          </Dialog.Title>
          <Dialog.Description asChild>
            <div>{children}</div>
          </Dialog.Description>
          {act.isError && (
            <p className="text-gold" role="alert">
              {act.error.message || "未能提交，请刷新后再试。"}
            </p>
          )}
          <div className="flex flex-wrap items-center justify-end gap-3">
            <Dialog.Close className="desk-button" disabled={act.isPending}>
              返回
            </Dialog.Close>
            <button
              className={css.main}
              disabled={act.isPending}
              onClick={() => act.mutate(change, { onSuccess: () => setOpen(false) })}
            >
              {act.isPending ? "正在提交…" : cancel ? "确认停止" : "确认开始评测"}
            </button>
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}

function NewAssessment({ data, act }: { data: ApiAssessmentCatalog; act: Actions }) {
  const [keys, setKeys] = useState(() => data.methods.slice(0, 2).map((m) => m.key));
  const [id] = useState(newKey);
  const methods = keys.map((key, i) => data.methods.find((m) => m.key === key) ?? data.methods[i]);
  const count = methods.filter((m) => m.mode === "platform").length * data.docket.cases.length;
  const issue = methods.some((m) => !m.available)
    ? "模型服务已变化，请重选。"
    : methods[0].version === methods[1].version
      ? "请选两个不同的方案。"
      : count && data.recent.some(active)
        ? "已有模型评测在进行，仍可运行本地规则。"
        : "";
  const body: ApiStartAssessment = {
    run_id: id,
    confirmed: true,
    max_calls: count,
    version: data.docket.version,
    methods: methods.map((m) => ({ key: m.key, version: m.version })),
  };
  return (
    <section className={css.summary}>
      {methods.map((m, i) => (
        <div key={i} className={css.pick}>
          <label>
            <b>方案{i === 0 ? "甲" : "乙"}</b>
            <PrecisionSelect
              variant="field"
              aria-label={i === 0 ? "方案甲" : "方案乙"}
              value={m.key}
              onChange={(nextValue) => setKeys(keys.map((v, j) => (j === i ? nextValue : v)))}
              options={data.methods.map((option) => ({
                value: option.key, label: describe(option), disabled: !option.available,
              }))}
            />
          </label>
          <p>{m.instruction}</p>
        </div>
      ))}
      <p>两种方案共用相同的公开材料和截止时间。核对依据只用于评分，评测不读取成员的笔记、提问或报告。</p>
      <p>
        {count
          ? "最多调用平台模型 " + count + " 次，费用按实际用量估算。"
          : "本地核验不调用模型，结果与模型研究分开计数。"}
      </p>
      {!data.methods.some((m) => m.mode === "platform" && m.available) && (
        <Link className="text-optic" href="/admin/ai-usage/models">
          管理平台模型服务 →
        </Link>
      )}
      <div className="mt-4">
        {issue ? (
          <span className="text-gold" role="alert">
            {issue}
          </span>
        ) : (
          <Authorize act={act} change={body} label="开始对照">
            {methods.map((m, i) => (
              <p key={m.key}>
                {i === 0 ? "甲" : "乙"}　{describe(m)}
              </p>
            ))}
            <p className="mt-2 text-ink2">
              {data.docket.title} · {data.docket.cases.length} 例 · {data.docket.version.slice(0, 10)}
            </p>
            <p>
              {count
                ? "将向平台配置的模型发送公开摘录和题目，最多 " +
                  count +
                  " 次，消耗平台预算。已发出的请求可能产生费用。"
                : "仅使用本地规则，不发送资料或消耗模型额度。"}
            </p>
            <p>两份结果将保存至评测记录。仅管理员可见。</p>
          </Authorize>
        )}
      </div>
    </section>
  );
}

export function Evaluations() {
  const { catalog, report, id, select, act } = useEvaluation();
  const data = catalog.data;
  const r = report.data;
  const refresh = () => {
    void catalog.refetch();
    if (id) void report.refetch();
  };
  return (
    <div className={css.shell}>
      <div className={css.row}>
        <div className={css.tools}>
          <button className="desk-button" onClick={() => select("")} aria-pressed={!id}>
            <Plus size={14} />
            新评测
          </button>
          <PrecisionSelect
            variant="compact"
            aria-label="评测记录"
            value={id}
            onChange={select}
            options={[
              ["", "选择历史评测"],
              ...(data?.recent ?? []).map((item) => ({
                value: item.run_id,
                label: `${stamp(item.submitted_at)} · ${item.methods.map((m) => m.name).join(" / ")} · ` +
                  states[item.state] + (item.failed ? " · " + item.failed + " 例未完成" : ""),
              })),
            ]}
          />
        </div>
        <div className={css.tools}>
          {r && active(r) && (
            <Authorize act={act} change={r.run_id} label="停止评测">
              将保留已返回的结果，其余案例记为未完成。已经发出的请求仍可能产生平台费用。
            </Authorize>
          )}
          <button
            className="desk-button"
            disabled={catalog.isFetching || report.isFetching}
            onClick={refresh}
          >
            <RefreshCw size={13} />
            刷新
          </button>
        </div>
      </div>
      {(catalog.isError || report.isError) && (
        <p className="text-gold" role="alert">
          评测读取失败，请刷新重试。已显示的内容保留上次结果。
        </p>
      )}
      {(catalog.isPending || (!!id && report.isPending)) && <p role="status">正在读取公开题库与版本记录…</p>}
      {data && !id && (
        <div className={css.pair}>
          <NewAssessment data={data} act={act} key={data.docket.version} />
          <ExerciseView packet={data.docket} />
        </div>
      )}
      {id && r && (
        <div className={css.pair}>
          <Comparison r={r} />
          <ExerciseView key={id} packet={r.docket} report={r} />
        </div>
      )}
    </div>
  );
}
