"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { useMemo, useState } from "react";
import { useSheetField } from "@/hooks/useSheetField";
import { useScrollPlace } from "@/hooks/useScrollPlace";
import * as Dialog from "@/components/shared/ControlledDialog";
import { ArrowLeft, ArrowUpRight } from "lucide-react";
import type { ApiUsFlowEventItem as Event } from "@pgc-ai/api-contract";
import { fmtIntCount, fmtUsd } from "@/lib/usOptionsHelpers";
import { FLOW_TAG_LABELS } from "@/lib/usLabHelpers";
import { easternStamp, flowEvidence } from "./usSession";
import { FlowEvidence } from "./FlowEvidence";
import { direction, groupFlows, groupingNames, type Grouping } from "./flowGroups";

const classes =
  "h-8 shrink-0 rounded-subtle px-2.5 text-ink2 hover:text-ink1 aria-pressed:bg-subtle aria-pressed:text-optic";
const options = ["全部来源", "快照估算", "逐笔汇总", "来源待核"] as const;

export function FlowBoard({ rows, today, scope }: { rows: Event[]; today: string; scope: string }) {
  const [origin, source] = useSheetField<string>("us/flow/origin", "全部来源");
  const [by, group] = useSheetField<Grouping | null>("us/flow/group", null);
  const [key, drill] = useSheetField("us/flow/key", "");
  const [id, inspect] = useSheetField("us/flow/id", "");
  const [mobile, setMobile] = useState(false);
  const events = useMemo(
    () =>
      rows
        .filter((e) => origin === "全部来源" || origin === flowEvidence(e))
        .sort((a, b) => Date.parse(b.ts) - Date.parse(a.ts)),
    [rows, origin]
  );
  const groups = useMemo(() => groupFlows(events, by ?? "underlying"), [events, by]);
  const current = by && key ? groups.find((g) => g.key === key) : null;
  const list = current?.rows ?? events;
  const selected = list.find((e) => e.event_id === id);
  const { element } = useScrollPlace<HTMLElement>(["us", "flow", by, origin, current?.key, scope].join("/"));
  const maximum = groups[0]?.premium ?? 0;
  const evidence = selected ? (
    <FlowEvidence
      event={selected}
      today={today}
      close={() => {
        inspect("");
        setMobile(false);
      }}
    />
  ) : null;
  return (
    <div className="flex h-full min-h-0 flex-col gap-1">
      <div className="flex shrink-0 flex-wrap items-center gap-2 rounded-subtle border border-hairline bg-panel px-2.5 py-1.5">
        <div className="flex items-center rounded-subtle border border-hairline bg-rail p-0.5" role="group" aria-label="异动聚合">
          <button
            type="button"
            className={classes}
            aria-pressed={!by}
            onClick={() => {
              group(null);
              drill("");
            }}
          >
            事件
          </button>
          {(Object.keys(groupingNames) as Grouping[]).map((k) => (
            <button
              type="button"
              key={k}
              className={classes}
              aria-pressed={k === by}
              onClick={() => {
                group(k);
                inspect("");
                drill("");
              }}
            >
              按{groupingNames[k]}
            </button>
          ))}
        </div>
        <PrecisionSelect
          variant="compact"
          aria-label="异动来源"
          value={origin}
          size="md"
          onChange={(nextValue) => {
            source(nextValue);
            drill("");
            inspect("");
          }}
          options={options.map((o) => [o, o] as const)}
        />
        <span className="ml-auto text-[11px] text-ink2">按美东日及来源分组 · 筛选内 {events.length} 条</span>
      </div>
      <div className="flex min-h-0 flex-1 gap-1">
        <section
          ref={element}
          className="min-h-0 min-w-0 flex-1 overflow-auto rounded-subtle border border-hairline bg-panel p-2"
        >
          {!events.length ? (
            <div className="grid h-full place-content-center gap-3 text-center text-ink2">
              当前范围没有{origin}记录
              <button type="button" className="text-optic" onClick={() => source("全部来源")}>
                查看全部来源
              </button>
            </div>
          ) : by && !current ? (
            <div className="space-y-1">
              <div className="mb-2 flex flex-wrap justify-between gap-2 px-2.5 py-1 text-[11px] text-ink2">
                <span>按名义权利金排序 · 点击查看事件</span>
                <span>
                  <span className="text-up">看涨合约</span> / <span className="text-down">看跌合约</span> 金额
                </span>
              </div>
              {groups.map((g) => (
                <button
                  key={g.key}
                  type="button"
                  onClick={() => {
                    drill(g.key);
                    inspect("");
                  }}
                  className="grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-x-4 gap-y-2 border-b border-hairline px-2.5 py-2 text-left odd:bg-rail/65 hover:bg-subtle sm:grid-cols-[minmax(190px,1fr)_minmax(100px,2fr)_auto]"
                >
                  <span>
                    <b className="font-mono-num block break-all text-sm">{g.label}</b>
                    <span className="font-mono-num text-ink2">
                      {g.day} · {g.origin}
                    </span>
                  </span>
                  <span className="order-last col-span-2 h-2 overflow-hidden rounded-subtle bg-app sm:order-none sm:col-span-1">
                    <span
                      className="flex h-full overflow-hidden rounded-subtle bg-down/75"
                      style={{ width: (maximum > 0 ? (100 * g.premium) / maximum : 0) + "%" }}
                    >
                      <span
                        className="bg-up/80"
                        style={{ width: (g.premium > 0 ? (100 * g.calls) / g.premium : 0) + "%" }}
                      />
                    </span>
                  </span>
                  <span className="font-mono-num min-w-28 text-right">
                    <b className="block text-sm text-gold">{fmtUsd(g.premium, 0)}</b>
                    {g.rows.length} 条 · {fmtIntCount(g.count)} 张
                  </span>
                </button>
              ))}
            </div>
          ) : (
            <>
              {current && (
                <button
                  className="flex items-center gap-1.5 px-2 py-2 text-optic"
                  onClick={() => {
                    inspect("");
                    drill("");
                  }}
                >
                  <ArrowLeft size={14} />
                  {current.label} · 返回聚合
                </button>
              )}
              <div className="mb-1 flex flex-wrap justify-between gap-1 px-2.5 py-1 text-[11px] text-ink2">
                <span>美东时间 · 由近及远</span>
                <span>名义权利金（美元） · 点击核对证据</span>
              </div>
              {list.map((e) => (
                <button
                  key={e.event_id}
                  type="button"
                  data-flow-row=""
                  aria-label={"查看证据 " + e.occ_symbol + " " + e.ts}
                  aria-pressed={e.event_id === id}
                  onClick={() => {
                    inspect(e.event_id);
                    setMobile(!window.matchMedia("(min-width: 1024px)").matches);
                  }}
                  className="group grid w-full grid-cols-[minmax(0,1fr)_auto] items-center gap-x-2 gap-y-1 border-b border-hairline px-2.5 py-2 text-left even:bg-rail/55 hover:bg-subtle aria-pressed:!bg-optic/10 sm:grid-cols-[minmax(125px,1fr)_minmax(120px,1fr)_auto]"
                >
                  <span className="font-mono-num">
                    <b className="mr-1.5 text-sm">{e.underlying}</b>
                    <span className={e.option_type === "call" ? "text-up" : "text-down"}>
                      {e.strike} {e.option_type === "call" ? "Call" : "Put"}
                    </span>
                    <span className="mt-0.5 block text-ink2">
                      {e.expiration} · 当时剩 {e.dte} 天
                    </span>
                  </span>
                  <span className="order-last col-span-2 flex flex-wrap items-center gap-x-2 sm:order-none sm:col-span-1 sm:block">
                    <span className="font-mono-num text-ink2">{easternStamp(e.ts) || "时间待核"}</span>
                    <span className="mt-0.5 text-[11px] sm:block">
                      {flowEvidence(e)} · {direction(e)}
                    </span>
                  </span>
                  <span className="font-mono-num text-right">
                    <b className="text-[13px] text-gold">{fmtUsd(e.notional_usd, 0)}</b>
                    <ArrowUpRight className="ml-1 inline text-ink2 group-hover:text-optic" size={13} />
                    <span className="mt-0.5 block text-[11px] text-ink2">
                      {FLOW_TAG_LABELS[e.flow_tag] || "类型待核"} · {fmtIntCount(e.size)} 张
                    </span>
                  </span>
                </button>
              ))}
            </>
          )}
        </section>
        {evidence && !mobile && (
          <aside className="hidden w-[330px] min-w-0 overflow-hidden rounded-subtle border border-hairline bg-panel lg:block">
            {evidence}
          </aside>
        )}
      </div>
      <Dialog.Root
        open={mobile && !!selected}
        onOpenChange={(v) => {
          setMobile(v);
          if (!v) inspect("");
        }}
      >
        <Dialog.Portal>
          <Dialog.Overlay className="fixed inset-0 z-[70] bg-black/55 backdrop-blur-sm" />
          <Dialog.Content
            aria-describedby={undefined}
            className="fixed inset-x-0 bottom-0 z-[71] mx-auto h-[86dvh] max-w-md rounded-t-card border-t border-line-strong bg-panel pb-[env(safe-area-inset-bottom)]"
          >
            <Dialog.Title className="sr-only">核对异动证据</Dialog.Title>
            {evidence}
          </Dialog.Content>
        </Dialog.Portal>
      </Dialog.Root>
    </div>
  );
}
