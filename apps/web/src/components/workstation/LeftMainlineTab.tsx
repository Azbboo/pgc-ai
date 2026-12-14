"use client";

import { useQuoteClock } from "@/hooks/useQuoteClock";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowUpRight, ChevronDown, ChevronRight, RefreshCw } from "lucide-react";
import { fmtPct, fmtPrice } from "@/lib/formatters";
import { cnSession } from "@/lib/domesticSession";
import { request } from "@/lib/httpClient";
import { sectorResonanceApi, type SectorResonanceItem as Sector } from "@/lib/sectorResonanceApi";
import type { Journal } from "@/components/trade/journal";
import { activeMainline } from "@/stores/mainline";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { FilterButton, ListMessage, QuoteScroll } from "./QuoteList";
import { exposure, follow, selectLead, stableSectors } from "./mainlineModel";
import { MainlineDetail } from "./MainlineDetail";
import styles from "./Mainline.module.css";

const color = {
  EMERGING: "text-gold",
  FERMENTING: "text-up",
  CROWDED: "text-purpleWarn",
  NEUTRAL: "text-ink2",
};

function MarketLine({
  item: s,
  expanded,
  onOpen,
  held,
}: {
  item: Sector;
  expanded: boolean;
  onOpen: () => void;
  held: boolean;
}) {
  const ratio = Math.min(100, Math.max(0, s.red_ratio_pct));
  const ready = (s.consecutive_days ?? 0) >= 21;
  return (
    <button type="button" className={styles.summary} aria-expanded={expanded} onClick={onOpen}>
      <span className={styles.name}>
        {expanded ? (
          <ChevronDown size={14} className="shrink-0 text-optic" />
        ) : (
          <ChevronRight size={14} className="shrink-0" />
        )}
        <b title={s.sector_name}>{s.sector_name}</b>
        {held && (
          <span className="text-gold" title="有本人当前记录的实盘持仓">
            持有
          </span>
        )}
        <span className={ready ? color[s.lifecycle_stage] : "text-ink2"}>{s.phase || s.lifecycle_label}</span>
        <strong className={"font-mono-num " + (s.avg_pct > 0 ? "text-up" : s.avg_pct < 0 ? "text-down" : "")}>
          {fmtPct(s.avg_pct)}
        </strong>
      </span>
      <span className={styles.indicators}>
        <span className={styles.breadth} title="有有效行情的成分中，股价上涨的比例">
          <span aria-hidden>
            <i style={{ width: Number.isFinite(ratio) ? ratio + "%" : "0" }} />
          </span>
          红盘 <b>{fmtPct(s.red_ratio_pct, 0, false)}</b>
        </span>
        {s.has_limits && (
          <span>
            涨停 <b>{s.zt_cnt}</b>
          </span>
        )}
        <span title={ready ? "共振得分" : "短样本，暂不判断阶段"}>
          {ready ? "共振" : "样本"}{" "}
          <b>{ready ? fmtPrice(s.resonance_score, 0) : (s.consecutive_days ?? 0) + "日"}</b>
        </span>
      </span>
    </button>
  );
}

export function LeftMainlineTab() {
  const active = useTerminalStore((s) => s.activeSymbol);
  const focus = useTerminalStore(activeMainline);
  const select = useTerminalStore((s) => s.focusMainline);
  const level = useTerminalStore((s) => s.mainlineLevel);
  const [opened, setOpened] = useState<{ scope: string; code: string }>();
  const [order, setOrder] = useState<{ scope: string; codes: string[] }>();
  const clock = cnSession(useQuoteClock());
  const user = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const hidden = useTerminalStore(
    (s) =>
      s.privacyMode ||
      s.hideSymbols ||
      s.hideResearch ||
      (s.watchPanel === "overview" && s.overviewDay !== null)
  );
  const personal = Boolean(user && token && !hidden);
  const loading = clock.state === "trading" && clock.minute >= 555 && clock.minute <= 910;
  const query = useQuery({
    queryKey: ["market", "mainline", level, clock.day],
    queryFn: ({ signal }) =>
      sectorResonanceApi.getBoard(
        {
          level,
          sort_by: "resonance",
          limit: 20,
          include_members: true,
          as_of: clock.day,
        },
        signal
      ),
    staleTime: 45_000,
    refetchInterval: loading ? 60_000 : false,
    retry: false,
  });
  const journal = useQuery({
    queryKey: ["trade-journal", user, "actual"],
    queryFn: ({ signal }) => request<Journal>("/user/trades?account=actual", { token, signal }),
    enabled: personal,
    staleTime: 15_000,
    gcTime: 0,
    retry: false,
  });
  const data = query.data;
  const board = personal ? journal.data : undefined;
  const held = useMemo(() => new Set(board?.positions.map((p) => p.symbol)), [board]);
  const alternate = !!data && data.level !== level;
  const scope = [level, data?.level, data?.trade_date].join("/");
  const ranked = useMemo(
    () => data?.sectors.filter((r) => r.level === data.level && r.trade_date === data.trade_date) ?? [],
    [data]
  );
  const rows = useMemo(
    () => (order?.scope === scope ? stableSectors(ranked, order.codes) : ranked),
    [order, scope, ranked]
  );
  const changed = rows.some((row, i) => row.sector_code !== ranked[i].sector_code);
  useEffect(() => {
    if (!rows.length) return;
    if (
      order?.scope === scope &&
      rows.length === order.codes.length &&
      rows.every((s, i) => order.codes[i] === s.sector_code)
    )
      return;
    setOrder({ scope, codes: rows.map((s) => s.sector_code) });
  }, [order, scope, rows]);
  const aligned = focus && focus.level === data?.level && focus.day === data?.trade_date;
  const selected = aligned ? focus.code : opened?.scope === scope ? opened.code : "";
  const members = data?.membership?.[selected];
  const match = useMemo(() => exposure(members, board), [members, board]);
  const observed = data?.sectors.find((s) => s.sector_code === focus?.code);
  useEffect(() => {
    if (!focus || !data || !query.isSuccess || focus !== useTerminalStore.getState().mainline) return;
    if (!aligned || !observed || !members?.includes(focus.symbol)) {
      useTerminalStore.setState({ mainline: null });
      return;
    }
    const updated = follow(observed, { symbol: focus.symbol, name: focus.stock });
    if (JSON.stringify(updated) !== JSON.stringify(focus)) useTerminalStore.setState({ mainline: updated });
  }, [data, observed, focus, members, aligned, query.isSuccess]);
  function switchTo(next: typeof level) {
    if (next === level) return;
    useTerminalStore.setState({ mainline: null, mainlineLevel: next });
    setOpened(undefined);
  }
  function expand(row: Sector) {
    const closing = selected === row.sector_code;
    const next = closing ? null : selectLead(row, data?.membership?.[row.sector_code], active);
    setOpened(closing || next ? undefined : { scope, code: row.sector_code });
    if (next) select(next, "list");
    else useTerminalStore.setState({ mainline: null });
  }
  function refresh() {
    void query.refetch();
    if (personal) void journal.refetch();
  }
  return (
    <>
      <div className={styles.toolbar}>
        <FilterButton active={level === "CONCEPT"} onClick={() => switchTo("CONCEPT")}>
          实战题材
        </FilterButton>
        <FilterButton active={level === "INDUSTRY"} onClick={() => switchTo("INDUSTRY")}>
          标准行业
        </FilterButton>
        <Link href={"/theme?level=" + (data?.level ?? level)}>
          全景
          <ArrowUpRight size={12} />
        </Link>
        <button
          type="button"
          onClick={refresh}
          disabled={query.isFetching}
          title="刷新主线和持仓"
          aria-label="刷新主线"
        >
          <RefreshCw size={13} className={query.isFetching ? "animate-spin text-optic" : ""} />
        </button>
      </div>
      {data && (
        <div className={styles.stamp}>
          {changed ? (
            <button
              className="text-optic hover:underline"
              type="button"
              onClick={() => setOrder({ scope, codes: ranked.map((r) => r.sector_code) })}
            >
              {alternate ? "行业" : "排名"}有变化 · 更新顺序
            </button>
          ) : (
            <span>{alternate ? "题材待补 · 暂列行业" : "按共振排序"}</span>
          )}
          <time className="shrink-0">
            {data.trade_date && data.trade_date !== clock.day ? "快照 " : ""}
            {data.trade_date || "日期待核"}
          </time>
        </div>
      )}
      {query.isRefetchError && (
        <button className="p-1 text-xs text-gold" onClick={refresh}>
          更新失败，保留上次快照 · 重试
        </button>
      )}
      <QuoteScroll key={level}>
        {!rows.length && (
          <ListMessage
            title="暂无可对照的主线记录"
            pending={query.isPending}
            error={query.isError}
            retry={refresh}
          />
        )}
        {rows.map((row) => {
          const group = data?.membership?.[row.sector_code];
          const expanded = row.sector_code === selected;
          return (
            <section key={row.sector_code} className={styles.sector} data-expanded={expanded}>
              <MarketLine
                item={row}
                held={!!group?.some((sym) => held.has(sym))}
                expanded={expanded}
                onOpen={() => expand(row)}
              />
              {expanded && (
                <MainlineDetail
                  sector={row}
                  today={clock.day}
                  members={group}
                  match={match}
                  loading={personal && journal.isPending}
                  unavailable={personal && (journal.isError || !group)}
                  focus={aligned ? focus : null}
                />
              )}
            </section>
          );
        })}
      </QuoteScroll>
    </>
  );
}
