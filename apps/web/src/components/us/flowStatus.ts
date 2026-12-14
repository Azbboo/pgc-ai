import type { ApiUsFlowEventItem } from "@pgc-ai/api-contract";
import { aged, marketStatus } from "./usMarketState";
import { easternStamp } from "./usSession";

type Event = Pick<ApiUsFlowEventItem, "ts" | "source_mode" | "delay_minutes" | "is_delayed">;

/** An old trade remains useful evidence. It says nothing about the current feed. */
export function flowStatus(items: readonly Event[], now: number) {
  if (!items.length) return "暂无异动";
  const recent = items.reduce((a, b) => ((Date.parse(b.ts) || 0) > (Date.parse(a.ts) || 0) ? b : a));
  const stamp = easternStamp(recent.ts);
  if (!stamp) return "事件时间待核";
  const current = aged(recent, Date.parse(recent.ts), now);
  const status = marketStatus(current);
  const kind = status === "历史快照" ? "历史异动" : status;
  return kind + " · 最近 " + stamp.slice(5, 16) + " 美东";
}
