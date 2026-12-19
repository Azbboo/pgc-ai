import { readFileSync, readdirSync } from "node:fs";
import { resolve } from "node:path";
import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { GET, generateStaticParams } from "@/app/workspace-icon/[size]/route";
import {
  BRAND_P_APEX_PATH, BRAND_P_STEM_PATH, BRAND_P_FACET_PATH, BRAND_P_LOOP_PATH,
  BRAND_VIEWBOX, brandStemAxis, brandLoopAxis, paths,
} from "../brandPaths";
import { PgcBrandBadge, PgcBrandMark } from "../PgcBrandMark";
import { TerminalBootScreen, WorkspaceRouteSkeleton } from "../WorkspaceBootLoader";

vi.mock("next/og", () => ({
  ImageResponse: class extends Response {
    constructor(element: React.ReactElement, dimensions: { width: number; height: number }) {
      super(renderToStaticMarkup(element), { headers: { size: dimensions.width + "x" + dimensions.height } });
    }
  },
}));

const app = resolve(__dirname, "../../../app");
beforeEach(() => { vi.stubGlobal("React", React); });
afterEach(() => { vi.unstubAllGlobals(); });

function expectGeometry(svg: string) {
  expect(svg).toContain('viewBox="0 0 32 32"');
  expect(Array.from(svg.matchAll(/<path d="([^"]+)"/g), (m) => m[1])).toEqual(paths);
}

function expectGradients(mark: string) {
  const gradients = Array.from(mark.matchAll(/<linearGradient ([^>]+)>([\s\S]*?)<\/linearGradient>/g))
    .filter(([, attrs]) => attrs.includes("userSpaceOnUse"));
  expect(gradients).toHaveLength(2);
  [brandStemAxis, brandLoopAxis].forEach((axis, i) => {
    const [, attrs, stops] = gradients[i];
    for (const [attr, value] of Object.entries(axis)) expect(attrs).toContain(`${attr}="${value}"`);
    const id = attrs.match(/id="([^"]+)"/)?.[1];
    expect(mark).toContain(`fill="url(#${id})"`);
    expect(stops.match(/<stop /g)).toHaveLength(i === 0 ? 2 : 3);
    if (i === 1) expect(stops).toContain('offset="0.68"');
  });
}

describe("流光折带 P", () => {
  it("顶部竖笔和折带在 12.2 至 13.4 之间搭接，避免抗锯齿暗缝", () => {
    expect(BRAND_P_STEM_PATH).toContain("11.5 4H13.4V8.6H12.6V23.2");
    expect(BRAND_P_LOOP_PATH).toMatch(/^M12\.2 4H18\.4C.*8\.6H12\.2V4Z$/);
  });

  it("应用、单色徽标和浏览器图标共享四条路径", () => {
    expect(BRAND_VIEWBOX).toBe("0 0 32 32");
    expect(paths).toEqual([BRAND_P_STEM_PATH, BRAND_P_FACET_PATH, BRAND_P_LOOP_PATH, BRAND_P_APEX_PATH]);
    for (const d of paths) expect(d).toMatch(/^M[\d. HVLCMZ]+Z$/);
    const icon = readFileSync(resolve(app, "icon.svg"), "utf8");
    expectGeometry(icon);
    expect(icon).toContain('rx="7"');
    expectGradients(icon);
    const tokens = readFileSync(resolve(app, "tokens.css"), "utf8");
    for (const color of ["#2563eb", "#0f172a", "#b45309", "#38bdf8", "#eef2f8", "#f59e0b"]) {
      expect(tokens).toMatch(new RegExp("--brand-(start|mid|end): " + color));
    }
    expect(icon).not.toMatch(/#F23645/i);
    for (const color of ["#08090c", "#243044", "#38BDF8", "#EEF2F8", "#F59E0B"]) expect(icon).toContain(color);
    const mark = renderToStaticMarkup(<PgcBrandMark size={27} title="交易台" className="mark" />);
    expectGeometry(mark);
    expectGradients(mark);
    expect(mark).toContain('aria-label="交易台"');
    expect(mark).toContain('width="27"');
    expect(mark).toContain('fill-opacity="0.28"');
    expect(mark).toContain('fill="var(--gold)"');
    const pair = renderToStaticMarkup(<><PgcBrandMark /><PgcBrandMark /></>);
    const ids = Array.from(pair.matchAll(/linearGradient id="([^"]+)"/g), (m) => m[1]);
    expect(ids).toHaveLength(4);
    expect(new Set(ids).size).toBe(4);
    for (const id of ids) expect(pair.split(`url(#${id})`)).toHaveLength(2);
    for (const stop of ["start", "mid", "end"]) expect(mark).toContain(`var(--brand-${stop})`);
    const mono = renderToStaticMarkup(<PgcBrandMark monochrome />);
    expectGeometry(mono);
    expect(mono.split('fill="var(--ink-1)"')).toHaveLength(5);
    expect(mono).toContain('fill-opacity="0.28"');
    expect(mono).not.toContain("<defs>");
    expect(mono).not.toContain("linearGradient");
    expect(renderToStaticMarkup(<PgcBrandBadge size="lg" />)).toContain('width="32"');
  });

  it.each(["180", "192", "512"])("桌面快捷方式 %s 使用相同的方形画布与路径", async (size) => {
    expect(generateStaticParams()).toContainEqual({ size });
    const response = await GET(new Request("http://localhost/"), { params: Promise.resolve({ size }) });
    expect(response.headers.get("size")).toBe(size + "x" + size);
    const html = await response.text();
    expectGeometry(html);
    expectGradients(html);
    expect(html).toContain('fill-opacity="0.28"');
    for (const stop of ["#38bdf8", "#eef2f8", "#f59e0b"]) expect(html).toContain(stop);
    expect(html).toContain("background-color:#08090c");
    expect(html).toContain("linear-gradient(145deg, #101726 0%, #090c12 58%, #15110b 100%)");
    expect(html).toContain("#243044");
    expect(html).toMatch(/<svg width="(\d+)" height="\1"/);
    expect(html).toContain('gradientUnits="userSpaceOnUse"');
  });
});

describe("交易台加载状态", () => {
  it("首帧默认午夜暗房，在工作台布局之后加载离线材质和字形", () => {
    const layout = readFileSync(resolve(app, "layout.tsx"), "utf8");
    expect(layout).toMatch(/import "\.\/workspace\.css";\s*import "\.\/skins\.css";/);
    expect(layout).toMatch(/data-optic="midnight"\s+data-tone="dark"\s+data-style="precision"/);
    const skins = readFileSync(resolve(app, "skins.css"), "utf8");
    expect(skins).toContain('Georgia, "Songti SC", "STSong", "Noto Serif SC", "Source Han Serif SC", serif');
    expect(skins).toMatch(/\.font-mono, \.font-mono-num, table td, canvas\s*\{[^}]*var\(--font-mono\)[^}]*tabular-nums/);
    for (const name of ["skins.css", "tokens.css", "globals.css", "workspace.css"]) {
      expect(readFileSync(resolve(app, name), "utf8")).not.toMatch(/data-style="frosted"|data-optic="(?:abyss|slate)"|fonts\.googleapis/);
    }
  });

  it("整屏校准含品牌、动态光束和可读状态", () => {
    const html = renderToStaticMarkup(<TerminalBootScreen />);
    expectGeometry(html);
    expectGradients(html);
    expect(html).toContain('role="status"');
    expect(html).toContain('aria-live="polite"');
    expect(html).toContain("pgc-boot-beam");
    expect(html).toContain("正在校准交易台");
    expect(readFileSync(resolve(app, "globals.css"), "utf8")).toMatch(/prefers-reduced-motion: reduce\)\s*\{\s*\.pgc-boot-beam/);
  });

  it.each(["watch", "ladder", "split", "ledger", "options"] as const)("工作区 %s 在栏内报告加载状态", (variant) => {
    const html = renderToStaticMarkup(<WorkspaceRouteSkeleton variant={variant} label="正在切换工作区" />);
    expect(html).toContain('role="status"');
    expect(html).toContain('aria-busy="true"');
    expect(html).toContain('aria-label="正在切换工作区"');
    expect(html).toContain(`data-workspace-skeleton="${variant}"`);
    expect(html).toContain("pgc-skeleton");
    expect(html).toMatch(/h-9[^>]*justify-between.*正在切换工作区<\/span>/);
    if (variant === "ladder") expect(html).toContain("grid-rows-5");
    if (variant === "options") expect(html).toContain("220px_minmax(0,1fr)_290px");
    if (variant === "watch") expect(html).toContain("240px_minmax(0,1fr)_310px");
    if (variant === "split") expect(html).toContain("280px_minmax(0,1fr)");
    if (variant === "ledger") expect(html).toContain("grid-cols-4");
  });

  it("所有终端路由移除裸文本回退，切换与启动各用对应边界", () => {
    const dir = resolve(app, "(terminal)");
    const read = (name: string) => readFileSync(resolve(dir, name), "utf8");
    expect(read("layout.tsx")).toContain("<TerminalBootScreen");
    expect(read("layout.tsx")).toMatch(/<TerminalShell>[\s\S]*<Suspense fallback=\{<WorkspaceRouteSkeleton variant="split" label="正在切换工作区"[\s\S]*\{children\}[\s\S]*<\/Suspense>/);
    for (const file of readdirSync(dir, { recursive: true, encoding: "utf8" }).filter((s) => s.endsWith(".tsx"))) {
      const source = read(file);
      expect(source, file).not.toMatch(/>\s*正在(?:打开|载入)|fallback=\{?\s*["']正在/);
      if (/fallback=|loading:\s*/.test(source)) expect(source, file).toContain("WorkspaceBootLoader");
    }
  });
});
