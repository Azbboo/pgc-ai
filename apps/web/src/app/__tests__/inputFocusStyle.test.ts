import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { parse, type Rule } from "postcss";
import { describe, expect, it } from "vitest";

const read = (file: string) => readFileSync(resolve(__dirname, "../../", file), "utf8");
const component = (file: string) => read("components/" + file);
const compact = (value: string) => value.replace(/\s+/g, "");

function declarations(rule: Rule) {
  const result: Record<string, string> = {};
  rule.walkDecls(({ prop, value, important }) => {
    result[prop] = value.replace(/\s+/g, " ") + (important ? " !important" : "");
  });
  return result;
}

describe("全局输入焦点", () => {
  const css = parse(read("app/globals.css"));
  const base = new Map<string, Record<string, string>>();
  css.walkRules((rule) => {
    const parent = rule.parent;
    if (parent?.type === "atrule" && parent.name === "layer" && parent.params === "base") {
      base.set(compact(rule.selector), declarations(rule));
    }
  });

  it("默认焦点全部位于基础层，键盘控件保留内侧轮廓", () => {
    css.walkRules(/^:where\(.*:focus-visible/, (rule) => {
      expect(rule.parent).toMatchObject({ type: "atrule", name: "layer", params: "base" });
    });
    expect(base.get(':where(button,a,select,[tabindex],input[type="checkbox"],input[type="radio"],input[type="range"]):focus-visible'))
      .toMatchObject({ outline: "2px solid rgb(var(--control-rgb))", "outline-offset": "-2px" });
    expect(base.get(":where(input,textarea,select)")).toMatchObject({ "accent-color": "var(--optic)" });
  });

  it("文字输入只改变边框及外侧光晕，透明内层不重复绘制", () => {
    const text = [...base.keys()].find((selector) => selector.includes("textarea:focus-visible"));
    expect(text).toContain("input");
    expect(text).toContain(":not(");
    for (const type of ["checkbox", "radio", "range", "button", "submit", "reset", "file"]) {
      expect(text).toContain('[type="' + type + '"]');
    }
    expect(base.get(text ?? "")).toMatchObject({
      outline: "none", "outline-width": "0 !important",
      "border-color": "var(--optic)", "box-shadow": "0 0 0 2px rgb(var(--control-rgb) / 18%)",
    });
    expect(base.get(":where(input,textarea).bg-transparent:focus-visible")).toMatchObject({
      outline: "none", "border-color": "transparent", "box-shadow": "none",
    });
    expect(base.get(':where(input)[type="search"]')).toMatchObject({ appearance: "none", "-webkit-appearance": "none" });
  });
});

const modules = [
  "trade/TradeDesk", "us/research/StockResearch", "screener/Study", "echelon/AnomalyAlert",
  "trade/DailyReview", "workstation/TacticalLayer", "replay/journal/journal", "shared/PrecisionSelect",
  "workstation/RiskSandbox", "trade/ClosePreparation", "research/tasks/Tasks", "research/library/Library",
  "workstation/CopilotConversation", "replay/replay.css",
];

describe("局部输入焦点", () => {
  it.each(modules)("%s 不对文本控件叠画轮廓", (name) => {
    const css = parse(component(name.endsWith(".css") ? name : name + ".module.css"));
    let checked = 0;
    css.walkRules((rule) => {
      const selector = rule.selector.replace(/input\[type=["']?(checkbox|radio|range)["']?\]/g, "");
      if (!/\b(input|textarea)\b|\s:focus-visible/.test(selector)) return;
      const props = declarations(rule);
      if (props.outline) expect(props.outline, rule.selector).toBe("none");
      expect(props["outline-color"], rule.selector).toBeUndefined();
      if (selector.includes(":focus") && props["box-shadow"]) checked++;
    });
    expect(checked).toBeGreaterThan(0);
  });

  it.each([
    ["us/research/StockResearch", ".field", ".field :is(input, textarea)"],
    ["screener/Study", ".number", ".number input"],
    ["trade/DailyReview", ".date", ".date input"],
    ["shared/PrecisionSelect", ".search", ".menu .search input"],
    ["workstation/RiskSandbox", ".prices>div", ".card input"],
    ["workstation/RiskSandbox", ".money label", ".card input"],
    ["trade/ClosePreparation", ".rail label", ".rail input"],
    ["research/tasks/Tasks", ".prompt", ".prompt textarea.question"],
    ["workstation/CopilotConversation", ".question", ".question textarea"],
    ["replay/replay.css", ".rp-find", ".rp-find input"],
  ])("%s 只在外层提示焦点", (name, outer, inner) => {
    const css = parse(component(name.endsWith(".css") ? name : name + ".module.css"));
    const rules = new Map<string, Record<string, string>>();
    css.walkRules((rule) => {
      for (const selector of rule.selectors) rules.set(selector, declarations(rule));
    });
    expect(rules.get(outer + ":focus-within")?.["box-shadow"]).toMatch(/\dpx/);
    expect(rules.get(inner + ":focus-visible")).toMatchObject({ outline: "none", "box-shadow": "none" });
  });

  it("个人成交搜索框只在标签上保留边框，内层不复用独立控件样式", () => {
    const ledger = component("us/PersonalUsLedger.tsx");
    const label = ledger.match(/<label\b[^>]*>(?:(?!<\/label>)[\s\S])*?aria-label="筛选个人成交"[\s\S]*?<\/label>/)?.[0];
    expect(label?.split(">")[0]).toMatch(/\bborder\b.*focus-within:border-optic.*focus-within:ring-2/);
    const input = label?.match(/<input\b[\s\S]*?\/>/)?.[0];
    expect(input).toMatch(/className="[^"]*\bbg-transparent\b[^"]*"/);
    expect(input).not.toMatch(/\b(control|border|rounded)\b/);
  });
});
