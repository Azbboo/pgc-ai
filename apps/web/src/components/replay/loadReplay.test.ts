import { beforeEach, describe, expect, it, vi } from "vitest";
import { request } from "@/lib/httpClient";
import { loadReplay } from "./loadReplay";

vi.mock("@/lib/httpClient", () => ({ request: vi.fn() }));
const dates = ["2026-11-20", "2026-11-23"];
const pool = ["600519.SH", "000001.SZ"];
const entry = { focus: pool[0], day: dates[1], period: 1 as const };
const signal = new AbortController().signal;
const read = vi.mocked(request);
const params = (i: number) => new URL(String(read.mock.calls[i][0]), "http://localhost").searchParams;

describe("回放入口的时间范围", () => {
  beforeEach(() => { read.mockReset(); });
  it("成交日入口从首次读取即限定日期，补入指定标的时保持同一截止日", async () => {
    read.mockResolvedValue({ dates, stocks: [{ symbol: pool[1] }] });
    await loadReplay({ ...entry, pool: [] }, signal);
    expect(read).toHaveBeenCalledTimes(2);
    expect(params(0).get("as_of")).toBe(entry.day);
    expect(params(1).get("as_of")).toBe(entry.day);
    expect(params(1).get("symbols")).toBe(pool.join(","));
    expect(read.mock.calls[0][1]).toEqual({ signal });
  });
  it("按历史选股结果回放，第一次读取就带上股票池和截止日", async () => {
    read.mockResolvedValueOnce({ dates, stocks: [] });
    await loadReplay({ ...entry, pool, cutoff: true }, signal);
    expect(read).toHaveBeenCalledTimes(1);
    expect(params(0).get("symbols")).toBe(pool.join(","));
    expect(params(0).get("as_of")).toBe(entry.day);
  });
  it("笔记中的观察池优先，超出最近窗口时回到存档日", async () => {
    read.mockResolvedValueOnce({ dates: ["2026-12-04"], stocks: [] }).mockResolvedValueOnce({ dates, stocks: [] });
    const result = await loadReplay({ ...entry, pool }, signal);
    expect(params(0).get("symbols")).toBe(pool.join(","));
    expect(params(1).get("symbols")).toBe(pool.join(","));
    expect(params(1).get("as_of")).toBe(entry.day);
    expect(result.dates).toEqual(dates);
  });
});
