import fs from "node:fs";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { isReadOnlySession, memberUserId } from "../authSession";
import { stockIntent } from "../stockIntents";
import { updateStockList } from "../stockLists";
import { useAuthStore, useTerminalStore } from "@/stores/useTerminalStore";

const WEB_SRC = path.resolve(__dirname, "../..");

function collectProdFiles(dir: string, out: string[] = []): string[] {
  for (const entry of fs.readdirSync(dir, { withFileTypes: true })) {
    const full = path.join(dir, entry.name);
    if (entry.isDirectory()) {
      if (entry.name === "__tests__") continue;
      collectProdFiles(full, out);
    } else if (/\.(ts|tsx)$/.test(entry.name) && !entry.name.includes(".test.")) {
      out.push(full);
    }
  }
  return out;
}

describe("authSession read-only guard and guest write protection", () => {
  beforeEach(() => {
    useTerminalStore.setState(useTerminalStore.getInitialState());
    useAuthStore.getState().clearAuth();
  });

  afterEach(() => {
    useAuthStore.getState().clearAuth();
    vi.restoreAllMocks();
  });

  it("classifies guest, empty, missing-token, and demo sessions as read-only", () => {
    expect(isReadOnlySession(null)).toBe(true);
    expect(isReadOnlySession(undefined)).toBe(true);
    expect(isReadOnlySession("")).toBe(true);
    expect(isReadOnlySession("   ")).toBe(true);
    expect(isReadOnlySession("user-demo-trader")).toBe(true);
    expect(isReadOnlySession({ user_id: "user-demo-trader" })).toBe(true);
    expect(isReadOnlySession({ user_id: "trader-1" }, null)).toBe(true);
    expect(isReadOnlySession({ user_id: "trader-1" }, "")).toBe(true);
    expect(isReadOnlySession("trader-1", "valid-token")).toBe(false);
    expect(isReadOnlySession({ user_id: "trader-1" })).toBe(false);

    expect(memberUserId(null)).toBe("");
    expect(memberUserId("user-demo-trader")).toBe("");
    expect(memberUserId("trader-1", null)).toBe("");
    expect(memberUserId("trader-1", "tok")).toBe("trader-1");
    expect(memberUserId({ user_id: "trader-2" })).toBe("trader-2");
  });

  it("blocks guest and demo-trader writes via GuestLoginGateModal while allowing authenticated members", async () => {
    stockIntent("plan", "600519.SH");
    expect(useTerminalStore.getState().guestAuthGate?.reason).toContain("登录个人账户");
    expect(useTerminalStore.getState().planDraft).toBeNull();

    useTerminalStore.getState().closeGuestAuthGate();
    useAuthStore.getState().setAuth(
      { user_id: "user-demo-trader", username: "trader", display_name: "演示", role: "trader" },
      "demo-token"
    );
    stockIntent("plan", "600519.SH");
    expect(useTerminalStore.getState().guestAuthGate?.reason).toContain("登录个人账户");
    expect(useTerminalStore.getState().planDraft).toBeNull();

    useTerminalStore.getState().closeGuestAuthGate();
    await updateStockList("watch", "600519.SH", "贵州茅台");
    expect(useTerminalStore.getState().guestAuthGate?.reason).toContain("登录后可以保存自选");

    useTerminalStore.getState().closeGuestAuthGate();
    useAuthStore.getState().setAuth(
      { user_id: "member-42", username: "alpha", display_name: "实战员", role: "trader" },
      "member-token"
    );
    stockIntent("plan", "600519.SH");
    expect(useTerminalStore.getState().guestAuthGate).toBeNull();
    expect(useTerminalStore.getState().planDraft).toEqual({ owner: "member-42", symbol: "600519.SH" });
  });

  it("keeps the legacy demo ID isolated exclusively inside lib/authSession.ts across production web source", () => {
    const matches = collectProdFiles(WEB_SRC)
      .filter((file) => fs.readFileSync(file, "utf-8").includes("user-demo-trader"))
      .map((file) => path.relative(WEB_SRC, file));
    expect(matches).toEqual(["lib/authSession.ts"]);
  });
});
