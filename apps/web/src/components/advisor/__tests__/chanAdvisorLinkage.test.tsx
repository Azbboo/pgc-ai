import React from "react";
import { beforeEach, expect, it, vi } from "vitest";
import { stock, view, client } from "./advisorFixtures";
import { advisorPatch, readable } from "../advisorTypes";
import { useChanOverlayStore } from "@/stores/chanOverlayStore";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { Reply } from "@/components/workstation/CopilotReply";
import { WarRoomChatPane } from "@/components/agent/WarRoomChatPane";
import { marketQueryKeys } from "@/hooks/useMarketQueries";

const anchor = {
  kind:"pivot", start_date:"2026-11-10", end_date:"2026-12-10", price_low:12.40, price_high:13.85,
  label_cn:"中枢 12.40–13.85", signal_id:null,
};
const meta = { symbol:stock.symbol, period:"week", adjust_mode:"none", adj_applied:false, summary_cn:"中枢延伸" };
const frame = { chart_anchors:[anchor], chan_meta:meta };
const patch = advisorPatch({}, "chart_anchors", frame);
beforeEach(() => useChanOverlayStore.setState(useChanOverlayStore.getInitialState()));

it("两种事件复用同一口径，不吸收正文伪定位", () => {
  expect(patch).toEqual(advisorPatch({}, "done", frame));
  expect(patch.chanMeta).toEqual({symbol:stock.symbol,period:"week",adjustMode:"none",adjApplied:false,summaryCn:"中枢延伸"});
  expect(patch.chartAnchors).toEqual([anchor]);
  expect(advisorPatch({}, "done", {chan_meta:{...meta,adj_applied:null}}).chanMeta?.adjApplied).toBeUndefined();
  expect(advisorPatch({}, "done", { reply: JSON.stringify(frame) })).toEqual({});
  expect(readable("ZG ZD GG DD Pivot Stroke Fractal buy1 sell2 QFQ MACD_AREA")).not.toMatch(/[a-z]/i);
});

it("副驾驶点击定位后更新口径和焦点，同一位置可再次触发", () => {
  const msg = { ...patch, id:"s", role:"assistant" as const, symbol:stock.symbol, agent:"参谋", ts:"10:20",
    engineMode:"大模型", content:"中枢上沿 13.85" };
  const render = () => view(<Reply msg={msg} name={stock.name} inProgress={false} source="大模型" latest />);
  const page = render();
  expect(page.html).toContain("定位中枢");
  page.click(anchor.label_cn);
  const first = useChanOverlayStore.getState().focusTarget;
  expect(first).toMatchObject({symbol:stock.symbol,period:"week",adjust:"none",priceHigh:13.85});
  expect(useTerminalStore.getState()).toMatchObject({showChan:true,klinePeriod:"week",klineAdjustMode:"none"});
  page.click(anchor.label_cn);
  expect(useChanOverlayStore.getState().focusTarget!.id).toBeGreaterThan(first!.id);
  useTerminalStore.setState({privacyMode:true});
  expect(render().html).not.toContain("定位中枢");
});

it("参谋抽屉完成后显示小图，展开回到单股看盘并关闭，隐私和中断态均隐藏", () => {
  const close = vi.fn();
  const turn = { ...patch, symbol:stock.symbol, id:"s", text:"确认后再观察", role:"advisor", lens:"trend_chan", engineMode:"大模型" };
  const props = { focusedSymbol:stock.symbol, focusedName:"回放样本", chatInput:"", turns:[turn], suggestions:{},
    embeddedInDrawer:true, onCloseDrawer:close } as unknown as React.ComponentProps<typeof WarRoomChatPane>;
  const render = (extra = {}) => view(<WarRoomChatPane {...props} turns={[{ ...props.turns[0], ...extra }]} />);
  const snapshot = { ...meta, range:"6m", bar_count:1, latest_trade_date:"2026-11-10", anchors:[anchor] };
  client.setQueryData(marketQueryKeys.kline(stock.symbol,"week","6m","none"),
    { ...snapshot, bars:[{iso:"2026-11-10",h:14,l:11,c:13,o:12}] });
  client.setQueryData(marketQueryKeys.chanStructure(stock.symbol,"week","6m","none"),snapshot);
  useTerminalStore.setState({activeView:"agent",chartLayoutMode:"quad"});
  for (const key of ["isStreaming","stopped","interrupted"]) expect(render({[key]:true}).html).not.toContain("缠论小图");
  const page = render();
  expect(page.html).toContain("周线缠论结构");
  page.click("在看盘图展开缠论 ↗");
  expect(close).toHaveBeenCalledOnce();
  expect(useTerminalStore.getState()).toMatchObject({activeView:"watch",activeSymbol:stock.symbol,showChan:true,chartLayoutMode:"single"});
  useTerminalStore.setState({hideSymbols:true});
  expect(render().html).not.toMatch(/缠论小图|600410|回放样本/);
});

it.each(["hideSymbols","hideResearch"] as const)("%s 保留大盘复盘，隐藏锁股与混合记录且不加载小图", flag => {
  useTerminalStore.setState({[flag]:true, activeSymbol:stock.symbol});
  const clear = vi.fn();
  const props = { authenticated:true, focusedSymbol:"", focusedName:"", chatInput:"继续看大盘", suggestions:{},
    onClearFocusedSymbol:clear, embeddedInDrawer:true, lens:"trend_chan", turns:[
      {id:"m",role:"user",text:"大盘情绪如何"},
      {id:"a",role:"advisor",text:"放量回升，关注市场广度",engineMode:"大模型",lens:"trend_chan"},
      {id:"s",role:"user",text:"回放样本走势如何"},
      {id:"b",role:"advisor",text:"个股研判原文",symbol:stock.symbol,lens:"trend_chan",engineMode:"大模型",...patch},
      {id:"c",role:"advisor",text:"仅锚点研判",...patch},
      {id:"d",role:"advisor",text:"代码 600410 的走势"},
      {id:"e",role:"advisor",text:"交易安排",actionCards:[{...stock,type:"add_plan"}]},
      {id:"f",role:"advisor",text:"个股工具结论",tools:[{tool:"get_stock_full_dossier",label:"回放样本"}]},
    ] } as unknown as React.ComponentProps<typeof WarRoomChatPane>;
  const page = view(<WarRoomChatPane {...props} />);
  expect(page.html).toContain("大盘情绪如何");
  expect(page.html).toContain("放量回升，关注市场广度");
  expect(page.html).toContain("继续看大盘");
  expect(page.html).not.toMatch(/缠论小图|定位中枢|回放样本|600410|个股研判原文|交易安排|个股工具结论|仅锚点研判|锁定研究股票/);
  const locked = view(<WarRoomChatPane {...props} focusedSymbol={stock.symbol} focusedName="回放样本" chatInput="个股草稿" />);
  expect(locked.html).not.toMatch(/缠论小图|定位中枢|600410|回放样本|个股研判原文|个股草稿/);
  locked.click("切换全市场复盘");
  expect(clear).toHaveBeenCalledOnce();
  expect(client.getQueryCache().findAll({queryKey:["market"]})).toHaveLength(0);
  useTerminalStore.setState({privacyMode:true});
  const full = view(<WarRoomChatPane {...props} />);
  expect(full.html).toContain("参谋对话已隐藏");
  expect(full.html).not.toMatch(/大盘情绪|放量回升|600410|缠论小图|继续看大盘/);
});
