"use client";

import { useQuoteClock } from "@/hooks/useQuoteClock";

import Link from "next/link";
import { useDisciplinePreview } from "@/components/trade/useDisciplinePreview";
import { ClosePreparation } from "@/components/trade/ClosePreparation";
import { DiscoveryFeed } from "@/components/alerts/DiscoveryFeed";
import { useScrollPlace } from "@/hooks/useScrollPlace";
import { useId, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  ArrowRight,
  ChevronLeft,
  ChevronRight,
  History,
  NotebookPen,
  Radar,
  RefreshCw,
  ShieldCheck,
  WalletCards,
} from "lucide-react";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { useNotebook } from "@/hooks/useNotebook";
import { request } from "@/lib/httpClient";
import { useOverviewSectors } from "./useOverviewSectors";
import { EmptyState } from "@/components/shared/EmptyState";
import { PrecisionSelect } from "@/components/shared/PrecisionSelect";
import { pulseValue, shortRegime } from "@/lib/marketPulse";
import { expectedClose } from "@/lib/domesticSession";
import { PrecisionNumber } from "@/components/ui/PrecisionNumber";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import type { Journal } from "@/components/trade/journal";
import type { RollingDayPulse } from "@/types/core";
import { adjacent, chinaClock, personalBrief, personalFocus, readPulse } from "./dayBrief";
import styles from "./TodayPanel.module.css";

function MiniCurve({ values }: { values: (number | undefined)[] }) {
  const gradient = useId();
  const valid = values.filter((n): n is number => n != null && Number.isFinite(n));
  if (valid.length < 2) return <span className={styles.curve} aria-hidden />;
  const series = values.slice(values.indexOf(valid[0]), values.lastIndexOf(valid[valid.length - 1]) + 1);
  const lo = Math.min(...valid);
  const spread = Math.max(...valid) - lo;
  // Close each continuous area independently so gaps never imply a price move.
  const segments: { start: number; end: number; path: string }[] = [];
  series.forEach((value, i) => {
    if (value == null || !Number.isFinite(value)) return;
    const x = (100 * i) / (series.length - 1);
    const y = spread ? 23 - (20 * (value - lo)) / spread : 13;
    const last = segments.at(-1);
    if (last && Number.isFinite(series[i - 1])) {
      last.path += " L" + x + " " + y;
      last.end = x;
    } else segments.push({ start: x, end: x, path: "M" + x + " " + y });
  });
  return (
    <svg aria-hidden viewBox="0 0 100 26" preserveAspectRatio="none" className={styles.curve}>
      <title>{`近 ${series.length} 个交易日，${valid.length} 日有记录`}</title>
      <defs>
        <linearGradient id={gradient} x1="0" x2="0" y1="0" y2="1">
          <stop stopColor="currentColor" stopOpacity=".18" />
          <stop offset="1" stopColor="currentColor" stopOpacity="0" />
        </linearGradient>
      </defs>
      {segments.map(({ start, end, path }) => (
        <g key={start}>
          <path d={path + " L" + end + " 26 H" + start + " Z"} fill={"url(#" + gradient + ")"} />
          <path d={path} fill="none" stroke="currentColor" strokeWidth="1.6" vectorEffect="non-scaling-stroke" />
        </g>
      ))}
    </svg>
  );
}

function deltaTone(key: keyof RollingDayPulse, delta: number | null) {
  if (delta == null || delta === 0) return "text-ink2";
  if (key === "dt") return delta > 0 ? "text-gold" : "text-statusSuccess";
  return delta > 0 ? "text-up" : "text-down";
}

export function DayNumbers({ days }: { days: RollingDayPulse[] }) {
  const last = days.at(-1),
    prev = adjacent(last, days.at(-2)) ? days.at(-2) : undefined;
  const fields = [
    ["上证指数", "shClose", 2],
    ["成交额（亿）", "amtYi", 0],
    ["涨停家数", "zt", 0],
    ["跌停家数", "dt", 0],
  ] as const;
  return (
    <div className={styles.numbers}>
      {fields.map(([label, key, precision]) => {
        const value = pulseValue(last, key),
          prior = pulseValue(prev, key);
        const delta = value != null && prior != null ? value - prior : null;
        return (
          <div key={key}>
            <span>{label}</span>
            <b>
              <PrecisionNumber value={value} mode="price" digits={precision} />
            </b>
            <MiniCurve
              values={days.flatMap((d, i) =>
                i && !adjacent(d, days[i - 1]) ? [undefined, pulseValue(d, key)] : [pulseValue(d, key)]
              )}
            />
            <small>
              较前日{" "}
              <span className={deltaTone(key, delta)}>
                {delta != null && delta > 0 ? "+" : ""}
                {fmtPrice(delta, precision)}
              </span>
            </small>
          </div>
        );
      })}
    </div>
  );
}

function PersonalBrief({ priority, morning }: { priority: boolean; morning: boolean }) {
  const user = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const book = useNotebook();
  const [all, setAll] = useState(false);
  const journal = useQuery({
    queryKey: ["trade-journal", user, "actual"],
    queryFn: ({ signal }) => request<Journal>("/user/trades?account=actual", { token, signal }),
    enabled: Boolean(user && token),
    staleTime: 15_000,
    retry: false,
  });
  const discipline = useDisciplinePreview(journal.data?.revision);
  if (!user || !token) return null;
  const entries = personalBrief(
    journal.data,
    journal.data?.plans ?? [],
    book.data?.notes ?? [],
    discipline.notices
  );
  const agenda = Object.values(journal.data?.daily ?? {})
    .filter((item) => item.tomorrow.trim())
    .sort((a, b) => b.day.localeCompare(a.day))[0];
  const pending = journal.isPending || discipline.loading;
  const focus = pending || journal.isError ? null : personalFocus(entries);
  const ideas = focus === "观察机会";
  const discoveries = <DiscoveryFeed key="discoveries" morning={morning} />;
  return (
    <>
      {ideas && discoveries}
      <section className={styles.personal} aria-label="我的待办" data-no-study>
        <header>
          <h2>
            {focus && !ideas ? (
              <>
                <span className="sr-only">我的待办</span>
                {focus}
              </>
            ) : (
              "我的待办"
            )}
          </h2>
          {entries.length > 3 && (
            <button onClick={() => setAll(!all)}>{all ? "收起" : "展开 " + entries.length + " 项"}</button>
          )}
          <ClosePreparation priority={priority} plans={journal.data?.plans ?? []} />
          <Link href="/trade?tab=plan">
            核对计划 <ArrowRight size={13} />
          </Link>
        </header>
        {(journal.isError || book.isError || discipline.error) && (
          <button
            className={styles.retry}
            onClick={() => {
              if (journal.isError) void journal.refetch();
              if (book.isError) void book.refetch();
              if (discipline.error) {
                void journal.refetch();
                void discipline.refresh();
              }
            }}
          >
            部分记录读取失败，重试
          </button>
        )}
        {!entries.length && !agenda && !journal.isError && !book.isError && (
          <EmptyState title={pending || book.isPending ? "正在核对个人记录…" : "暂无个人待办"} />
        )}
        {entries.slice(0, all ? undefined : 3).map((e) => {
          const Icon =
            e.type === "limit"
              ? ShieldCheck
              : e.type === "position"
                ? WalletCards
                : e.type === "plan"
                  ? Radar
                  : NotebookPen;
          return (
            <Link
              key={e.id}
              href={e.type === "plan" ? "/trade?tab=plan&symbol=" + encodeURIComponent(e.symbol) : e.link}
              data-urgent={e.priority === 0}
              className={styles.event}
              title={[e.label, e.source, e.badge, e.text, e.date].filter(Boolean).join(" · ")}
            >
              <Icon size={15} className={e.priority <= 1 ? "text-gold" : "text-optic"} />
              <strong className="tabular-nums">{e.label}</strong>
              <span className={styles.badges}>
                {e.badge && <b>{e.badge}</b>}
                {e.source && <small>{e.source}</small>}
              </span>
              <span className={styles.reason}>{e.text}</span>
              <time title={e.date}>{e.type === "plan" ? e.date.replace(/^\d{4}-/, "") : e.date}</time>
              <ChevronRight size={14} />
            </Link>
          );
        })}
        {agenda && (
          <Link className={styles.memo} href={"/trade?tab=review&book=main&day=" + agenda.day}>
            <time>{agenda.day}</time> 复盘留给下次核对的事 · {agenda.tomorrow}
          </Link>
        )}
      </section>
      {!ideas && discoveries}
    </>
  );
}

export function TodayPanel() {
  const days = useTerminalStore((s) => s.rollingDays);
  const overviewDay = useTerminalStore((s) => s.overviewDay);
  const { element } = useScrollPlace<HTMLElement>("overview/" + (overviewDay ?? "current"));
  const pinned = days.findIndex((d) => d.iso === overviewDay);
  const index = !overviewDay ? Math.max(0, days.length - 1) : pinned;
  function setIndex(next: number) {
    if (days[next])
      useTerminalStore.setState({ overviewDay: next === days.length - 1 ? null : days[next].iso });
  }
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const user = useAuthStore((s) => s.authUser?.user_id);
  const now = useQuoteClock();
  const clock = chinaClock(now);
  const day = days[index];
  const temp = pulseValue(day, "temp");
  const stage = day && shortRegime(day.regime?.trim() ?? "", day);
  const history = !!overviewDay;
  const asOf = overviewDay || day?.iso;
  const { rows: available, active, select, query } = useOverviewSectors(asOf);
  const rows = history ? available : available.slice(0, user ? 5 : 9);
  const suffix = history ? "?day=" + overviewDay : "";
  const auction = "/screener?mode=auction" + (history ? "&day=" + overviewDay : "");
  const next = index < 0 ? days.findIndex((d) => d.iso > (overviewDay ?? "")) : index + 1;
  const phase = history ? "回看" : clock.phase;
  const expected = expectedClose(now);
  const lagging = !history && day?.iso && expected && day.iso < expected;
  const opening = !history && ["盘前", "竞价", "等待开盘"].includes(phase);
  return (
    <section ref={element} className={styles.panel}>
      <header className={styles.date}>
        <Activity size={16} />
        <b>{phase}</b>
        <span>
          {history
            ? "历史快照"
            : lagging
              ? "资料截至"
              : day && day.iso !== clock.day
                ? "最近交易日"
                : "行情日期"}
        </span>
        <button aria-label="上一交易日" disabled={index <= 0} onClick={() => setIndex(index - 1)}>
          <ChevronLeft size={16} />
        </button>
        <PrecisionSelect
          aria-label="总览交易日"
          disabled={!days.length}
          value={asOf ?? ""}
          options={[
            ...(overviewDay && index < 0 ? [[overviewDay, overviewDay + " · 缺指数"] as const] : []),
            ...[...days].reverse().map((d) => [d.iso, d.iso] as const),
          ]}
          onChange={(iso) => setIndex(days.findIndex((d) => d.iso === iso))}
          className="bg-subtle !text-ink1"
        />
        <button aria-label="下一交易日" disabled={!history || !days[next]} onClick={() => setIndex(next)}>
          <ChevronRight size={16} />
        </button>
        {history && <button onClick={() => useTerminalStore.setState({ overviewDay: null })}>最新</button>}
      </header>
      {lagging && (
        <p className="text-gold">
          <time>{expected}</time> 收盘资料尚未齐全，下方按 <time>{day.iso}</time> 对照。
        </p>
      )}
      <div className={styles.verdict} data-stage={stage}>
        <b className="font-mono-num">
          {stage || "待更新"}
          {temp != null && (
            <>
              {" · "}
              <PrecisionNumber value={temp} mode="integer" suffix="°" />
            </>
          )}
        </b>
        <h1 className="tabular-nums">{readPulse(day, days[index - 1])}</h1>
        {opening ? (
          <Link href={auction}>
            <History size={14} />
            核对竞价
          </Link>
        ) : (
          <button
            type="button"
            onClick={() => useTerminalStore.getState().openDrillModal({ mode: "random" })}
          >
            <History size={14} />
            K 线练盘
          </button>
        )}
      </div>
      <DayNumbers days={days.slice(Math.max(0, index - 19), index + 1)} />
      {history ? (
        <p role="status">
          回看 <time>{asOf}</time> 市场记录
        </p>
      ) : hidden ? (
        <p>隐私模式已隐藏个人记录</p>
      ) : (
        <PersonalBrief
          key={"brief/" + (user ?? "guest")}
          morning={opening}
          priority={["尾盘", "收盘竞价", "盘后", "周末", "休市"].includes(phase)}
        />
      )}
      <header>
        <h2>{rows[0]?.level === "INDUSTRY" ? "行业" : "题材"}观察</h2>
        <span>综合排序</span>
        <Link href={"/theme" + suffix}>
          全部主线 <ArrowRight size={14} />
        </Link>
      </header>
      {!!rows.length && (
        <div className={styles.sector + " " + styles.columns}>
          <small>#</small><span>方向</span><span className={styles.trend}>近20日走势</span>
          <span>阶段</span><span>涨跌幅</span><span>红盘率</span>
        </div>
      )}
      {rows.map((row, i) => {
        const params = new URLSearchParams({ sector: row.sector_code, level: row.level });
        params.set(history ? "day" : "observed", row.trade_date);
        const contents = (
          <>
            <small>{String(i + 1).padStart(2, "0")}</small>
            <b title={row.sector_name}>{row.sector_name}</b>
            <MiniCurve values={row.sparkline ?? []} />
            <span>{row.lifecycle_label || "待核验"}</span>
            <strong className={row.avg_pct > 0 ? "text-up" : row.avg_pct < 0 ? "text-down" : ""}>
              {fmtPct(row.avg_pct)}
            </strong>
            <span>{fmtPct(row.red_ratio_pct, 0, false)}</span>
            <ChevronRight size={14} />
          </>
        );
        return history ? (
          <button
            type="button"
            className={styles.sector}
            key={row.sector_code}
            aria-label={"查看" + row.sector_name + "当日成分"}
            aria-pressed={active?.sector_code === row.sector_code}
            onClick={() => {
              select(row.sector_code);
              useTerminalStore.setState({ rightPaneCollapsed: false, mobileWatchPane: "assistant" });
            }}
          >
            {contents}
          </button>
        ) : (
          <Link key={row.sector_code} href={"/theme?" + params} className={styles.sector}>
            {contents}
          </Link>
        );
      })}
      {!rows.length && (
        <div role="status">
          <EmptyState title={query.isFetching ? "正在核对板块…" : "当日暂无板块资料"} action={
            query.isFetching ? undefined : (
              <button className={styles.retry} onClick={() => void query.refetch()}>重试 <RefreshCw size={13} /></button>
            )
          } />
        </div>
      )}
    </section>
  );
}
