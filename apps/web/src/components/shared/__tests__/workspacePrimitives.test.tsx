import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { EmptyState } from "../EmptyState";
import { PanelHeader } from "../PanelHeader";
import { WorkspaceBar } from "../WorkspaceBar";

beforeEach(() => { vi.stubGlobal("React", React); });
afterEach(() => { vi.unstubAllGlobals(); });

it("工作条保留筛选与主操作的顺序和语义", () => {
  const html = renderToStaticMarkup(
    <WorkspaceBar left={<h2>今日预案</h2>} right={<button type="button">竞价导入</button>} />
  );
  expect(html).toContain("pgc-workspace-bar");
  expect(html).toMatch(/<h2>今日预案<\/h2>.*<button type="button">竞价导入<\/button>/);
});

it("标题条区分零和无效计数，说明按钮有独立名称且默认收起", () => {
  const html = renderToStaticMarkup(
    <PanelHeader title="成交" count={0} badge="模拟" info="按交易日统计" actions={<button>记一笔</button>} />
  );
  expect(html).toContain("pgc-panel-head");
  expect(html).toContain(">0</span>");
  expect(html).toContain("模拟");
  expect(html).toContain('aria-label="成交说明"');
  expect(html).toContain('aria-expanded="false"');
  expect(html).not.toContain("按交易日统计");
  expect(html).toContain("<button>记一笔</button>");
  const invalid = renderToStaticMarkup(<PanelHeader title="成交" count={Number.NaN} />);
  expect(invalid).not.toMatch(/NaN|<button|<span/);
});

it("空态图标是装饰，保留唯一可操作入口", () => {
  const html = renderToStaticMarkup(
    <EmptyState title="今日暂无成交" icon={<svg />} action={<a href="/trade">去记账</a>} />
  );
  expect(html).toContain('aria-hidden="true"');
  expect(html).toContain("今日暂无成交");
  expect(html).toContain('<a href="/trade">去记账</a>');
  expect(renderToStaticMarkup(<EmptyState title="暂无记录" />)).not.toContain("button");
});
