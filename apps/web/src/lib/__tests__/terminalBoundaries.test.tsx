import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import config from "../../../next.config";
import Layout from "@/app/(terminal)/layout";

vi.mock("next/navigation", () => ({
  useSearchParams: () => {
    throw new Promise(() => {});
  },
}));
vi.mock("@/components/auth/PrivateWorkspaceGate", () => ({
  PrivateWorkspaceGate: ({ children }: React.PropsWithChildren) => children,
}));
vi.mock("@/components/layout/TerminalShell", () => ({
  TerminalShell: () => {
    throw new Promise(() => {});
  },
}));

beforeEach(() => {
  vi.stubGlobal("React", React);
});
afterEach(() => {
  vi.unstubAllGlobals();
});

it("工作台在等待地址参数时可以独立预渲染", () => {
  expect(renderToStaticMarkup(<Layout>{null}</Layout>)).toContain('role="status"');
});

it("所有路径应用安全响应头", async () => {
  expect(await config.headers?.()).toContainEqual({
    source: "/:path*",
    headers: expect.arrayContaining([
      { key: "X-Content-Type-Options", value: "nosniff" },
      { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
      { key: "X-Frame-Options", value: "SAMEORIGIN" },
    ]),
  });
});
