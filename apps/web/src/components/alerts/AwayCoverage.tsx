"use client";

import { ArrowUpRight, BellOff } from "lucide-react";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { CheckBands } from "./CheckBands";
import { localTime, type Coverage } from "./memberAlerts";
import { fmtPrice } from "@/lib/formatters";

const names = {
  PRICE_BELOW: "股价 ≤ ",
  PRICE_ABOVE: "股价 ≥ ",
  STOP_LOSS: "防守 ≤ ",
  PCT_SURGE: "涨幅 ≥ ",
  VOL_SPIKE: "量比 ≥ ",
};

export function AwayCoverage({
  coverage,
  prepare,
  start,
  cancel,
  busy,
}: {
  coverage: Coverage;
  prepare?: boolean;
  busy?: boolean;
  start?: () => void;
  cancel?: () => void;
}) {
  const { rules, limited, unconfirmed_calendar, additional, minutes, expected, legacy } = coverage;
  const reached = rules.filter((r) => r.seen > 0).length;
  const partial = rules.filter((r) => r.seen < expected).length;
  const changed = rules.filter((r) => r.changed).length;
  function manage(symbol?: string) {
    const st = useTerminalStore.getState();
    st.closeNotificationDrawer();
    st.openFullWatch(symbol, { rightTab: "rules" });
  }

  if (legacy) return <p className="text-ink2">该次离席没有保存规则清单，仍可查看触发记录。</p>;
  return (
    <section
      className={prepare ? "space-y-2 rounded-subtle bg-subtle/90 p-3 text-ink2" : "space-y-1 text-ink2"}
      aria-label={prepare ? "离席前核对" : "离席检查范围"}
    >
      {prepare && (
        <div className="flex flex-wrap items-center justify-between gap-1 text-ink1">
          <strong>
            离席前核对 · <b className="font-mono-num">{rules.length}</b> 条
          </strong>
          <button className="inline-flex min-h-7 items-center text-optic" onClick={() => manage()}>
            核对规则
            <ArrowUpRight size={13} />
          </button>
        </div>
      )}
      {!rules.length && <p className="text-gold">未启用到价、涨幅或量比提醒。自选和持仓不会自动设价。</p>}
      {!prepare && (
        <>
          {unconfirmed_calendar && <p className="text-gold">部分日期的交易日历待确认，对应时段未计入。</p>}
          {limited && (
            <p className="text-gold">仅有最近 {coverage.days} 天的检查明细。更早的触发记录仍可回看。</p>
          )}
          {!expected && !unconfirmed_calendar && <p>这段时间未经过常规交易时段。</p>}
          {((additional ?? 0) > 0 || changed > 0) && (
            <p className="text-gold">
              期间有 {changed} 条规则变动或暂停，新增或调整的 {additional ?? "—"} 条未计入初始清单。
            </p>
          )}
        </>
      )}
      {!!rules.length && (
        <details open={prepare}>
          <summary className="cursor-pointer text-optic">
            {prepare ? (
              "本次检查清单"
            ) : (
              <span className="inline-flex flex-wrap items-center gap-x-2">
                <span>逐条查看检查时段</span>
                {expected > 0 && (
                  <span className="text-ink2">
                    已核{" "}
                    <b className="font-mono-num text-ink1">
                      {reached}/{rules.length}
                    </b>{" "}
                    条{partial > 0 && <span className="text-gold"> · {partial} 条有缺口</span>}
                  </span>
                )}
              </span>
            )}
          </summary>
          {!prepare && expected > 0 && (
            <p>
              交易时段每 {minutes} 分钟一段，共 {expected} 段。每段至少一次有效检查才计入，段内可能遗漏波动。
            </p>
          )}
          <ol className="mt-2 max-h-[42dvh] space-y-1.5 overflow-auto pr-1">
            {rules.map((r, i) => (
              <li key={i}>
                <button
                  className="block w-full space-y-1 rounded-xl bg-panel px-3 py-2 text-left hover:bg-optic/10"
                  onClick={() => manage(r.symbol)}
                >
                  <span className="flex flex-wrap items-center justify-between gap-1 text-ink1">
                    <span>
                      {r.name} <span className="font-mono-num text-ink2">{r.symbol.split(".")[0]}</span>
                    </span>
                    <b>
                      {names[r.rule_type]}
                      <span className="font-mono-num">{fmtPrice(r.threshold)}</span>
                      {r.rule_type === "PCT_SURGE" ? "%" : r.rule_type === "VOL_SPIKE" ? " 倍" : " 元"}
                    </b>
                  </span>
                  {r.plan && <span className="text-optic">关联已确认计划</span>}
                  {r.changed && <span className="ml-1 text-gold">原规则已变化</span>}
                  {!prepare && expected > 0 && (
                    <>
                      <span className="flex items-center justify-between gap-2 text-[11px]">
                        {!r.checks && (
                          <span
                            aria-hidden
                            className="flex h-1.5 flex-1 overflow-hidden rounded-full bg-subtle"
                          >
                            <span
                              className="rounded-full bg-optic"
                              style={{ width: Math.min(100, (r.seen / expected) * 100) + "%" }}
                            />
                          </span>
                        )}
                        <span className="font-mono-num">
                          {r.seen} / {expected} 段
                        </span>
                      </span>
                      {r.latest && (
                        <span className="block text-[11px]">
                          最后核对 <time className="font-mono-num">{localTime(r.latest)}</time>
                        </span>
                      )}
                      {r.first_gap && (
                        <span className="block text-[11px] text-gold">
                          首个缺口从 <time className="font-mono-num">{localTime(r.first_gap)}</time> 开始
                        </span>
                      )}
                    </>
                  )}
                </button>
                {!prepare && r.checks && <CheckBands intervals={coverage.intervals} checks={r.checks} />}
              </li>
            ))}
          </ol>
        </details>
      )}
      {prepare && (
        <>
          <p>
            离席期间静音，已核实的触发会记入摘要。回来后可在任何已登录的设备查看。仅统计未暂停且在额度内的提醒。
          </p>
          <div className="flex items-center justify-end gap-3">
            <button onClick={cancel} disabled={busy} className="desk-button">
              取消
            </button>
            <button
              onClick={start}
              disabled={busy || !coverage.scope}
              className="inline-flex min-h-10 items-center gap-1.5 rounded-[5px] bg-optic px-4 font-semibold text-[var(--control-ink)] disabled:opacity-50"
            >
              <BellOff size={14} />
              {rules.length ? "确认离席盯盘" : "仅开启离席静音"}
            </button>
          </div>
        </>
      )}
    </section>
  );
}
