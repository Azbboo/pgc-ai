"use client";

import { useEffect, type ReactNode } from "react";
import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { FetchingBar } from "@/components/shared/FetchingBar";
import type { ApiSignalReview } from "@pgc-ai/api-contract";
import { CalendarSearch, RefreshCw } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { setFilters } from "@/components/theme/discoveryRoute";
import { SignalLedger } from "./SignalLedger";
import deck from "./SignalScorecard.module.css";
import { useSheetField } from "@/hooks/useSheetField";
import { useScrollPlace } from "@/hooks/useScrollPlace";
import { request } from "@/lib/httpClient";
import { fmtPct, safeNum } from "@/lib/formatters";
import { Measurement, Verdict } from "./SignalDetails";
import { SignalInspector, type SignalActions } from "./SignalInspector";
import { adjust, changeTone, defaults, goals, policy, signalURL, size, type Settings } from "./signalModel";
import css from "./SignalReview.module.css";

type Change = (patch: Partial<Settings>) => void;
type Props = SignalActions & { day: string; selectDay: (iso: string) => void };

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
    <div role="group" aria-label="按策略筛选" className={css.sources}>
      <button aria-pressed={!active} onClick={() => change({ strategy: "" })}>
        全部策略<small>合并同股</small>
      </button>
      {active && !list.some((row) => row.key === active) && <p>当日缺少对应策略</p>}
      {list.map((row) => {
        const badge = policy(row);
        return (
          <button key={row.key} aria-pressed={active === row.key} onClick={() => change({ strategy: row.key })}>
            <span>
              {row.name}
              {(badge || row.version) && <small>{row.version} {badge}</small>}
            </span>
            <b>{row.count}</b>
          </button>
        );
      })}
    </div>
  );
}

function SignalTable({ data, change, url, offset, ...actions }: SignalActions & {
  data: ApiSignalReview; change: Change; url: string; offset: number;
}) {
  const { element } = useScrollPlace<HTMLDivElement>(url);
  const [symbol, select] = useSheetField("review/signals/selection/" + data.day, "");
  const rows = data.rows ?? [];
  const total = data.total ?? rows.length;
  const current = rows.find((r) => r.symbol === symbol) ?? rows[0];
  const maxAbs = Math.max(5, ...rows.map((row) => Math.abs(safeNum(row.change_pct))));
  useEffect(() => {
    if (current && current.symbol !== symbol) select(current.symbol);
  }, [current, symbol, select]);
  return (
    <>
      <div className={css.table}>
        <div ref={element} className={css.scroll} role="group" aria-label="信号明细">
          <div className={css.columns}>
            <span>股票 / 代码</span><span>来源策略</span><span>核验结论</span><span>区间涨跌</span>
          </div>
          {rows.map((row, index) => {
            const active = row.symbol === current.symbol;
            const sources = row.sources.join(" · ") || "同周期对照";
            const value = safeNum(row.change_pct);
            return (
              <button key={row.symbol} className={css.stock}
                aria-current={active ? "true" : undefined} tabIndex={active ? 0 : -1}
                onClick={() => select(row.symbol)}
                onKeyDown={(event) => {
                  if (event.key !== "ArrowDown" && event.key !== "ArrowUp") return;
                  event.preventDefault();
                  const next = index + (event.key === "ArrowDown" ? 1 : -1);
                  if (!rows[next]) return;
                  select(rows[next].symbol);
                  const target = element.current?.querySelectorAll("button")[next];
                  target?.focus({ preventScroll: true });
                  target?.scrollIntoView({ block: "nearest" });
                }}>
                <span className={css.label}>
                  <strong title={row.name}>{row.name}</strong><b>{row.symbol.split(".")[0]}</b>
                </span>
                <span className="truncate text-ink2" title={sources}>{sources}</span>
                <Verdict verdict={row.verdict} />
                <span className={css.change}>
                  <span className={css.track} aria-hidden>
                    <i style={{ width: (Math.abs(value) / maxAbs) * 100 + "%",
                      background: value > 0 ? "var(--up)" : "var(--down)" }} />
                  </span>
                  <b className={changeTone(value)}>{row.change_pct == null ? "—" : fmtPct(row.change_pct)}</b>
                </span>
              </button>
            );
          })}
          {!current && (
            <p className={css.empty}>
              {!total && data.group === "selected" && data.band == null
                ? "已核对原始留档，当日没有符合条件的信号。"
                : "这一组暂时没有记录。"}
              {(offset > 0 || data.group !== "selected" || data.band != null) && (
                <button className="desk-button !text-optic" onClick={() => change({ group: "selected" })}>
                  返回全部入选
                </button>
              )}
            </p>
          )}
        </div>
        {(offset > 0 || total > 0) && (
          <nav className={css.pages} aria-label="信号翻页">
            <button disabled={!offset} onClick={() => change({ offset: Math.max(0, offset - size) })}>上一页</button>
            <b>{current ? (offset + 1) + "–" + (offset + rows.length) : "—"} / {total}</b>
            <button disabled={offset + size >= total} onClick={() => change({ offset: offset + size })}>下一页</button>
          </nav>
        )}
      </div>
      {current && <SignalInspector key={current.symbol} data={data} row={current} {...actions} />}
    </>
  );
}

export function SignalReview(props: Props) {
  const params = useSearchParams();
  const explicit = params.get("source");
  const strict = explicit === "archive" || (explicit !== "ledger" &&
    (params.get("mode") === "due" || !!params.get("strategy")));
  const switcher = (
    <div className={deck.switcher} role="group" aria-label="信号来源">
      <button aria-pressed={!strict} onClick={() => setFilters({ source: "ledger" })}>策略兑现账单</button>
      <button aria-pressed={strict} onClick={() => setFilters({ source: "archive" })}>原始收盘留档</button>
    </div>
  );
  return strict
    ? <CloseArchive {...props} switcher={switcher} />
    : <SignalLedger {...props} switcher={switcher} />;
}

function CloseArchive({ day, selectDay, switcher, ...actions }: Props & { switcher: ReactNode }) {
  const params = useSearchParams();
  const source = params.get("strategy") ?? "";
  const initial: Settings = {
    ...defaults,
    horizon: params.get("horizon") === "10" ? 10 : 1,
    strategy: /^[a-z0-9_]{1,64}$/.test(source) ? source : "",
  };
  const scope = ["review", "signals", initial.horizon, initial.strategy, params.get("day"), params.get("mode")].join("/");
  const [preferences, remember] = useSheetField<Settings>(scope, initial);
  const [page, go] = useSheetField(scope + "/offset", { day: "", offset: 0 });
  const settings = { ...preferences, offset: page.day === day ? page.offset : 0 };
  const { mode, horizon, target, offset, strategy } = settings;
  const change: Change = (patch) => {
    const next = adjust(settings, patch);
    remember({ ...next, offset: 0 });
    go({ day, offset: next.offset });
  };
  const url = signalURL(day, settings);
  const query = useQuery({
    queryKey: ["strategy-review", url],
    placeholderData: keepPreviousData,
    enabled: !!day,
    queryFn: ({ signal }) => request<ApiSignalReview>(url, { signal }),
    retry: 1,
    staleTime: 30_000,
    gcTime: 120_000,
  });
  const data = day && (query.isPlaceholderData || query.data?.day === day) ? query.data : undefined;
  const valid = data?.state === "ready" || data?.state === "gap";
  const due = mode === "due";
  const other = data?.strategies?.length || strategy;
  return (
    <section className={"relative " + css.workspace} aria-label="信号复盘">
      <FetchingBar active={query.isFetching} />
      <div className={"panel-card flex-wrap " + css.toolbar}>
        {switcher}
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
          <div role="group" aria-label="达标条件">
            {(Object.keys(goals) as Settings["target"][]).map((key) => (
              <button key={key} aria-pressed={target === key} onClick={() => change({ target: key })}>
                {goals[key]}
              </button>
            ))}
          </div>
        )}
        <span className="ml-auto flex items-center gap-1">
          {day && !query.isPlaceholderData && <Link className="text-optic hover:underline" href={"/screener?day=" + (data?.signal_day ?? day)}>查看当天筛选 →</Link>}
          <button className="desk-button" aria-label="刷新信号留档" title="刷新信号留档"
            disabled={query.isFetching || !day} onClick={() => void query.refetch()}>
            <RefreshCw size={14} className={query.isFetching ? "motion-safe:animate-spin" : ""} />
          </button>
        </span>
      </div>
      {!day ? (
        <p className={css.empty}>请先选择有效的交易日。</p>
      ) : !data && query.isPending && (
        <p role="status" className={css.empty}>正在核对当日留档…</p>
      )}
      {query.isError && (
        <p role="alert" className={css.warning}>
          {data ? "更新失败，保留上次核对的结果。" : "信号留档暂时无法读取。"}
          <button className="desk-button" onClick={() => void query.refetch()}>重试</button>
        </p>
      )}
      {data && valid && (
        <Measurement data={data} choose={(group) => change({ group })} band={(band) => change({ band })} />
      )}
      {data?.state === "gap" && (
        <p role="status" className={css.warning}>
          缺少 <time>{data.gap_days?.join("、")}</time> 的有效留档，保留原入选名单。
        </p>
      )}
      {data && (
        <div inert={query.isPlaceholderData} className={"panel-card " + css.desk} data-multiple={Boolean(other)}>
          <Sources data={data} active={strategy} change={change} />
          {valid
            ? <SignalTable data={data} change={change} offset={offset} url={url} {...actions} />
            : <Message data={data} change={change} selectDay={selectDay} />}
        </div>
      )}
    </section>
  );
}
