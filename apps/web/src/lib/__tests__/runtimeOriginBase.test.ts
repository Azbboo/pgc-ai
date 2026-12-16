import { afterEach, describe, expect, it, vi } from "vitest";
import { resolveStreamBase, resolveWsBase } from "@/lib/api";
import { resolveUsWsUrl } from "@/lib/usApi";

const localWs = "ws://localhost:8000/ws/v1";
const localStream = "http://127.0.0.1:8000/api/v1";
const secure = new URL("https://desk.example.org:8443/watch");
afterEach(() => vi.unstubAllGlobals());

describe("看盘连接地址", () => {
  it.each(["localhost", "127.0.0.1", "[::1]", "::1"])("本机 %s 保留直连端口", (hostname) => {
    const loc = { protocol: "http:", hostname, host: hostname + ":3100" };
    expect(resolveWsBase(localWs + "///", loc)).toBe(localWs);
    expect(resolveUsWsUrl(resolveWsBase(localWs, loc))).toBe("ws://localhost:8000/ws/us/options");
    expect(resolveStreamBase(localStream + "/", loc)).toBe(localStream);
    expect(resolveWsBase("", loc)).toBe("");
  });

  it.each(["", "  ", "ws://localhost:8000/ws/v1/", "ws://[::1]:8000/ws/v1", "ws://127.0.0.1/ws/v1"])(
    "公网加密页面替换本机地址 %s 并保留页面端口", (configured) => {
      const base = resolveWsBase(configured, secure);
      expect(base).toBe("wss://desk.example.org:8443/ws/v1");
      expect(resolveUsWsUrl(base)).toBe("wss://desk.example.org:8443/ws/us/options");
      expect(resolveStreamBase(configured.replace("ws:", "http:"), secure)).toBe("/api/v1");
    }
  );

  it("自动读取公网地址并保留非加密协议", () => {
    vi.stubGlobal("window", { location: new URL("http://192.0.2.20:8080/") });
    expect(resolveWsBase(localWs)).toBe("ws://192.0.2.20:8080/ws/v1");
    expect(resolveStreamBase(localStream)).toBe("/api/v1");
  });

  it("保留独立行情域名、相对路径及非网页地址", () => {
    const ws = "wss://quotes.example.org/desk/ws/v1";
    expect(resolveWsBase(ws + "///", secure)).toBe(ws);
    expect(resolveUsWsUrl(ws + "/?test=1")).toBe("wss://quotes.example.org/desk/ws/us/options");
    expect(resolveStreamBase("https://chat.example.org/api/v1/", secure)).toBe("https://chat.example.org/api/v1");
    expect(resolveStreamBase("/custom/", secure)).toBe("/custom");
    expect(resolveWsBase(localWs, new URL("file:///tmp/app"))).toBe(localWs);
    expect(resolveStreamBase(localStream)).toBe(localStream);
  });
});
