"use client";

import type {
  ApiMarketStyle,
  ApiMarketStylePoint as Point,
  ApiStyleGroup as Group,
} from "@pgc-ai/api-contract";
import { useState } from "react";
import * as Dialog from "@radix-ui/react-dialog";
import { useQuery } from "@tanstack/react-query";
import { scaleLinear } from "d3";
import { ArrowUpRight, ChartSpline, ChevronRight, RefreshCw, X } from "lucide-react";
import Link from "next/link";
import { request } from "@/lib/httpClient";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { formatTime } from "./decisionFacts";
import { setFilters } from "./discoveryRoute";
import { tone } from "./themeDiscovery";
import { activityMessage, byActivity, byCap, proportion, readings } from "./styleModel";
import { StyleHistory } from "./StyleHistory";
import css from "./StyleDrawer.module.css";

const note = {
  ready: "当日缺少收盘记录，曲线在这里断开。",
  missing: "所选交易日缺少收盘记录。",
  pending: "收盘资料尚未齐全，完成核对后再查看。",
  closed: "所选日期休市。",
  unknown: "交易日历待确认。",
};

function Breadth({ data }: { data: Point }) {
  const { broad, trend, today, trendText, crossed } = readings(data);
  const count = (value: number | null) => (value == null ? "待补" : value + " 家");
  return (
    <>
      <p className={css.conclusion}>
        {crossed && <span>短线与趋势分歧</span>}
        {today}，{trendText}。
      </p>
      <div className={css.breadth}>
        <div>
          <label>红盘占比</label>
          <strong>{fmtPct(broad, 1, false)}</strong>
          <small>
            {data.advancing} / {data.size} 只
          </small>
        </div>
        <div>
          <label>站上 20 日线</label>
          <strong>{trend == null ? "待补" : fmtPct(trend, 1, false)}</strong>
          <small>
            {data.above} / {data.tested} 只
          </small>
        </div>
      </div>
      <p className={css.limits}>
        <span>
          涨停 <b className="text-up">{count(data.limit_up)}</b>
        </span>
        <span>
          跌停 <b className="text-down">{count(data.limit_down)}</b>
        </span>
        <span>
          最高连板 <b>{data.boards == null ? "待补" : data.boards === 0 ? "无" : data.boards + " 板"}</b>
        </span>
      </p>
    </>
  );
}

function FlowMix({ data }: { data: Point }) {
  const [capital, setCapital] = useState(false);
  const [focus, setFocus] = useState<Group["side"]>("high");
  const { groups, eligible } = capital ? data.capitalization : data.turnover;
  const names = capital ? byCap : byActivity;
  const active = groups.find((g) => g.side === focus && g.size) ?? groups[0];
  const bar = scaleLinear().domain([0, 100]).range([0, 100]).clamp(true);
  return (
    <section aria-label="成交与资金偏好" className={css.mixture}>
      <div className={css.tools}>
        <div className={css.switch} role="group" aria-label="资金风格分组">
          <button aria-pressed={!capital} onClick={() => setCapital(false)}>
            成交活跃度
          </button>
          <button aria-pressed={capital} onClick={() => setCapital(true)}>
            流通市值
          </button>
        </div>
        <small className="font-mono-num">
          {eligible} / {data.size} 只可比
        </small>
      </div>
      {!active ? (
        <p className={css.empty}>
          {eligible < 3
            ? capital
              ? "缺少前一日流通市值，暂时无法分组。"
              : "连续成交额样本不足。"
            : "样本在两个分界点重合，暂时无法区分高低组。"}
        </p>
      ) : (
        <>
          <div className={css.keys}>
            <span>成交占比</span>
            <span>前一日</span>
            <span>主力净额</span>
          </div>
          {groups.map((g) => {
            const delta = g.share - g.prior_share;
            return (
              <button
                type="button"
                key={g.side}
                className={css.row}
                aria-pressed={g === active}
                onClick={() => setFocus(g.side)}
                disabled={!g.size}
              >
                <span>{names[g.side]}</span>
                <span className={css.gauge} aria-hidden>
                  <i style={{ width: bar(g.share) + "%" }} />
                  <i style={{ left: bar(g.prior_share) + "%" }} />
                </span>
                <span>
                  {g.size ? fmtPct(g.share, 1, false) : "—"}
                  <small className={tone(delta)}>
                    {g.size
                      ? (delta >= 0.005 ? "+" : "") + fmtPrice(Math.abs(delta) < 0.005 ? 0 : delta, 2) + " 点"
                      : "—"}
                  </small>
                </span>
                <span className={g.flow != null ? tone(g.flow) : "text-ink2"}>
                  {g.flow == null ? "待补" : fmtPrice(g.flow) + " 亿"}
                  <small>
                    {g.flow_count} / {g.size} 只
                  </small>
                </span>
              </button>
            );
          })}
          <div className={css.details} aria-live="polite">
            <b>{names[active.side]}组</b>
            <span>红盘 {fmtPct(proportion(active.advancing, active.size), 1, false)}</span>
            <span>
              站上 20 日线{" "}
              {active.tested ? fmtPct(proportion(active.above, active.tested), 1, false) : "待补"}
            </span>
            <span>净额占比 {active.flow_pct == null ? "待补" : fmtPct(active.flow_pct)}</span>
          </div>
          <p>{activityMessage(groups, names)}</p>
        </>
      )}
    </section>
  );
}

function Contents({ data, close }: { data: ApiMarketStyle; close: () => void }) {
  const [index, setIndex] = useState<number | null>(null);
  const i = index ?? data.days.length - 1;
  const point = data.points[i],
    day = data.days[i] ?? data.day;
  return (
    <>
      <div className={css.tools}>
        <time className="font-mono-num">{day}</time>
        <small>
          {point?.archived
            ? "收盘归档" + (point.published_at ? " · " + formatTime(point.published_at) : "")
            : point
              ? "按当日资料复算"
              : "无收盘记录"}
        </small>
      </div>
      {point && <Breadth data={point} />}
      {data.days.length > 0 && <StyleHistory data={data} active={i} choose={setIndex} />}
      {point ? (
        <FlowMix data={point} />
      ) : (
        <p role="status" className={css.empty}>
          {note[data.state]}
        </p>
      )}
      <details className={css.method}>
        <summary>
          数据与计算口径
          <ChevronRight size={14} />
        </summary>
        <p>
          红盘和趋势剔除风险警示、退市及缺少有效成交、收盘或前收盘的股票。20 日线上占比用连续 20
          个交易日的价格相对前收盘变化还原，要求当日严格高于均线。涨跌停与梯队按市场快照的统计口径单列。
        </p>
        <p>
          以前 5
          日平均成交额或前一日流通市值排序，取两端各三分之一，分界同值归入同一端。成交占比按两日可比的相同股票计算。占比变化无法说明资金转移路径。
        </p>
        <p>
          主力净额只合计已覆盖的股票，整组都有记录时才计算净额与成交额之比。图中空缺代表没有足够数据。未留档的日期可能受后续行情修订影响。
        </p>
      </details>
      {point && (
        <div className={css.links}>
          <button
            className="desk-button"
            onClick={() => {
              close();
              setFilters({ day });
            }}
          >
            按此日看板块
            <ArrowUpRight size={14} />
          </button>
          <Link className="desk-button" href={"/review?day=" + day}>
            市场复盘
            <ArrowUpRight size={14} />
          </Link>
        </div>
      )}
    </>
  );
}

export function StyleDrawer({ day }: { day?: string }) {
  const [open, setOpen] = useState(false);
  const query = useQuery({
    queryKey: ["theme", "style", day],
    enabled: !!day && open,
    retry: false,
    staleTime: 60_000,
    queryFn: ({ signal }) =>
      request<ApiMarketStyle>("/themes/style?trade_date=" + encodeURIComponent(day!), { signal }),
  });
  return (
    <Dialog.Root open={open} onOpenChange={setOpen}>
      <Dialog.Trigger asChild>
        <button className="desk-button gap-1" aria-label="市场风格" title="市场风格" disabled={!day}>
          <ChartSpline size={16} />
          <span className="hidden sm:inline">风格</span>
        </button>
      </Dialog.Trigger>
      <Dialog.Portal>
        <Dialog.Overlay className={css.backdrop} />
        <Dialog.Content className={css.drawer}>
          <header>
            <div>
              <Dialog.Title>市场风格</Dialog.Title>
              <Dialog.Description>短线广度、趋势与成交偏好</Dialog.Description>
            </div>
            <button
              disabled={query.isFetching}
              aria-label="刷新市场风格"
              onClick={() => void query.refetch()}
            >
              <RefreshCw size={15} className={query.isFetching ? "animate-spin" : ""} />
            </button>
            <Dialog.Close aria-label="关闭市场风格">
              <X size={17} />
            </Dialog.Close>
          </header>
          <div className={css.body}>
            {query.isPending && (
              <p role="status" className={css.empty}>
                正在对齐交易日…
              </p>
            )}
            {query.isError && (
              <p role="alert" className={css.empty}>
                {query.data ? "更新失败，保留上次读取的记录。" : "风格数据暂时无法读取，请重试。"}
              </p>
            )}
            {query.data && <Contents key={day} data={query.data} close={() => setOpen(false)} />}
          </div>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
