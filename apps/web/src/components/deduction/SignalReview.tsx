"use client";

import { useQuery } from "@tanstack/react-query";
import type { ApiSignalReview } from "@pgc-ai/api-contract";
import { CalendarSearch, ChevronLeft, ChevronRight, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useSheetField } from "@/hooks/useSheetField";
import { useScrollPlace } from "@/hooks/useScrollPlace";
import { request } from "@/lib/httpClient";
import { Measurement, SignalLine } from "./SignalDetails";
import { adjust, defaults, goals, policy, signalURL, size, type Settings } from "./signalModel";
import css from "./SignalReview.module.css";

type Change = (patch: Partial<Settings>) => void;
type Props = { day: string; selectDay: (iso: string) => void };

function Message({
  data,
  change,
  selectDay,
}: {
  data: ApiSignalReview;
  change: Change;
  selectDay: Props["selectDay"];
}) {
  const reason = {
    calendar: "缺少这一段的交易日历",
    rest: "所选日期为休市日",
    pending: "尚未完成当天的收盘核对",
    absent: (data.signal_day ?? data.day) + " 没有可核验的信号留档",
    inactive: "这一天没有对应的生效策略",
    blocked: "当时处于阶段保护或阶段待核",
    ready: "",
    gap: "",
  }[data.state];
  return (
    <div className={css.empty} role="status">
      <CalendarSearch size={26} />
      <strong>{reason}</strong>
      <p>只核对当时留存的名单。后来的筛选结果不会填入原档。</p>
      <div className={css.links}>
        {data.mode === "due" && <button onClick={() => change({ mode: "new" })}>查看当日入选</button>}
        {data.prior && (
          <button
            onClick={() => {
              selectDay(data.prior!);
              change({ mode: "new" });
            }}
          >
            上次留档 <time>{data.prior}</time>
          </button>
        )}
        {data.state !== "calendar" && data.state !== "rest" && (
          <Link href={"/screener?day=" + data.day}>查看当日筛选</Link>
        )}
      </div>
    </div>
  );
}

function Sources({ data, active, change }: { data: ApiSignalReview; active: string; change: Change }) {
  const list = data.strategies ?? [];
  if (!list.length && !active) return null;
  return (
    <>
      <div role="group" aria-label="按策略筛选" className={css.sources}>
        <button aria-pressed={!active} onClick={() => change({ strategy: "" })}>
          全部策略<span>合并同股</span>
        </button>
        {list.map((row) => {
          const badge = policy(row);
          return (
            <button
              key={row.key}
              aria-pressed={active === row.key}
              onClick={() => change({ strategy: row.key })}
            >
              <span>
                {row.name}
                {(badge || row.version) && (
                  <small>
                    {row.version} {badge}
                  </small>
                )}
              </span>
              <b>{row.count}</b>
            </button>
          );
        })}
      </div>
      <select
        className={css.phone}
        aria-label="选择核验策略"
        value={active}
        onChange={(e) => change({ strategy: e.target.value })}
      >
        <option value="">全部策略 · 合并同股</option>
        {active && !list.some((row) => row.key === active) && (
          <option value={active}>当日缺少对应策略</option>
        )}
        {list.map((row) => (
          <option key={row.key} value={row.key}>
            {row.name} {row.version} · {row.count} 只 {policy(row)}
          </option>
        ))}
      </select>
    </>
  );
}

export function SignalReview({ day, selectDay }: Props) {
  const params = useSearchParams();
  const source = params.get("strategy") ?? "";
  const initial: Settings = {
    ...defaults,
    horizon: params.get("horizon") === "10" ? 10 : 1,
    strategy: /^[a-z0-9_]{1,64}$/.test(source) ? source : "",
  };
  const scope = ["review", "signals", initial.horizon, initial.strategy, params.get("day")].join("/");
  const [preferences, remember] = useSheetField<Settings>(scope, initial);
  const [page, go] = useSheetField(scope + "/offset", { day: "", offset: 0 });
  const settings = { ...preferences, offset: page.day === day ? page.offset : 0 };
  const { mode, horizon, target, group, offset, strategy } = settings;
  const change: Change = (patch) => {
    const next = adjust(settings, patch);
    remember({ ...next, offset: 0 });
    go({ day, offset: next.offset });
  };
  const url = signalURL(day, settings);
  const { element } = useScrollPlace<HTMLDivElement>(url);
  const [expanded, open] = useSheetField("review/signals/open/" + url, "");
  const query = useQuery({
    queryKey: ["strategy-review", url],
    enabled: !!day,
    queryFn: ({ signal }) => request<ApiSignalReview>(url, { signal }),
    retry: 1,
    staleTime: 30_000,
    gcTime: 120_000,
  });
  const data = query.data?.day === day ? query.data : undefined;
  const rows = data?.rows ?? [];
  const valid = data?.state === "ready" || data?.state === "gap";
  const due = mode === "due";
  const total = data?.total ?? 0;
  const other = data?.strategies?.length || strategy;
  return (
    <section className={css.workspace} aria-label="信号复盘">
      <div className={css.toolbar}>
        <div role="group" aria-label="信号时间">
          <button aria-pressed={due} onClick={() => change({ mode: "due" })}>
            到期核验
          </button>
          <button aria-pressed={!due} onClick={() => change({ mode: "new" })}>
            当日入选
          </button>
        </div>
        <div role="group" aria-label="信号周期">
          <button aria-pressed={horizon === 1} onClick={() => change({ horizon: 1 })}>
            短线 · 次日
          </button>
          <button aria-pressed={horizon === 10} onClick={() => change({ horizon: 10 })}>
            趋势 · 10 日
          </button>
        </div>
        {due && (
          <label>
            达标条件
            <select value={target} onChange={(e) => change({ target: e.target.value as Settings["target"] })}>
              {Object.entries(goals).map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
          </label>
        )}
        <button
          className="desk-button ml-auto"
          aria-label="刷新信号留档"
          disabled={query.isFetching || !day}
          onClick={() => void query.refetch()}
        >
          <RefreshCw size={14} className={query.isFetching ? "animate-spin" : ""} />
        </button>
      </div>
      <div className={css.columns} data-multiple={Boolean(data && other)}>
        {data && <Sources data={data} active={strategy} change={change} />}
        <div ref={element} className={css.scroll}>
          {!day ? (
            <p className={css.empty}>请先选择有效的交易日。</p>
          ) : !data && query.isPending ? (
            <p role="status" className={css.empty}>
              正在核对当日留档…
            </p>
          ) : null}
          {query.isError && (
            <p role="alert" className={css.warning}>
              {data ? "更新失败，保留上次核对的结果。" : "信号留档暂时无法读取。"}
              <button className="desk-button" onClick={() => void query.refetch()}>
                重试
              </button>
            </p>
          )}
          {data && !valid && <Message data={data} change={change} selectDay={selectDay} />}
          {data && valid && (
            <>
              <Measurement
                data={data}
                choose={(group) => change({ group })}
                band={(band) => change({ band })}
              />
              {data.state === "gap" && (
                <p role="status" className={css.warning}>
                  缺少 <time>{data.gap_days?.join("、")}</time> 的有效留档，保留原入选名单。
                </p>
              )}
              <div className={css.list} data-preview-day={data.signal_day}>
                {rows.map((row) => (
                  <SignalLine
                    key={row.symbol}
                    row={row}
                    day={data.signal_day ?? day}
                    until={day}
                    open={expanded === row.symbol}
                    toggle={() => open(expanded === row.symbol ? "" : row.symbol)}
                  />
                ))}
              </div>
              {!rows.length && (
                <p className={css.empty}>
                  {!total && group === "selected" && data.band == null
                    ? "已核对原始留档，当日没有符合条件的信号。"
                    : "这一组暂时没有记录。"}
                  {(offset > 0 || group !== "selected") && (
                    <button className="desk-button !text-optic" onClick={() => change({ group: "selected" })}>
                      返回全部入选
                    </button>
                  )}
                </p>
              )}
              {(offset > 0 || total > size) && (
                <div className={css.pages}>
                  <button
                    aria-label="上一页信号"
                    disabled={!offset}
                    onClick={() => change({ offset: Math.max(0, offset - size) })}
                  >
                    <ChevronLeft size={16} />
                  </button>
                  {rows.length > 0 && (
                    <b>
                      {offset + 1} – {offset + rows.length} / {total}
                    </b>
                  )}
                  <button
                    aria-label="下一页信号"
                    disabled={offset + size >= total}
                    onClick={() => change({ offset: offset + size })}
                  >
                    <ChevronRight size={16} />
                  </button>
                </div>
              )}
            </>
          )}
        </div>
      </div>
    </section>
  );
}
