import { expect, it } from "vitest";
import type { ApiUsFlowEventItem } from "@pgc-ai/api-contract";
import { direction, groupFlows } from "../flowGroups";

it("异动聚合按美东日、来源拆组并去重，只对逐笔保留盘口位置", () => {
  const e = {
    underlying: "NVDA",
    event_id: "a",
    ts: "2026-07-11T00:01:00Z",
    size: 100,
    notional_usd: 12500,
    option_type: "call",
    aggressor: "SNAPSHOT_DELTA",
  } as ApiUsFlowEventItem;
  const groups = groupFlows(
    [
      e,
      e,
      { ...e, event_id: "b", option_type: "put" },
      { ...e, event_id: "c", aggressor: "BUY_ASK" },
      { ...e, event_id: "d", ts: "2026-07-11T04:10:00Z" },
    ],
    "underlying"
  );
  expect(groups).toHaveLength(3);
  expect(groups[0]).toMatchObject({
    premium: 25000,
    calls: 12500,
    origin: "快照估算",
    day: "2026-07-10",
    count: 200,
  });
  expect(direction(e)).toBe("方向待核");
});
