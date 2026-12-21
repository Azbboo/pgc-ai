"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { AwayCoverage } from "./AwayCoverage";
import { NightWatch } from "./NightWatch";
import { DiscoveryFeed } from "./DiscoveryFeed";
import {
  ArrowUpRight,
  BellOff,
  CheckCheck,
  ChevronDown,
  Coffee,
  History,
  Radar,
  RefreshCw,
  SlidersHorizontal,
} from "lucide-react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { isSubthemeCode, subthemeHref } from "@/lib/crossMarketApi";
import { ApiError } from "@/lib/httpClient";
import { AlertPreferences } from "./AlertPreferences";
import {
  localTime,
  type Action,
  type Configuration,
  type InboxItem,
  type Market,
  type View,
  useInbox,
} from "./memberAlerts";
import css from "@/components/trade/TradeDesk.module.css";

import { Entry, priority, tones } from "./AlertEntry";
import { AbsenceArchive } from "./AbsenceArchive";
import { TrackingUpdates } from "./TrackingUpdates";
import tray from "./Tray.module.css";
const views = { all: "全部", unread: "未读", priority: "重要", later: "稍后", away: "离席" };

export function AlertInbox({ market }: { market: Market }) {
  const router = useRouter();
  const [discover, setDiscover] = useState(false);
  const [view, setView] = useState<View>("all");
  const [preparing, setPreparing] = useState(false);
  const [archive, setArchive] = useState(false);
  const [editing, setEditing] = useState(false);
  const { inbox, items, policy, main, change } = useInbox(
    market,
    preparing && market === "CN_A" ? "away" : view
  );
  useEffect(() => {
    if (view === "away" && policy && !policy.away_from && !preparing) setView("all");
  }, [policy, view, preparing]);
  if (!policy || !main) {
    return inbox.isError ? (
      <button className="desk-button" onClick={() => void inbox.refetch()}>
        读取失败，重试
      </button>
    ) : (
      <p role="status" className="py-2 text-xs text-ink2">
        正在读取个人提醒…
      </p>
    );
  }
  const current = view === "away" && !policy.away_from ? "all" : view;
  const away = !!policy.away_from && !policy.away_until;
  const check = preparing && !policy.away_from;
  const quiet = !!policy.quiet_until && Date.parse(policy.quiet_until) > Date.parse(main.as_of);
  const busy = change.isPending;
  const unread = items.filter((a) => !a.read && !a.snoozed);
  const save = (data: Configuration | Action) => {
    if (!busy)
      change.mutate(data, {
        onSuccess: () => {
          if (data.action === "configure") setEditing(false);
          if (data.action === "away" || data.action === "return") {
            setPreparing(false);
            setDiscover(false);
            setView("away");
          }
          if (data.action === "clear" && !("event_ids" in data)) {
            setPreparing(false);
            setView("all");
          }
        },
      });
  };
  const desk = useTerminalStore.getState;
  function open(a: InboxItem) {
    const store = desk();
    store.closeNotificationDrawer();
    if (market === "US") {
      if (a.underlying_symbol) store.setUsSelectedSymbol(a.underlying_symbol);
      store.setActiveView("us_options");
      store.prefillUsRuleSymbol(a.symbol);
    } else if (isSubthemeCode(a.sector)) {
      router.push(subthemeHref(a.sector!, a.day));
    } else if (a.source === "research_job" && a.job_id) {
      const params = new URLSearchParams({ mode: "study", job: a.job_id });
      if (a.report_revision) params.set("version", String(a.report_revision));
      router.push("/agent?" + params);
    } else if (a.source === "research") {
      router.push(
        "/research?" + new URLSearchParams({ symbol: a.symbol, tab: "tasks", event: a.subject || "" })
      );
    } else if (a.source === "discipline") {
      router.push(a.rule_type === "unplanned" ? "/trade?tab=review" : "/trade?tab=risk");
    } else if (a.sector && a.day) {
      router.push(
        "/theme?" +
          new URLSearchParams({
            sector: a.sector,
            level: a.level === "INDUSTRY" ? "INDUSTRY" : "CONCEPT",
            day: a.day,
          })
      );
    } else if (a.plan_id) {
      store.openFullWatch(a.symbol, {
        layoutMode: "single",
        alertPlan: { id: a.plan_id, version: a.plan_version },
      });
    } else if (a.symbol) store.openFullWatch(a.symbol, { rightTab: "rules" });
  }
  if (archive) return <AbsenceArchive market={market} open={open} back={() => setArchive(false)} />;
  return (
    <div className="space-y-3 text-xs leading-5">
      <div className={tray.actions} role="group" aria-label="管理个人提醒">
        <button
          className={tray.primary + (away ? " " + tray.return : "")}
          disabled={busy}
          onClick={() => {
            setDiscover(false);
            setEditing(false);
            if (away) save({ action: "return" });
            else if (policy.away_until) save({ action: "clear" });
            else setPreparing(!check);
          }}
        >
          <Coffee size={15} />
          {away
            ? "我回来了"
            : policy.away_until
              ? "结束回顾"
              : check
                ? "收起检查"
                : market === "US"
                  ? "睡前检查"
                  : "离席盯盘"}
        </button>
        <button
          disabled={busy}
          title="查看离席历史"
          aria-label="查看离席历史"
          onClick={() => setArchive(true)}
        >
          <History size={16} />
          <span className={tray.short}>往次回顾</span>
        </button>
        <span className="ml-auto" />
        {market === "CN_A" && (
          <button
            aria-expanded={discover}
            aria-label={discover ? "回到提醒" : "看新线索"}
            title={discover ? "回到提醒" : "看新线索"}
            onClick={() => {
              setPreparing(false);
              setEditing(false);
              setDiscover(!discover);
            }}
          >
            <Radar size={16} />
            <span className={tray.short}>{discover ? "提醒" : "线索"}</span>
          </button>
        )}
        <button
          disabled={busy}
          aria-pressed={quiet}
          aria-label={quiet ? "恢复提示" : "静音一小时"}
          title={quiet ? "恢复提示" : "静音一小时"}
          onClick={() => save(quiet ? { action: "resume" } : { action: "quiet", minutes: 60 })}
        >
          <BellOff size={16} />
        </button>
        <button
          disabled={busy}
          aria-expanded={editing}
          aria-label="偏好"
          title="提醒偏好"
          onClick={() => {
            setDiscover(false);
            setPreparing(false);
            setEditing(!editing);
          }}
        >
          <SlidersHorizontal size={16} />
        </button>
        <button
          disabled={busy || inbox.isFetching}
          onClick={() => void inbox.refetch()}
          title="刷新个人提醒"
          aria-label="刷新个人提醒"
        >
          <RefreshCw size={15} />
        </button>
      </div>
      {policy.settings.quiet_start && (
        <p className="font-mono-num text-ink2">
          每日免打扰 · 北京 {policy.settings.quiet_start} — {policy.settings.quiet_end}
        </p>
      )}
      {quiet && <p className="text-ink2">免打扰至 {localTime(policy.quiet_until)}，记录照常保留。</p>}
      {editing && (
        <AlertPreferences
          key={policy.revision}
          policy={policy}
          save={(settings) => save({ action: "configure", settings })}
          close={() => setEditing(false)}
          busy={busy}
        />
      )}
      {change.isError && (
        <p role="alert" className="text-gold">
          {change.error instanceof ApiError && change.error.status === 409
            ? change.error.message || "设置已更新，请重新核对。"
            : "未能保存操作，请稍后重试。"}
        </p>
      )}
      {discover && market === "CN_A" ? (
        <DiscoveryFeed />
      ) : (
        <>
          {(policy.away_from || check) && (
            <section className={check ? "" : "space-y-1 rounded-card bg-optic/10 px-3 py-2"}>
              {policy.away_from && (
                <>
                  <div className="flex flex-wrap items-center gap-x-1.5 gap-y-1">
                    <button className="mr-auto font-semibold text-optic" onClick={() => setView("away")}>
                      {away ? "离席中" : "离席摘要"} · {main.away_total} 组记录{" "}
                      <ArrowUpRight size={12} className="inline" />
                    </button>
                    {away && <span className="text-ink2">提醒静音中</span>}
                    {!away &&
                      main.away_counts &&
                      ([1, 2, 3, 4] as const).map((n) =>
                        main.away_counts?.[n] ? (
                          <span key={n} className={"rounded-full bg-panel/80 px-2 py-0.5 " + tones[n]}>
                            {priority[n]} <b className="font-mono-num">{main.away_counts[n]}</b>
                          </span>
                        ) : null
                      )}
                  </div>
                  <p className="font-mono-num text-[11px] text-ink2">
                    {localTime(policy.away_from)} 至 {away ? "现在" : localTime(policy.away_until)}
                  </p>
                </>
              )}
              {market === "CN_A" && main.coverage && (check || policy.away_from) && (
                <AwayCoverage
                  key={policy.away_from ?? "prepare"}
                  coverage={main.coverage}
                  prepare={check}
                  busy={busy || inbox.isFetching || inbox.isError}
                  cancel={() => setPreparing(false)}
                  start={() => save({ action: "away", scope: main.coverage?.scope })}
                />
              )}
              {market === "US" && (preparing || policy.away_from) && (
                <NightWatch
                  policy={policy}
                  busy={busy}
                  cancel={() => setPreparing(false)}
                  start={(scope) => save({ action: "away", scope, acknowledge: true })}
                />
              )}
            </section>
          )}
          {!check && (
            <>
              <div className="flex flex-wrap items-center gap-1">
                <div className={css.segments}>
                  {(Object.keys(views) as View[])
                    .filter((k) => k !== "away" || policy.away_from)
                    .map((k) => (
                      <button aria-pressed={current === k} key={k} onClick={() => setView(k)}>
                        {views[k]}
                      </button>
                    ))}
                </div>
                {!!unread.length && (
                  <button
                    className="desk-button ml-auto !text-optic"
                    disabled={busy}
                    onClick={() => save({ action: "read", event_ids: unread.slice(0, 100).map((r) => r.id) })}
                  >
                    <CheckCheck size={13} />
                    已读 {Math.min(100, unread.length)}
                  </button>
                )}
              </div>
              {market === "CN_A" && (current === "all" || current === "unread") && (
                <TrackingUpdates close={() => desk().closeNotificationDrawer()} />
              )}
              {inbox.isError && <p className="text-gold">未取得最新记录，请刷新后核对。</p>}
              {!items.length && (
                <div className="space-y-1 rounded-xl bg-subtle p-4 text-ink2">
                  <p className="font-medium text-ink1">
                    {current === "away" ? "这段时间没有可核实的触发" : "暂无符合筛选的提醒"}
                  </p>
                  <p>
                    个人风险和已确认计划可主动提示。主线变化和普通行情只进入摘要。未特别标注的时间均为北京时间。
                  </p>
                </div>
              )}
              {items.map((item) => (
                <Entry key={item.id} item={item} save={save} open={open} disabled={busy} />
              ))}
              {inbox.hasNextPage && (
                <button
                  className="desk-button w-full"
                  disabled={inbox.isFetchingNextPage}
                  onClick={() => void inbox.fetchNextPage()}
                >
                  查看更早记录 <ChevronDown size={13} />
                </button>
              )}
            </>
          )}
        </>
      )}
    </div>
  );
}
