import React, { type ReactElement, type ReactNode } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { PrecisionSelect } from "../PrecisionSelect";

// Exercise state updates on each render pass using the repository's Node renderer.
vi.mock("react-dom", async (original) => ({
  ...await original<typeof import("react-dom")>(),
  createPortal: (node: ReactNode) => node,
}));

beforeEach(() => {
  vi.stubGlobal("React", React);
  vi.stubGlobal("document", { body: {} });
});
afterEach(() => vi.unstubAllGlobals());

const options = [["6m", "近半年"], ["1y", "近1年"], ["3y", "近3年"]] as const;
function interact(...keys: string[]) {
  const select = vi.fn();
  function Probe() {
    const tree = PrecisionSelect({ "aria-label": "历史区间", value: "1y", options, onChange: select });
    const key = keys.shift();
    if (key) {
      const children = React.Children.toArray(tree.props.children);
      const target = children.at(-1) as ReactElement<{ onKeyDown: (event: unknown) => void }>;
      target.props.onKeyDown({ key, preventDefault: vi.fn(), stopPropagation: vi.fn() });
    }
    return tree;
  }
  return { html: renderToStaticMarkup(<Probe />), select };
}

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
