import { useEffect } from "react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { useAuctionRefresh } from "../useAuctionRefresh";

vi.mock("react", () => ({ useEffect: vi.fn(), useRef: (current: unknown) => ({ current }) }));

const at = (time: string) => new Date(`2026-12-04T${time}+08:00`);
const refresh = vi.fn(async () => undefined);
let dispose: ReturnType<Parameters<typeof useEffect>[0]>;
let doc: EventTarget & { visibilityState: string };

beforeEach(() => {
  vi.useFakeTimers();
  doc = Object.assign(new EventTarget(), { visibilityState: "visible" });
  vi.stubGlobal("document", doc);
  vi.stubGlobal("window", Object.assign(new EventTarget(), { setTimeout, clearTimeout }));
  vi.mocked(useEffect).mockImplementation((effect) => { dispose = effect(); });
});
afterEach(() => {
  dispose?.();
  refresh.mockClear();
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

it("午休只检查时钟，恢复可见时补刷，离开时销毁所有监听", async () => {
  vi.setSystemTime(at("11:31:00"));
  useAuctionRefresh("", false, refresh);
  await vi.advanceTimersByTimeAsync(88 * 60_000 - 1);
  expect(refresh).not.toHaveBeenCalled();
  await vi.advanceTimersByTimeAsync(1);
  expect(refresh).toHaveBeenCalledTimes(1);
  doc.visibilityState = "hidden";
  doc.dispatchEvent(new Event("visibilitychange"));
  await vi.advanceTimersByTimeAsync(30_000);
  expect(refresh).toHaveBeenCalledTimes(1);
  doc.visibilityState = "visible";
  doc.dispatchEvent(new Event("visibilitychange"));
  await vi.advanceTimersByTimeAsync(30_000);
  expect(refresh).toHaveBeenCalledTimes(3);
  dispose?.();
  doc.dispatchEvent(new Event("visibilitychange"));
  window.dispatchEvent(new Event("online"));
  expect(vi.getTimerCount()).toBe(0);
  expect(refresh).toHaveBeenCalledTimes(3);
});

it("竞价十秒，开盘十五秒，盘后即停", async () => {
  vi.setSystemTime(at("09:29:50"));
  useAuctionRefresh("", false, refresh);
  await vi.advanceTimersByTimeAsync(24_999);
  expect(refresh).toHaveBeenCalledTimes(1);
  await vi.advanceTimersByTimeAsync(1);
  expect(refresh).toHaveBeenCalledTimes(2);
});

it("跨过收盘核对点只补拉一次，随后停止轮询", async () => {
  vi.setSystemTime(at("15:04:10"));
  useAuctionRefresh("", false, refresh);
  await vi.advanceTimersByTimeAsync(49_999);
  expect(refresh).toHaveBeenCalledTimes(1);
  await vi.advanceTimersByTimeAsync(1);
  expect(refresh).toHaveBeenCalledTimes(2);
  await vi.advanceTimersByTimeAsync(3600_000);
  expect(refresh).toHaveBeenCalledTimes(2);
});

it("盘后打开无需额外补拉", async () => {
  vi.setSystemTime(at("15:05:00"));
  useAuctionRefresh("", false, refresh);
  await vi.advanceTimersByTimeAsync(120_000);
  expect(refresh).not.toHaveBeenCalled();
});

it("历史回看不启动定时器", () => {
  useAuctionRefresh("2026-12-03", false, refresh);
  expect(vi.getTimerCount()).toBe(0);
});
