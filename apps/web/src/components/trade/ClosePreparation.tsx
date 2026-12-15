"use client";

import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { useRef, useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import type { ApiPreparation, ApiPreparationItem } from "@pgc-ai/api-contract";
import { ArrowLeft, ArrowRight, Check, ChevronRight, ListChecks, RefreshCw, Search, X } from "lucide-react";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { request } from "@/lib/httpClient";
import { CloseComparison } from "./CloseComparison";
import { PlanDialog } from "./PlanDialog";
import { fromPreparation, matchPlans, type PreparationSeed } from "./planDraft";
import { planTime, type Terms } from "./planModel";
import type { Plan } from "./journal";
import css from "./ClosePreparation.module.css";

const label = { risk: "先查风险", plan: "核对计划", position: "查看持仓", idea: "观察机会" };
const kind = {
  holding: "持仓",
  fill: "成交",
  risk: "风险",
  alert: "提醒",
  plan: "计划",
  note: "研究",
  discovery: "线索",
  watch: "自选",
  close: "收盘",
};
type Draft = { initial: Terms; preparation: PreparationSeed; plan?: Plan };

function PreparationDetail({
  data,
  item,
  plans,
  open,
  refresh,
  back,
}: {
  data: ApiPreparation;
  item: ApiPreparationItem;
  plans: Plan[];
  open: (next: Draft) => void;
  refresh: () => void;
  back: () => void;
}) {
  const [id, setId] = useState("");
  const options = matchPlans(item, plans);
  const chosen = options.length === 1 ? options[0] : options.find((p) => p?.id === id);
  const ready = !!chosen || !options.length;
  const stale = options.some((p) => !p);
  const target = data.target;
  function draft() {
    if (!ready || !target || stale) return;
    open({
      initial: fromPreparation(item, target, chosen),
      preparation: {
        target,
        since: data.since,
        as_of: data.as_of,
        receipt: item.receipt,
        facts: item.facts,
        question: item.question,
        omitted: item.omitted,
      },
      plan: chosen,
    });
  }
  return (
    <section className={css.detail}>
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" aria-label="返回尾盘清单" className={css.back} onClick={back}>
          <ArrowLeft size={16} />
        </button>
        <h3 className="text-base font-semibold">{item.name}</h3>
        <span className="font-mono-num text-ink2">{item.symbol.slice(0, 6)}</span>
        <span className={"ml-auto " + (item.category === "risk" ? "text-gold" : "text-optic")}>
          {label[item.category]}
        </span>
      </div>
      <div className={css.facts + " desk-scroll"}>
        <CloseComparison
          day={data.close_day}
          historical={data.close_day !== data.expected}
          item={item}
          plan={chosen}
        />
        {item.facts
          .filter((f) => f.kind !== "close")
          .map((f, index) => (
            <div key={index} data-risk={!!f.risk}>
              <span>{kind[f.kind]}</span>
              <span className="font-mono-num">{f.text}</span>
              <time title={f.day ?? undefined}>{f.day ?? "日期待核"}</time>
            </div>
          ))}
        {item.omitted > 0 && (
          <p className="text-ink2">
            仅摘录前 {item.facts.length} 条，另有 {item.omitted} 条可回原记录查看。
          </p>
        )}
      </div>
      <div className={css.idea}>
        <p>{item.question}</p>
        {stale ? (
          <button className="text-gold" onClick={refresh}>
            原计划有变化，刷新清单
          </button>
        ) : options.length > 1 ? (
          <label>
            选用计划
            <PrecisionSelect
              variant="field"
              value={id}
              className="flex-1"
              onChange={setId}
              options={[
                ["", "请指定原计划"],
                ...options.flatMap((p, i) => p ? [[p.id, `${i + 1} · ${p.source} · ${p.goal.slice(0, 36)}`] as const] : []),
              ]}
            />
          </label>
        ) : chosen ? (
          <p>沿用{chosen.source}的条件和价位，核对后可改写。</p>
        ) : (
          <p>将整理为一份观察预案，可编辑或放弃。</p>
        )}
        {chosen?.book && chosen.book.terms.scenarios[chosen.book.terms.primary].conditions.length >= 6 && (
          <p className="text-gold">跟踪情景已有六条条件，请手动选取需调整的内容。</p>
        )}
        {target ? (
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span>
              <time>{target}</time> ·{" "}
              {item.links.some((l) => l.id === chosen?.id && l.prepared) ? "已存预案" : "待确认"}
            </span>
            <button className={css.next} onClick={draft} disabled={stale || !ready}>
              拟定次日预案 <ArrowRight size={15} />
            </button>
          </div>
        ) : (
          <p className="text-gold">交易日历待确认，暂不指定次日。</p>
        )}
      </div>
    </section>
  );
}

function Checklist({ owner, plans }: { owner: string; plans: Plan[] }) {
  const token = useAuthStore((s) => s.accessToken);
  const client = useQueryClient();
  const [selected, setSelected] = useState("");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [search, setSearch] = useState("");
  const cache = useRef<HTMLButtonElement | null>(null);
  const query = useQuery({
    queryKey: ["close-preparation", owner],
    queryFn: ({ signal }) => request<ApiPreparation>("/user/plans/preparation", { token, signal }),
    retry: false,
    staleTime: 30_000,
    refetchOnWindowFocus: false,
  });
  function refresh() {
    void client.invalidateQueries({ queryKey: ["trade-journal", owner] });
    void query.refetch();
  }
  const data = query.data;
  const key = search.trim().toLowerCase();
  const list =
    data?.items.filter((i) => (i.name + i.symbol + label[i.category]).toLowerCase().includes(key)) ?? [];
  const item = list.find((i) => i.symbol === selected) ?? list[0];
  const detail = !!selected && !!item;
  return (
    <Dialog.Portal>
      <Dialog.Overlay className="fixed inset-0 z-[110] bg-black/45" />
      <Dialog.Content
        className={css.dialog + " pgc-pop-in"}
        onOpenAutoFocus={(e) => {
          e.preventDefault();
          cache.current?.focus();
        }}
      >
        <header>
          <Dialog.Title className="flex items-center gap-2 text-[15px] font-semibold">
            <ListChecks size={18} className="text-optic" />
            尾盘检查
            {data && (
              <span className="font-mono-num text-xs font-normal text-ink2">{data.items.length} 只</span>
            )}
          </Dialog.Title>
          <button
            ref={cache}
            type="button"
            className="desk-button ml-auto"
            aria-label="刷新清单"
            disabled={query.isFetching}
            onClick={refresh}
          >
            <RefreshCw size={15} className={query.isFetching ? "animate-spin" : ""} />
          </button>
          <Dialog.Close className="desk-button" aria-label="关闭尾盘检查">
            <X size={16} />
          </Dialog.Close>
        </header>
        <Dialog.Description className="text-ink2">
          {data && (
            <>
              <time>{data.since}</time> 起的变化 · 截至 <time>{planTime(data.as_of)}</time>　
            </>
          )}
          实盘各组合、计划、线索及自选前 20 只
        </Dialog.Description>
        {data && (!data.expected || data.expected !== data.close_day) && (
          <p className="mt-1 text-gold">
            {data.expected ? (
              <>
                <time>{data.expected}</time> 收盘记录未齐，
              </>
            ) : (
              "交易日历待核 · "
            )}
            {data.close_day ? (
              <>
                沿用 <time>{data.close_day}</time> 仅供对照
              </>
            ) : (
              "收盘记录暂缺"
            )}
          </p>
        )}
        {query.isError && (
          <button role="alert" className="my-5 text-gold" onClick={refresh}>
            暂时无法更新，点击重试
          </button>
        )}
        {query.isPending ? (
          <p className="my-8 text-ink2" role="status">
            正在合并同一只股票的变化…
          </p>
        ) : data && !data.items.length ? (
          <p className="my-8 text-ink2">
            暂无个人事项。添加自选、跟踪研究或建立计划后可在这里核对，初始示例不计入清单。
          </p>
        ) : (
          data && (
            <div className={css.split} data-detail={detail}>
              <div className={css.rail}>
                <label>
                  <Search size={14} />
                  <input
                    type="search"
                    value={search}
                    onChange={(e) => {
                      setSearch(e.target.value);
                      setSelected("");
                    }}
                    placeholder="股票、代码或事项"
                    aria-label="筛选尾盘清单"
                  />
                </label>
                <div className="desk-scroll min-h-0 overflow-y-auto">
                  {!item && <p className="p-3 text-ink2">没有匹配的事项</p>}
                  {list.map((row) => (
                    <button
                      type="button"
                      key={row.symbol}
                      aria-pressed={item?.symbol === row.symbol}
                      onClick={() => setSelected(row.symbol)}
                    >
                      <span>
                        <b>{row.name}</b>
                        <span className="font-mono-num text-ink2">{row.symbol.slice(0, 6)}</span>
                      </span>
                      <span className={row.category === "risk" ? "text-gold" : ""}>
                        {label[row.category]}
                      </span>
                      {row.links.some((l) => l.prepared) ? (
                        <Check size={15} className="text-optic" aria-label="已存预案" />
                      ) : (
                        <ChevronRight size={14} />
                      )}
                    </button>
                  ))}
                </div>
              </div>
              {item && (
                <PreparationDetail
                  key={item.symbol}
                  data={data}
                  item={item}
                  plans={plans}
                  open={setDraft}
                  refresh={refresh}
                  back={() => setSelected("")}
                />
              )}
            </div>
          )
        )}
        <Dialog.Root
          open={!!draft}
          onOpenChange={(shown) => {
            if (!shown) setDraft(null);
          }}
        >
          {draft && <PlanDialog {...draft} symbol={draft.initial.symbol} close={() => setDraft(null)} />}
        </Dialog.Root>
      </Dialog.Content>
    </Dialog.Portal>
  );
}

export function ClosePreparation({ plans, priority }: { plans: Plan[]; priority?: boolean }) {
  const [show, setShow] = useState(false);
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  if (hidden || !owner) return null;
  return (
    <Dialog.Root open={show} onOpenChange={setShow}>
      <Dialog.Trigger className={css.trigger} data-priority={!!priority}>
        <ListChecks size={15} />
        尾盘检查
      </Dialog.Trigger>
      {show && <Checklist owner={owner} plans={plans} key={owner} />}
    </Dialog.Root>
  );
}
