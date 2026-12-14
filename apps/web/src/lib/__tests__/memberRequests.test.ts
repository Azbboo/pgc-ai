import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useAuthStore } from "@/stores/useAuthStore";
import { adminRequest } from "../adminApi";
import { consumeSsePost } from "../tradingAgentApi";
import { request, silentRefreshAccessToken } from "../httpClient";

const member = (id: string) => ({ user_id: id, username: id, display_name: id, role: "admin" });
const signIn = (id: string) => useAuthStore.getState().setAuth(member(id), "test-" + id);
const expired = () => new Response(null, { status: 401 });
const renewed = (id: string) => Response.json({ user: member(id), access_token: "next-" + id });

describe("多窗口切换账号", () => {
  beforeEach(() => signIn("one"));
  afterEach(() => {
    vi.unstubAllGlobals();
    useAuthStore.getState().clearAuth();
  });

  it.each(["record", "admin", "study"])(
    "does not move a pending %s to another member after refresh",
    async (kind) => {
      const send = vi.fn().mockResolvedValueOnce(expired()).mockResolvedValueOnce(renewed("two"));
      vi.stubGlobal("fetch", send);
      const action =
        kind === "record"
          ? request("/user/trades", { method: "POST" })
          : kind === "admin"
            ? adminRequest("/admin/settings", { method: "PUT" })
            : consumeSsePost("/question", {}, null, vi.fn());
      await expect(action).rejects.toMatchObject({ status: 401 });
      expect(send).toHaveBeenCalledTimes(2);
      expect(useAuthStore.getState().authUser).toBeNull();
    }
  );

  it.each([200, 401])("ignores a late %s response without signing out the next member", async (status) => {
    const send = vi.fn(async () => {
      signIn("two");
      return Response.json({ value: 1 }, { status });
    });
    vi.stubGlobal("fetch", send);
    await expect(request("/user/trades")).rejects.toMatchObject({ status: 409 });
    expect(send).toHaveBeenCalledTimes(1);
    expect(useAuthStore.getState().authUser?.user_id).toBe("two");
  });

  it("ignores an older refresh after a logout and a new login of the same member", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        useAuthStore.getState().clearAuth();
        signIn("one");
        return renewed("one");
      })
    );
    await expect(silentRefreshAccessToken()).resolves.toBeNull();
    expect(useAuthStore.getState().accessToken).toBe("test-one");
  });

  it("never retries a guest write after login", async () => {
    useAuthStore.getState().clearAuth();
    const send = vi.fn().mockResolvedValueOnce(expired()).mockResolvedValueOnce(renewed("two"));
    vi.stubGlobal("fetch", send);
    await expect(request("/user/trades", { method: "POST" })).rejects.toMatchObject({ status: 401 });
    expect(send).toHaveBeenCalledTimes(1);
  });
});
