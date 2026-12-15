import { readdirSync, readFileSync } from "node:fs";
import { resolve, sep } from "node:path";
import React, { type ReactElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { PrecisionSelect, type PrecisionSelectOption } from "../PrecisionSelect";

// Exercise state updates on each render pass using the repository's Node renderer.
vi.mock("react-dom", async (original) => ({
  ...await original<typeof import("react-dom")>(),
  createPortal: (node: ReactNode, container: HTMLElement) => {
    expect(container).toBe(document.body);
    return node;
  },
}));

beforeEach(() => {
  vi.stubGlobal("React", React);
  vi.stubGlobal("document", { body: {} });
});
afterEach(() => vi.unstubAllGlobals());

const options = [["6m", "近半年"], ["1y", "近1年"], ["3y", "近3年"]] as const;
type Step = string | { search: string } | { click: number };
type Props = React.ComponentProps<typeof PrecisionSelect<string>>;
type Handlers = {
  role?: string;
  name?: string;
  value?: string;
  disabled?: boolean;
  children?: ReactNode;
  onKeyDown?: (event: unknown) => void;
  onClick?: () => void;
  onChange?: (event: unknown) => void;
};

function descendants(node: ReactNode): ReactElement<Handlers>[] {
  return React.Children.toArray(node).flatMap((child): ReactElement<Handlers>[] =>
    React.isValidElement<Handlers>(child) ? [child, ...descendants(child.props.children)] : []
  );
}

function exercise(props: Partial<Props>, ...steps: Step[]) {
  const select = vi.fn();
  const { defaultValue, value = "1y", ...rest } = props;
  const selection = defaultValue === undefined ? { value } : { defaultValue };
  const form = new FormData();
  function Probe() {
    const tree = PrecisionSelect<string>({ "aria-label": "历史区间", options, onChange: select, ...selection, ...rest });
    const step = steps.shift();
    if (step) {
      const nodes = descendants(tree);
      if (typeof step === "string") {
        const target = nodes.filter((node) => node.props.onKeyDown).at(-1)!;
        target.props.onKeyDown!({ key: step, preventDefault: vi.fn(), stopPropagation: vi.fn() });
      } else if ("search" in step) {
        const input = nodes.find((node) => node.props.role === "combobox")!;
        input.props.onChange!({ target: { value: step.search } });
      } else {
        nodes.filter((node) => node.props.role === "option")[step.click].props.onClick!();
      }
    } else {
      // Vitest runs in Node. Serialize the successful inputs from the final render.
      for (const { type, props: input } of descendants(tree)) {
        if (type === "input" && input.name && !input.disabled) form.append(input.name, String(input.value));
      }
    }
    return tree;
  }
  return { html: renderToStaticMarkup(<form><Probe /></form>), select, form };
}

const interact = (...keys: string[]) => exercise({}, ...keys);

it("keeps native selects out of production frontend sources", () => {
  const src = resolve(__dirname, "../../..");
  const files = readdirSync(src, { recursive: true, encoding: "utf8", withFileTypes: true });
  const violations = files.flatMap((file) => {
    const path = resolve(file.parentPath, file.name);
    if (!file.isFile() || path.split(sep).includes("__tests__") || /\.(test|spec)\./.test(file.name)) return [];
    return /<select\b/.test(readFileSync(path, "utf8")) ? [path] : [];
  });
  expect(violations).toEqual([]);
});

it("exposes the selected value on the trigger and stable values on option rows", () => {
  const { html } = interact("Enter");
  expect(html).toContain('data-select-value="1y"');
  expect(html.match(/role="option" data-value="[^"]+"/g)).toEqual(
    options.map(([key]) => 'role="option" data-value="' + key + '"')
  );
});

it.each([
  ["result", "mixed", "部分符合"],
  ["side0", "long", "买入开仓"],
  ["side17", "short", "卖出开仓"],
])("requires a selection and submits %s exactly once", (name, value, label) => {
  const props = {
    name, required: true, defaultValue: "",
    options: [{ value: "", label: "请选择", disabled: true }, [value, label]] as const,
  };
  const empty = exercise(props);
  expect(empty.html).toContain('data-select-value=""');
  expect(empty.html).toMatch(/<input [^>]*required=""/);
  const picked = exercise(props, "Enter", "End", "Enter");
  expect(picked.html).toContain(`data-select-value="${value}"`);
  expect(picked.html).toContain(label);
  expect(picked.html).not.toMatch(/<input [^>]*required=""/);
  expect([...picked.form]).toEqual([[name, value]]);
  expect(exercise({ ...props, disabled: true }).form.has(name)).toBe(false);
});

it("opens on the selected item, moves without committing and selects with Enter", () => {
  const open = interact("Enter", "ArrowDown");
  expect(open.html).toContain('aria-expanded="true"');
  expect(open.html).toContain('role="listbox"');
  expect(open.html).toMatch(/aria-activedescendant="[^"]+-2"/);
  expect(open.html.match(/aria-selected="true"/g)).toHaveLength(1);
  expect(open.select).not.toHaveBeenCalled();
  expect(interact("Enter", "ArrowDown", "Enter").select).toHaveBeenCalledWith("3y");
  expect(interact("ArrowDown", "ArrowUp", "ArrowUp", "Enter").select).toHaveBeenCalledWith("6m");
});
it("Escape cancels the choice", () => {
  const closed = interact(" ", "End", "Escape");
  expect(closed.html).toContain('aria-haspopup="listbox"');
  expect(closed.html).toContain('aria-expanded="false"');
  expect(closed.html).not.toContain('role="option"');
  expect(closed.select).not.toHaveBeenCalled();
});

const rich = [
  { value: "1m", label: "近一月", disabled: true },
  { value: "6m", label: "近半年", group: "短期", hint: "126日" },
  { value: "9m", label: "近九月", group: "短期", disabled: true },
  ["1y", "近一年"],
  { value: "3y", label: "近三年", group: "长期", hint: "三年样本" },
  { value: "5y", label: "近五年", disabled: true },
] as const satisfies readonly PrecisionSelectOption<string>[];

it("keeps the button label association and posts the controlled value in a form", () => {
  const compact = interact().html;
  expect(compact).toContain('data-variant="compact" data-size="sm"');
  expect(compact).not.toContain("<input");
  const field = exercise({ variant: "field", size: "md", name: "range", id: "period", required: true }, "Enter").html;
  expect(field).toContain('<button id="period" type="button"');
  expect(field).toContain('data-variant="field" data-size="md"');
  expect(field).toMatch(/<input type="hidden"[^>]*name="range"[^>]*value="1y"/);
  expect(field).toContain('aria-required="true"');
  expect(field).toContain("z-[120]");
  expect(exercise({ value: "", placeholder: "请选择区间" }).html).toContain("请选择区间");
  expect(exercise({ disabled: true, name: "range" }, "Enter").html).toMatch(/type="hidden"[^>]*disabled/);
});

it("renders groups and hints once, skips disabled choices and keeps them inert on click", () => {
  const props = { options: rich };
  const open = exercise(props, "Enter", { click: 2 });
  expect(open.html.match(/短期/g)).toHaveLength(1);
  expect(open.html).toContain("三年样本");
  expect(open.html.match(/aria-disabled="true"/g)).toHaveLength(3);
  expect(open.select).not.toHaveBeenCalled();
  expect(exercise(props, "Enter", "Home", " ").select).toHaveBeenCalledWith("6m");
  expect(exercise(props, "End", "Enter").select).toHaveBeenCalledWith("3y");
  expect(exercise(props, "ArrowDown", "ArrowUp", "Enter").select).toHaveBeenCalledWith("6m");
  expect(exercise(props, "Home", "ArrowDown", "ArrowDown", "Enter").select).toHaveBeenCalledWith("3y");
  expect(exercise(props, "Enter", { click: 1 }).select).toHaveBeenCalledWith("6m");
  const tab = exercise(props, "Enter", "Home", "Tab");
  expect(tab.html).toContain('aria-expanded="false"');
  expect(tab.select).not.toHaveBeenCalled();
});

it("automatically enables search at twelve options and honors explicit overrides", () => {
  const days = Array.from({ length: 12 }, (_, i) => [String(i), "第" + (i + 1) + "天"] as const);
  expect(exercise({ options: days.slice(1) }, "Enter").html).not.toContain("搜索选项...");
  expect(exercise({ options: days }, "Enter").html).toContain("搜索选项...");
  expect(exercise({ options: days, searchable: false }, "Enter").html).not.toContain('role="combobox"');
  expect(exercise({ searchable: true, searchPlaceholder: "搜日期" }, "Enter").html).toContain("搜日期");
});

it.each([" 6M ", "126日", "短期", "近半年"])("filters by %s and chooses the first enabled match", (search) => {
  const result = exercise({ searchable: true, options: rich }, "Enter", { search }, "Enter");
  expect(result.select).toHaveBeenCalledWith("6m");
});

it("keeps an empty search open without committing a stale result", () => {
  const result = exercise({ searchable: true, options: rich }, "Enter", { search: "无结果" }, "Enter");
  expect(result.html).toContain("无匹配项");
  expect(result.html).not.toContain("aria-activedescendant");
  expect(result.select).not.toHaveBeenCalled();
});

it("preserves numeric zero in the trigger and hidden field", () => {
  const html = renderToStaticMarkup(
    <form>
      <label htmlFor="count">展示数量</label>
      <PrecisionSelect<number> id="count" name="count" required variant="field" value={0}
        placeholder="请选择" options={[[0, "收起"], [3, "3 条"]]} onChange={vi.fn()} />
    </form>
  );
  expect(html).toContain('for="count"');
  expect(html).toContain('<button id="count"');
  expect(html).toContain("收起");
  expect(html).toContain('data-select-value="0"');
  expect(html).toMatch(/type="hidden"[^>]*name="count"[^>]*value="0"/);
  expect(html).not.toContain("请选择");
});

it("exposes no active descendant or change when every match is disabled", () => {
  const result = exercise({ options: rich, searchable: true }, "Enter", { search: "近九月" }, "ArrowDown", "Enter");
  expect(result.html).toContain('aria-disabled="true"');
  expect(result.html).not.toContain("aria-activedescendant");
  expect(result.select).not.toHaveBeenCalled();
});
