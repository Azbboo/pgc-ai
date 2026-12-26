"use client";

import { isSubthemeCode, marketLabel } from "@/lib/crossMarketApi";
import { localTime, type Action, type InboxItem } from "./memberAlerts";

const easternDate = new Intl.DateTimeFormat("en-CA", {
  timeZone: "America/New_York",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
});
const easternClock = new Intl.DateTimeFormat("en-GB", {
  timeZone: "America/New_York",
  hourCycle: "h23",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
});

function easternStamp(raw?: string | null) {
  if (!raw || !/(?:Z|[+-]\d\d:?\d\d)$/i.test(raw)) return "";
  const instant = new Date(raw);
  if (!Number.isFinite(instant.getTime())) return "";
  return `${easternDate.format(instant)} ${easternClock.format(instant)}`;
}

export const priority = { 1: "个人风险", 2: "确认计划", 3: "主线变化", 4: "一般动态" };
export const tones = { 1: "text-statusDanger", 2: "text-gold", 3: "text-optic", 4: "text-ink2" };

export function Entry({
  item,
  open,
  save,
  disabled,
}: {
  item: InboxItem;
  open: (a: InboxItem) => void;
  save?: (a: Action) => void;
  disabled?: boolean;
}) {
  const subtheme = isSubthemeCode(item.sector);
  const ids = { event_ids: [item.id] };
  return (
    <article className="space-y-2 rounded-xl bg-subtle p-3">
      <button className="block w-full space-y-1 text-left" onClick={() => open(item)}>
        <span className="flex flex-wrap items-center gap-x-2 gap-y-1">
          {!item.read && !item.snoozed && <i className="h-1.5 w-1.5 rounded-full bg-optic" />}
          <b className={tones[item.priority]}>
            {item.source === "ignition" ? "赛道初动" : item.source === "research_job"
              ? "投研任务"
              : item.source === "research"
                ? "论点复核"
                : priority[item.priority]}
          </b>
          <span className="min-w-16 flex-1 truncate">{subtheme ? marketLabel(item.name, "细分赛道") : item.name}</span>
          <time className="ml-auto font-mono-num text-[11px] text-ink2">{localTime(item.last_at)}</time>
        </span>
        <span className="block break-words text-pretty font-mono-num tabular-nums">{subtheme ? marketLabel(item.message) : item.message}</span>
        {item.market_time && (
          <span className="font-mono-num block text-[11px] text-ink2">
            行情美东 {easternStamp(item.market_time)}
            <br />
            接收北京 {localTime(item.triggered_at)}
          </span>
        )}
        {item.scenario && <span className="block text-ink2">触发时情景　{item.scenario} · 查看当前计划</span>}
        {item.hits > 1 && (
          <span className="block text-ink2">
            首次 {localTime(item.first_at)} · 合并 {item.hits} 次观测
          </span>
        )}
        {item.snoozed && <span className="block text-gold">{localTime(item.snooze_until)} 后回到未读</span>}
      </button>
      {save && (
        <fieldset className="flex flex-wrap items-center gap-1" disabled={disabled}>
          {!item.read && (
            <button className="desk-button !text-optic" onClick={() => save({ ...ids, action: "read" })}>
              已读
            </button>
          )}
          <button
            className="desk-button"
            onClick={() =>
              save(item.snoozed ? { ...ids, action: "resume" } : { ...ids, action: "later", minutes: 15 })
            }
          >
            {item.snoozed ? "现在处理" : "15 分钟后"}
          </button>
          {(["useful", "noise"] as const).map((k) => (
            <button
              key={k}
              aria-pressed={item.feedback === k}
              className="desk-button"
              onClick={() => save({ ...ids, action: item.feedback === k ? "clear" : k })}
            >
              {k === "useful" ? "有用" : "干扰"}
            </button>
          ))}
        </fieldset>
      )}
    </article>
  );
}
