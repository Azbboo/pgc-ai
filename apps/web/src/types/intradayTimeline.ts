import type { ApiStrategyTimelineItem } from "@pgc-ai/api-contract";

export type {
  ApiIntradayTimelineMeta as IntradayTimelineMeta,
  ApiIntradayTrace as IntradayTrace,
  ApiStrategyTimelineItem as StrategyTimelineItem,
  ApiStrategyTimelineResponse as StrategyTimelineResponse,
  ApiStrategyTrailEntry as StrategyTrailEntry,
  ApiTimelineEvent as TimelineEvent,
  ApiTimelineSectorScope as TimelineSectorScope,
  ApiTimelineSegment as TimelineSegment,
  ApiTimelineSummary as TimelineSummary,
} from "@pgc-ai/api-contract";

export type TimelineStatus = ApiStrategyTimelineItem["status"];
export type TimelineFilter = "ALL" | TimelineStatus;
export type TimelineSort = "latest_first" | "earliest_first" | "after_pct" | "peak_pct";
