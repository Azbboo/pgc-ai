import { readdirSync, readFileSync } from "node:fs";
import { join, resolve } from "node:path";
import { describe, expect, it } from "vitest";

const root = resolve(__dirname, "../..");
const brand = /^(?:components\/(?:about|auth)|app\/(?:about|login|register))\//;

function* sources(folder = ""): Generator<string> {
  for (const entry of readdirSync(join(root, folder), { withFileTypes: true })) {
    const file = folder ? folder + "/" + entry.name : entry.name;
    if (entry.name === "__tests__" || /\.test\./.test(entry.name) || brand.test(file + "/")) continue;
    if (entry.isDirectory()) yield* sources(file);
    else if (/\.(?:[cm]?[jt]sx?|css)$/.test(file)) yield file;
  }
}

const rules = [
  {
    name: "Tailwind 3.4 仅使用有效样式",
    applies: () => true,
    pattern: /\b(?:bg-(?:[\w-]+|\[[^\s\]]+\])\/12|bg-white\/88|border-lineStrong|rounded-xs)\b/,
  },
  {
    name: "工作台文字使用整数像素字号",
    applies: (file: string) => /^(components|app)\//.test(file),
    pattern: /\btext-\[(?:9|9\.5|10\.5|11\.5)px\]|\bfont-size\s*:[^;}]*\b(?:9|9\.5|10\.5|11\.5)px\b/,
  },
  {
    name: "卡片和抽屉跟随皮肤圆角",
    applies: (file: string) => /^components\/(?!onboarding\/)/.test(file),
    pattern: /\brounded-(?:[trbl]{1,2}-)?[23]xl\b|\bborder-radius\s*:\s*(?:1[4-9]|2[0-4])px\b/,
  },
  {
    name: "交易界面不显示研发或供应商术语",
    applies: (file: string) => /^(?:components|app)\/(?!admin\/|modals\/SettingsModal\.tsx$)/.test(file),
    pattern: /幻觉代码|本地量化兜底|\b(?:DuckDB|OPRA)\b/i,
  },
];

const violations = rules.map(() => [] as string[]);
for (const file of sources()) {
  const lines = readFileSync(join(root, file), "utf8").split("\n");
  rules.forEach(({ applies, pattern }, index) => {
    if (!applies(file)) return;
    lines.forEach((line, n) => {
      const hit = pattern.exec(line);
      if (hit) violations[index].push(file + ":" + (n + 1) + " " + hit[0]);
    });
  });
}

describe("前端设计规范", () => {
  rules.forEach(({ name }, index) => {
    it(name, () => expect(violations[index]).toEqual([]));
  });

  it("检查变体、任意背景色与计算字号，放行有效透明度及圆形标记", () => {
    const [tailwind, type, radius, copy] = rules;
    for (const token of ["hover:bg-up/12", "bg-[var(--bg)]/12", "bg-white/88", "border-lineStrong", "rounded-xs"]) {
      expect(tailwind.pattern.test(token)).toBe(true);
    }
    expect(tailwind.pattern.test("bg-up/[.12] bg-white/[.88] border-line-strong")).toBe(false);
    expect(type.pattern.test("lg:text-[9px]")).toBe(true);
    expect(type.pattern.test("font-size: calc(10.5px + var(--type-step))")).toBe(true);
    expect(type.pattern.test("font-size: 19px; gap: 9px")).toBe(false);
    expect(radius.pattern.test("sm:rounded-3xl")).toBe(true);
    expect(radius.pattern.test("border-radius:16px 16px 0 0")).toBe(true);
    expect(radius.pattern.test("rounded-full rounded-card border-radius:999px; border-radius:50%")).toBe(false);
    expect(copy.pattern.test("行情来自 OPRA")).toBe(true);
    expect(copy.pattern.test("ClassicDesktopRail")).toBe(false);
  });
});
