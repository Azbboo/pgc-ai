import { afterEach, describe, expect, it, vi } from "vitest";
import { useAuthStore } from "@/stores/useAuthStore";
import { openChannels, saveMemberList } from "../memberChanges";

const session = (id: string) =>
  useAuthStore
    .getState()
    .setAuth({ user_id: id, username: id, display_name: id, role: "trader" }, "session-" + id);
const change = () => saveMemberList("/watchlist", { method: "POST", token: "session-a" });
afterEach(() => {
  openChannels.clear();
  vi.unstubAllGlobals();
  useAuthStore.getState().clearAuth();
});

describe("personal list updates", () => {
  it("broadcasts a refresh hint after a confirmed write and sends no member data", async () => {
    session("a");
    const postMessage = vi.fn();
    openChannels.set("a", { postMessage } as unknown as BroadcastChannel);
    const fetcher = vi
      .fn()
      .mockResolvedValueOnce(Response.json({ rows: [] }))
      .mockResolvedValueOnce(Response.json({ detail: "变更未保存" }, { status: 409 }));
    vi.stubGlobal("fetch", fetcher);
    await expect(change()).resolves.toEqual({ rows: [] });
    await expect(change()).rejects.toThrow();
    expect(postMessage.mock.calls).toEqual([["book"]]);
  });
  it("rejects a stale caller and never applies or publishes a response across account changes", async () => {
    const fetcher = vi.fn(async () => {
      session("b");
      return Response.json({ rows: [] });
    });
    vi.stubGlobal("fetch", fetcher);
    await expect(change()).rejects.toThrow();
    expect(fetcher).not.toHaveBeenCalled();
    session("a");
    const postMessage = vi.fn();
    openChannels.set("a", { postMessage } as unknown as BroadcastChannel);
    await expect(change()).rejects.toThrow("账户已切换");
    expect(postMessage).not.toHaveBeenCalled();
  });
});
