"use client";

import Link from "next/link";
import { UsMarketAccessContext } from "@/hooks/usePublicConfig";
import { useContext, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowUpRight, ChevronDown, RefreshCw } from "lucide-react";
import { isSubthemeCode, marketLabel, subthemeHref } from "@/lib/crossMarketApi";
import { OvernightUsTrendsStrip, overnightTrends } from "./OvernightUsTrendsStrip";
import type { ApiDiscoveryChoice, ApiUSSectorTrend } from "@pgc-ai/api-contract";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";
import { ApiError, request } from "@/lib/httpClient";
import { updateStockList, useTodayPlanSymbols } from "@/lib/stockLists";
import { MarketChange } from "@/components/shared/MarketChange";
import { stripSectorPrefix } from "@/components/theme/discoveryRoute";
import { localTime } from "./memberAlerts";
import css from "@/components/trade/TradeDesk.module.css";

type Finding = {
  id: string;
  receipt: string;
  kind: "sector" | "overnight";
  title: string;
  basis: string;
  caution: string;
  source: string;
  day: string;
  sector?: string;
  wave?: "WAVE1" | "WAVE2";
  latent_picks?: { symbol: string; name: string; pct_chg: number; reason: string }[];
  symbols: string[];
  matched: string[];
  published?: string;
  url?: string;
  repeats?: number;
  revision: number;
  choice?: "follow" | "wait" | "skip";
  saved?: string;
  comment?: string;
  observation?: { day: string; text: string; confirmed: boolean } | null;
};
type Feed = {
  as_of: string;
  limit: number;
  day: string | null;
  items: Finding[];
  archive: Finding[];
  overnight: { start?: string; end?: string; items: Finding[]; us_sector_trends?: ApiUSSectorTrend[] };
};
type Tab = "items" | "overnight" | "archive";
const labels = { follow: "我的判断", wait: "再次确认", skip: "暂不关注" };

export function DiscoveryFeed({ morning = false }: { morning?: boolean }) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const privacy = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const canAccessUsMarket = useContext(UsMarketAccessContext);
  const [tab, setTab] = useState<Tab>(morning ? "overnight" : "items");
  const cache = useQueryClient();
  const key = ["member-inbox", owner, "CN_A", "discoveries"];
  const enabled = !!token && !!owner && owner !== "user-demo-trader" && !privacy;
  const query = useQuery({
    queryKey: key,
    enabled,
    staleTime: 60_000,
    retry: false,
    queryFn: ({ signal }) => request<Feed>("/monitor/discoveries", { signal, token }),
  });
  const write = useMutation({
    mutationFn: (input: ApiDiscoveryChoice) => {
      if (!enabled || useAuthStore.getState().authUser?.user_id !== owner) throw Error("请重新登录");
      return request("/monitor/discoveries", { method: "POST", token, body: JSON.stringify(input) });
    },
    retry: false,
    onSettled: () => cache.invalidateQueries({ queryKey: key }),
  });
  if (!enabled) return null;
  const data = query.data;
  if (!data)
    return query.isError ? (
      <button className="desk-button" onClick={() => void query.refetch()}>
        重试读取新线索
      </button>
    ) : (
      <p role="status" className="text-xs text-ink2">
        正在核对新线索…
      </p>
    );
  const period = data.overnight;
  const trends = tab === "overnight" ? overnightTrends(period.us_sector_trends) : [];
  const entries = tab === "overnight" ? period.items : data[tab];
  const options = { items: "主动发现", overnight: "隔夜映射", archive: "处理记录" };
  return (
    <section aria-label="发现与核验" className="my-2 space-y-2 text-xs leading-5 text-ink2">
      <div className="flex flex-wrap items-center gap-1.5">
        <div className={css.segments + " [--control-tone:80%]"}>
          {(Object.keys(options) as Tab[]).map((k) => (
            <button
              key={k}
              aria-pressed={k === tab}
              onClick={() => {
                setTab(k);
                write.reset();
              }}
            >
              {options[k]}
            </button>
          ))}
        </div>
        <button
          aria-label="刷新新线索"
          className="desk-button ml-auto"
          disabled={query.isFetching}
          onClick={() => void query.refetch()}
        >
          <RefreshCw size={13} />
        </button>
      </div>
      {canAccessUsMarket && tab === "overnight" && (
        <Link
          className="desk-button text-optic"
          href="/us/stocks?zone=world"
          onClick={() => useTerminalStore.getState().closeNotificationDrawer()}
        >
          核对海外披露与产业关联 <ArrowUpRight size={12} />
        </Link>
      )}
      {tab === "overnight" && period.start && period.end && (
        <p className="font-mono-num tabular-nums text-[11px]">
          北京时间 {localTime(period.start)} 至 {localTime(period.end)} · 仅收录可核实发布时间的公开来源
        </p>
      )}
      {tab === "archive" && !!entries.length && (
        <p>最近 30 条。核对记录判断后首个开盘日的收盘样本，不跳过缺失的交易日。</p>
      )}
      {query.isError && <p className="text-gold">更新失败，仍显示上次核对的结果。</p>}
      {write.isError && (
        <p role="alert" className="text-gold">
          {write.error instanceof ApiError && write.error.status === 409
            ? "这条线索已更新，请重新核对。"
            : "未能保存，请重试。"}
        </p>
      )}
      {write.isSuccess && (
        <p role="status" className="text-optic">
          {write.variables.choice === "clear"
            ? "已撤销处理，仍在观察期的线索会重新出现。"
            : "已保存，可在处理记录中查看。"}
        </p>
      )}
      {!!trends.length && <OvernightUsTrendsStrip rows={trends} day={data.day ?? undefined} />}
      {!entries.length && !!trends.length && <p>暂无新增隔夜新闻线索</p>}
      {!entries.length && !trends.length && (
        <p>
          {tab === "archive"
            ? "暂无处理记录"
            : tab === "overnight"
              ? period.start
                ? "暂无相关隔夜事件"
                : "收盘记录不足，暂不判断"
              : data.limit === 0
                ? "主动发现已关闭，可在提醒偏好开启"
                : <>{data.day && <time className="font-mono-num tabular-nums">{data.day} · </time>}暂无新线索</>}
        </p>
      )}
      {entries.map((entry) => (
        <DiscoveryEntry
          key={entry.receipt + tab}
          item={entry}
          busy={write.isPending}
          save={(input) => write.mutate(input)}
        />
      ))}
    </section>
  );
}

function DiscoveryEntry({
  item,
  busy,
  save,
}: {
  item: Finding;
  busy: boolean;
  save: (payload: ApiDiscoveryChoice) => void;
}) {
  const canAccessUsMarket = useContext(UsMarketAccessContext);
  const [open, setOpen] = useState(false);
  const [editing, setEditing] = useState(false);
  const [comment, setComment] = useState("");
  const store = useTerminalStore.getState;
  const action = (choice: ApiDiscoveryChoice["choice"]) =>
    save({
      event_id: item.id,
      receipt: item.receipt,
      revision: item.revision,
      choice,
      ...(choice === "follow" ? { comment: comment.trim() } : {}),
    });
  const subtheme = isSubthemeCode(item.sector);
  const queryClient = useQueryClient();
  const hidden = useTerminalStore((s) => s.privacyMode || s.hideSymbols || s.hideResearch);
  const planned = useTodayPlanSymbols(open && !hidden && !!item.latent_picks?.length);
  const label = item.wave === "WAVE1" ? "一浪初动" : item.wave === "WAVE2" ? "二波重启" : subtheme && (item.title.includes("二波") ? "二波" : item.title.includes("初动") ? "初动"
    : item.title.includes("策略集群") ? "集群" : "");
  const limit = subtheme ? Math.max(item.matched.length, 3) : item.kind === "sector" ? item.matched.length : 3;
  const href = subtheme ? subthemeHref(item.sector!, item.day) : item.sector
    ? "/theme?" + new URLSearchParams({ sector: stripSectorPrefix(item.sector), level: "CONCEPT", day: item.day })
    : null;
  return (
    <article className="rounded-card bg-subtle px-3 py-2">
      <button
        className="flex w-full items-center gap-2 text-left"
        aria-expanded={open}
        onClick={() => setOpen(!open)}
      >
        <span className={item.choice ? "text-gold" : "text-optic"}>
          {item.choice
            ? labels[item.choice]
            : label || (item.kind === "overnight"
              ? "隔夜"
              : item.matched.length
                ? "相关"
                : "探索")}
        </span>
        <strong className="min-w-0 flex-1 break-words font-medium text-ink1">{subtheme || item.wave ? marketLabel(item.title, "细分赛道") : item.title}</strong>
        <time className="font-mono-num tabular-nums text-[11px]">{item.day.slice(5)}</time>
        <ChevronDown size={13} className={open ? "rotate-180" : ""} />
      </button>
      {open && (
        <div className="mt-2 space-y-2 font-mono-num tabular-nums">
          <p className="break-words text-ink1">{subtheme || item.wave ? marketLabel(item.basis) : item.basis}</p>
          <p>{subtheme || item.wave ? marketLabel(item.caution) : item.caution}</p>
          {item.latent_picks?.map(({ symbol, name, pct_chg, reason }) => (
            <div key={symbol} className="rounded-subtle border border-hairline bg-panel px-2 py-1">
              <div className="flex flex-wrap items-center gap-1.5">
                <button className="text-ink1 hover:underline" onClick={() => {
                  store().closeNotificationDrawer();
                  store().openFullWatch(symbol, { layoutMode: "single" });
                }}>{marketLabel(name)} {symbol.slice(0, 6)}</button>
                <MarketChange value={pct_chg} digits={2} />
                {!item.choice && !hidden && <button className="desk-button ml-auto !px-1" disabled={planned.has(symbol)}
                  onClick={() => void updateStockList("plan", symbol, marketLabel(name), queryClient, false, "盘后潜伏")}>
                  {planned.has(symbol) ? "已在预案" : "+预案"}
                </button>}
              </div>
              <p>{marketLabel(reason)}</p>
            </div>
          ))}
          {!!item.matched.length && (
            <p>
              与你的自选或计划相关 · <span className="font-mono-num tabular-nums">{item.matched.join("、")}</span>
            </p>
          )}
          <div className="flex flex-wrap items-center gap-1.5">
            {item.url ? (
              <a
                target="_blank"
                rel="noopener noreferrer"
                className="text-optic hover:underline"
                href={item.url}
              >
                {item.source} <ArrowUpRight size={12} className="inline" />
              </a>
            ) : (
              item.source
            )}
            <time className="font-mono-num tabular-nums">{item.published ? localTime(item.published) : item.day}</time>
            {(item.repeats ?? 0) > 1 && <span>已合并 {item.repeats} 条</span>}
            {canAccessUsMarket && item.kind === "overnight" && item.symbols[0] && (
              <Link
                href={"/us/stocks?zone=world&cn=" + encodeURIComponent(item.symbols[0])}
                onClick={() => store().closeNotificationDrawer()}
                className="desk-button !text-optic"
              >
                反查产业链
              </Link>
            )}
            {href && (
              <Link
                href={href}
                onClick={() => store().closeNotificationDrawer()}
                className="desk-button !text-optic"
              >
                {subtheme ? "核对细分赛道" : "核对板块"}
              </Link>
            )}
            {item.symbols.slice(0, limit).map((s) => (
              <button
                key={s}
                className="desk-button font-mono-num tabular-nums"
                onClick={() => {
                  store().closeNotificationDrawer();
                  store().openFullWatch(s, { layoutMode: "single" });
                }}
              >
                {s}
              </button>
            ))}
          </div>
          {item.choice ? (
            <>
              <p className="font-mono-num tabular-nums">
                {localTime(item.saved)} · {labels[item.choice]}
              </p>
              {item.comment && <p className="whitespace-pre-wrap break-words text-ink1">{item.comment}</p>}
              {item.choice !== "skip" && (
                <p className="text-optic">
                  {item.observation
                    ? item.observation.day + " · " + item.observation.text
                    : "待下一交易日收盘核验"}
                </p>
              )}
              <button className="desk-button" disabled={busy} onClick={() => action("clear")}>
                撤销处理
              </button>
            </>
          ) : editing ? (
            <fieldset className="space-y-2" disabled={busy}>
              <label className={css.field}>
                我的判断
                <textarea
                  maxLength={400}
                  rows={2}
                  placeholder="下一次开盘后，哪些现象能支持或推翻它？"
                  value={comment}
                  onChange={(e) => setComment(e.target.value)}
                />
              </label>
              <div className="flex gap-1">
                <button
                  className="desk-button !text-optic"
                  disabled={!comment.trim()}
                  onClick={() => action("follow")}
                >
                  保存原判断
                </button>
                <button className="desk-button" onClick={() => setEditing(false)}>
                  取消
                </button>
              </div>
            </fieldset>
          ) : (
            <fieldset className="flex flex-wrap gap-1" disabled={busy}>
              <button className="desk-button !text-optic" onClick={() => setEditing(true)}>
                写下判断
              </button>
              {item.kind === "sector" && (
                <button
                  className="desk-button"
                  onClick={() => action("wait")}
                  title="下一次收盘的平均涨跌方向相同，且红盘占比维持在六成以上或四成以下时，记入消息中心。"
                >
                  再确认后提醒
                </button>
              )}
              <button className="desk-button" onClick={() => action("skip")}>
                暂不关注
              </button>
            </fieldset>
          )}
        </div>
      )}
    </article>
  );
}
