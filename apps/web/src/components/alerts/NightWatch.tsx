"use client";

import type { OmitApiFields } from "@/lib/contractFields";
import type { ApiNightWatch } from "@pgc-ai/api-contract";
import { useQuery } from "@tanstack/react-query";
import { Moon, RefreshCw } from "lucide-react";
import Link from "next/link";
import { labelThreshold } from "../us/ruleInput";
import { useTerminalStore, useAuthStore } from "@/stores/useTerminalStore";
import { request } from "@/lib/httpClient";
import type { CheckInterval } from "./checkWindows";
import { CheckBands } from "./CheckBands";
import { localTime, type Policy } from "./memberAlerts";
import css from "@/components/trade/TradeDesk.module.css";

type Night = OmitApiFields<ApiNightWatch, "intervals"> & { intervals: CheckInterval[] };
export type NightCoverage = Pick<Night, "rules" | "expected" | "limited" | "intervals"> &
  Partial<Pick<Night, "changed" | "current_count">>;
type Props = { policy: Policy; start: (scope: string) => void; busy: boolean; cancel: () => void };

export function NightWatch({ policy, start, busy, cancel }: Props) {
  const owner = useAuthStore((s) => s.authUser?.user_id);
  const token = useAuthStore((s) => s.accessToken);
  const close = useTerminalStore((s) => s.closeNotificationDrawer);
  const preparing = !policy.away_from;
  const active = policy.away_from && !policy.away_until;
  const query = useQuery({
    queryKey: ["us-night", owner, policy.revision],
    retry: false,
    refetchInterval: active ? 60_000 : false,
    enabled: !!owner && !!token,
    queryFn: ({ signal }) => request<Night>("/monitor/us-night", { token, signal }),
  });
  const d = query.data;
  if (query.isError)
    return (
      <button className="desk-button text-gold" onClick={() => void query.refetch()}>
        检查未完成，重新核对
      </button>
    );
  if (!d)
    return (
      <p role="status" className="text-ink2">
        正在核对规则与到期日…
      </p>
    );
  if (policy.away_until) return <NightReview d={d} />;
  return (
    <section className="space-y-2 rounded-xl bg-rail p-3">
      <div className="flex items-center gap-2 font-medium text-ink1">
        <Moon size={14} className="text-optic" />
        {preparing ? "睡前检查" : "离席覆盖"} · {d.session}
        <button
          onClick={() => void query.refetch()}
          aria-label="更新检查"
          disabled={query.isFetching}
          className="desk-button ml-auto"
        >
          <RefreshCw size={13} />
        </button>
      </div>
      <p className="font-mono-num text-ink2">
        {d.trading ? "本场" : "下一场"}美东 {d.open?.slice(0, 16).replace("T", " ")} –{" "}
        {d.close?.slice(11, 16)}
        {d.dst ? " · 夏令时" : " · 冬令时"}
        <br />
        北京 {localTime(d.open).slice(0, -3)} – {localTime(d.close).slice(0, -3)}
      </p>
      {d.holdings.length > 0 && (
        <details open>
          <summary className="cursor-pointer text-gold">
            到期、七日内或未覆盖持仓 · {d.holdings.length} 腿
          </summary>
          {d.holdings.map((r, i) => (
            <Link
              key={i}
              href={"/us/review?account=actual&symbol=" + encodeURIComponent(r.symbol) + "&book=" + r.book_id}
              onClick={close}
              className="my-2 block break-words text-ink1 hover:text-optic"
            >
              <span className="font-mono-num break-all">{r.occ || r.symbol}</span> ·{" "}
              {r.side === "long" ? "多头" : "空头"}
              {r.pending ? " · 待结算" : r.expiry ? " · " + r.expiry + " 到期" : ""}
              {r.outside && " · 未覆盖"} ↗
            </Link>
          ))}
        </details>
      )}
      <NightReview d={d} preparing={preparing} />
      <p className="text-ink2">
        {preparing
          ? "常规交易时段内按已启用规则记录。期权按当前覆盖的前三个到期日检查。离席期间静音，返回后查看摘要。"
          : "每 15 分钟一个交易区间，至少一次有效检查才计入。未覆盖时无法判断是否触发。"}
        {preparing && (policy.settings.delayed_watch ? "已授权延迟观察，仅收进摘要。" : "延迟观察未开启。")}
      </p>
      {preparing && (
        <div className="flex gap-2">
          <button className={css.secondary} disabled={busy} onClick={cancel}>
            取消
          </button>
          <button
            className={css.primary}
            disabled={busy || query.isFetching || !d.scope}
            onClick={() => start(d.scope)}
          >
            {d.rules.length ? "确认离席盯盘" : "仅开启离席静音"}
          </button>
        </div>
      )}
    </section>
  );
}

export function NightReview({ d, preparing = false }: { d: NightCoverage; preparing?: boolean }) {
  const count = d.rules.filter((r) => r.seen > 0).length;
  return (
    <>
      {!preparing && (
        <p className="text-optic">
          {d.expected
            ? "有检查记录 " + count + " / " + d.rules.length + " 条 · " + d.expected + " 个交易区间"
            : "离席期间暂无可核对的常规交易时段"}
        </p>
      )}
      {d.changed && (
        <p className="text-gold">
          离席后规则有变化，以下按离席时的 {d.rules.length} 条列出。当前启用 {d.current_count} 条。
        </p>
      )}
      {d.limited && <p className="text-gold">覆盖检查只保留最近三天，更早时段无法核对。</p>}
      {d.rules.length ? (
        <details open={preparing}>
          <summary className="cursor-pointer font-semibold">核对 {d.rules.length} 条已启用规则</summary>
          {!preparing && (
            <p className="text-ink2">每 15 分钟一段，至少一次有效检查才计入。检查时间为北京时间。</p>
          )}
          <ul className="max-h-64 space-y-2 overflow-auto pt-2">
            {d.rules.map((r) => (
              <li className="break-words" key={r.rule_id}>
                <b className="font-mono-num break-all">{r.symbol}</b> · {r.rule_label}
                {r.rule_type && (
                  <span className="font-mono-num text-ink1"> {labelThreshold(r.rule_type, r.threshold)}</span>
                )}
                {r.confirmed_plan && <span className="block text-optic">关联已确认计划</span>}
                {r.issue && <p className="text-gold">{r.issue}</p>}
                {r.latest && (
                  <p className="font-mono-num text-ink2">
                    最近检查 {localTime(r.latest)}
                    {r.delayed && " · 延迟"}
                  </p>
                )}
                {!preparing && d.expected > 0 && (
                  <div className="flex items-center gap-2 text-ink2">
                    {!r.checks && (
                      <div className="h-1 flex-1 overflow-hidden rounded bg-subtle">
                        <div
                          className="h-full rounded bg-optic"
                          style={{ width: (100 * r.seen) / d.expected + "%" }}
                        />
                      </div>
                    )}
                    <span className="font-mono-num">
                      {r.seen}/{d.expected} 区间
                    </span>
                  </div>
                )}
                {!preparing && r.checks && <CheckBands intervals={d.intervals} checks={r.checks} />}
              </li>
            ))}
          </ul>
        </details>
      ) : (
        <p className="text-gold">暂无已启用规则。未设置的持仓不会自动触发提醒。</p>
      )}
    </>
  );
}
