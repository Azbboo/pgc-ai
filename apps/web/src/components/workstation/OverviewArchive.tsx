"use client";

import Link from "next/link";
import { ArrowUpRight, CalendarDays, ChevronRight, RefreshCw } from "lucide-react";
import { useQuery } from "@tanstack/react-query";
import { detailHref } from "@/components/theme/decisionFacts";
import { pulseValue } from "@/lib/marketPulse";
import { fmtPrice, fmtPct } from "@/lib/formatters";
import { sectorResonanceApi } from "@/lib/sectorResonanceApi";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { useOverviewSectors } from "./useOverviewSectors";
import css from "./OverviewArchive.module.css";

const tone = (n: number | null | undefined) =>
  n && n > 0 ? "text-up" : n && n < 0 ? "text-down" : "text-ink2";

export function ArchiveDays({ day }: { day: string }) {
  const days = useTerminalStore((s) => s.rollingDays);
  const rows = days.filter((d) => d.iso <= day).reverse();
  const max = Math.max(1, ...rows.slice(0, 20).map((row) => Math.abs(pulseValue(row, "shPct") ?? 0)));
  return (
    <section className={css.archive} aria-label="此前市场表现">
      <div className={css.heading}>
        <CalendarDays size={15} className="text-optic" />
        上证指数
        <button
          className="desk-button ml-auto"
          onClick={() =>
            useTerminalStore.setState({
              overviewDay: null,
              mobileWatchPane: "chart",
            })
          }
        >
          返回最新
        </button>
      </div>
      <div className={css.legend}>
        <span>交易日</span>
        <span>涨跌幅</span>
        <span>涨停</span>
        <span>跌停</span>
      </div>
      {rows.slice(0, 20).map((row) => {
        const value = pulseValue(row, "shPct");
        return (
          <button
            type="button"
            key={row.iso}
            className={css.session}
            aria-pressed={row.iso === day}
            aria-label={"回看 " + row.iso}
            onClick={() => useTerminalStore.setState({ overviewDay: row.iso, mobileWatchPane: "chart" })}
          >
            <time dateTime={row.iso}>{row.iso.slice(5)}</time>
            <span className={tone(value)}>
              {value != null && <i style={{ width: (Math.abs(value) * 100) / max + "%" }} />}
              {fmtPct(value)}
            </span>
            <span>{pulseValue(row, "zt") ?? "—"}</span>
            <span>{pulseValue(row, "dt") ?? "—"}</span>
          </button>
        );
      })}
      {!rows.length && <p>这段时间的指数资料暂缺。</p>}
    </section>
  );
}

export function ArchiveMembers({ day }: { day: string }) {
  const { active: sector, query: board } = useOverviewSectors(day);
  const open = useTerminalStore((s) => s.openQuickView);
  const members = useQuery({
    queryKey: ["market", "archive-leaders", day, sector?.level, sector?.sector_code],
    enabled: !!sector,
    queryFn: () =>
      sectorResonanceApi.getMembers(sector.sector_code, { level: sector.level, trade_date: day, limit: 20 }),
    staleTime: 60_000,
    retry: false,
  });
  if (!sector)
    return (
      <div role="status" className={css.archive}>
        <p>{board.isFetching ? "正在核对当日成分…" : day + " 没有可核对的板块成分。"}</p>
        {!board.isFetching && (
          <Link href={"/screener?day=" + day} className="desk-button">
            查看当日选股 <ArrowUpRight size={13} />
          </Link>
        )}
      </div>
    );
  const data = members.data;
  const same =
    data && data.trade_date === day && data.sector_code === sector.sector_code && data.level === sector.level;
  const rows = same
    ? data.items.filter((s) => s.price > 0 && Number.isFinite(s.price) && Number.isFinite(s.pct_chg))
    : [];
  const full = detailHref(sector.level, sector.sector_code, day);
  return (
    <section aria-label="当日板块成分" className={css.archive} data-preview-day={day}>
      <div className={css.heading}>
        <Link className="inline-flex items-center gap-1 hover:text-optic" href={full}>
          {sector.sector_name}
          <ArrowUpRight size={14} />
        </Link>
        <time className="ml-auto font-mono-num text-xs text-gold">{day}</time>
      </div>
      <div className={css.cover}>
        <b className={tone(sector.avg_pct)}>{fmtPct(sector.avg_pct)}</b>
        <span>红盘 {fmtPct(sector.red_ratio_pct, 0, false)}</span>
        <span>
          覆盖 {sector.member_count}/{sector.member_total ?? sector.member_count} 家
        </span>
      </div>
      <p>
        {sector.member_date ? (
          <>
            名录 <time>{sector.member_date}</time>
          </>
        ) : (
          "按现有行业名录归类"
        )}{" "}
        · {sector.archived ? "当日归档" : "按已知资料回算"}
      </p>
      <div className={css.memberHead}>
        <span>成分股</span>
        <span>收盘</span>
        <span>涨跌幅</span>
      </div>
      <div data-preview-list={sector.sector_name}>
        {rows.map((r) => (
          <button
            type="button"
            key={r.symbol}
            className={css.member}
            data-preview-symbol={r.symbol}
            data-stock-name={r.name}
            aria-label={"查看" + r.name + " " + day + " 走势"}
            onClick={() =>
              open(r.symbol, {
                day,
                title: sector.sector_name,
                items: rows.map((row) => ({ symbol: row.symbol, name: row.name })),
              })
            }
          >
            <span>
              <b>{r.name}</b>
              <small>
                {r.code}　{r.role_tag}
              </small>
            </span>
            <span>{fmtPrice(r.price)}</span>
            <span className={tone(r.pct_chg)}>{fmtPct(r.pct_chg)}</span>
          </button>
        ))}
      </div>
      {!rows.length && (
        <p role="status">
          {members.isFetching ? (
            "核对收盘价…"
          ) : (
            <button className="desk-button" onClick={() => void members.refetch()}>
              <RefreshCw size={13} />
              当日价格暂缺，重试
            </button>
          )}
        </p>
      )}
      <Link href={full} className="desk-button mt-2 !text-optic">
        走势与成分股 <ChevronRight size={14} />
      </Link>
    </section>
  );
}
