import React from "react";
import { expect, it, vi } from "vitest";
import { client, stock, view } from "./advisorFixtures";
import { readable } from "../advisorTypes";
import { ChanMiniChartCard } from "../ChanMiniChartCard";
import { Reply } from "@/components/workstation/CopilotReply";
import { RightCopilotPane } from "@/components/workstation/RightCopilotPane";
import { readDiagnosis } from "@/components/workstation/copilotStream";
import { WarRoomChatPane } from "@/components/agent/WarRoomChatPane";
import { useTerminalStore as desk } from "@/stores/useTerminalStore";
import { useCopilotDrafts } from "@/stores/copilotDrafts";
import { useChanOverlayStore as chan } from "@/stores/chanOverlayStore";
import { marketQueryKeys } from "@/hooks/useMarketQueries";

const symbol = stock.symbol;
const anchor = { kind:"pivot", start_date:"2026-12-01", end_date:"2026-12-04", price_low:20, price_high:24,
  label_cn:"中枢 20–24", signal_id:null } as const;
const meta = { symbol, period:"day", adjustMode:"qfq", adjApplied:true } as const;
const msg = { id:"c", role:"assistant", symbol, agent:"个股诊股助手", ts:"10:01", lens:"balanced",
  question:"样本股有背驰吗", content:"样本股的研判原文", engineMode:"大模型", statusLabel:"正在分析 600410" } as const;
const war = { authenticated:true, focusedSymbol:"", focusedName:"", turns:[], chatInput:"", suggestions:{},
  embeddedInDrawer:true, lens:"balanced" } as unknown as React.ComponentProps<typeof WarRoomChatPane>;
const exposed = /600410|样本股|研判原文|背驰吗|定位中枢|个股草稿|私人提问|缠论小图|正在分析/;

it.each(["privacyMode","hideResearch","hideSymbols"] as const)("%s 的综合镜头覆盖首帧、增量、定位、结束、中断及切换", flag => {
  const render = (extra = {}, busy = true) => view(<Reply msg={{...msg,...extra}} name="样本股"
    inProgress={busy} latest source="大模型"/>).html;
  expect(render()).toContain("研判原文");
  desk.setState({[flag]:true});
  const withAnchors = { chanMeta:meta, chartAnchors:[anchor] };
  for (const html of [render({content:""}),render(),render(withAnchors),render(withAnchors,false),
    render({interrupted:true},false),render({lens:"leader_relay"}),render({lens:"strict_risk"})]) {
    expect(html).not.toMatch(exposed);
    expect(html).toContain("隐私保护");
  }
  desk.setState({activeSymbol:symbol, rightTab:"copilot", lockedCopilotSymbol:symbol,
    agentMessages:[{...msg,id:"u",role:"user",content:"私人提问"},msg,
      {...msg,id:"rev-d",symbol:undefined,statusLabel:"",question:"",content:"大盘量能复盘"}]});
  useCopilotDrafts.getState().set(symbol,"个股草稿 600410");
  const pane = view(<RightCopilotPane externalQuestion="样本股有背驰吗" target={symbol} onConsumedQuestion={vi.fn()}/>).html;
  expect(pane).not.toMatch(exposed);
  expect(pane.includes("大盘量能复盘")).toBe(flag !== "privacyMode");
  desk.setState({[flag]:false});
  expect(render()).toContain("研判原文");
  expect(useCopilotDrafts.getState().bySymbol[symbol]).toContain("个股草稿");
});

it.each(["hideResearch","hideSymbols"] as const)("%s 下未锁股问句和草稿均按内容遮挡，保留大盘复盘", flag => {
  desk.setState({[flag]:true,recentSymbols:[{symbol,name:"贵州茅台"}]});
  for (const input of ["600410","样本股这周有背驰吗","贵州茅台","宁德时代","看看宁德时代","请分析一下这只股票"]) {
    const html = view(<WarRoomChatPane {...war} chatInput={input} turns={[
      {id:"g",role:"user",text:"大盘有背驰吗"},
      {id:"r",role:"advisor",text:"关注市场情绪"},
      {id:"u",role:"user",text:input},
      {id:"a",role:"advisor",text:"研判原文",isStreaming:true,question:input,lens:"balanced",tools:[]},
    ]}/>).html;
    expect(html).not.toContain(input);
    expect(html).not.toMatch(/研判原文|定位中枢|缠论小图/);
    expect(html).toContain("个股草稿已隐藏");
    expect(html).toContain("大盘有背驰吗");
    expect(html).toContain("关注市场情绪");
  }
  expect(client.getQueryCache().findAll({queryKey:["market"]})).toHaveLength(0);
});

it("分片拼接及最终正文在副驾驶和作战室均清洗贴价字段并保留证券简称", async () => {
  const pieces = ["中国工程、XD中国建筑，Z","G12.50、ZD10.80，latest_","pivot，GG13.20，DD9.02，QFQ1"];
  const raw = pieces.join("");
  const frames = [...pieces.map(delta => ({delta})), {done:{reply:raw}}];
  const stream = frames.map(d => "data: "+JSON.stringify(d)+"\n\n").join("")+"data: [DONE]\n\n";
  const texts: string[] = [];
  await readDiagnosis(new ReadableStream({start(controller){
    controller.enqueue(new TextEncoder().encode(stream)); controller.close();
  }}), text => texts.push(text));
  for (const busy of [true,false]) {
    const text = texts.at(busy ? -2 : -1)!;
    const copilot = view(<Reply msg={{...msg,content:text}} inProgress={busy} latest name="" source="大模型"/>);
    const agent = view(<WarRoomChatPane {...war} turns={[{id:"a",role:"advisor",text:raw,isStreaming:busy}]}/>);
    for (const html of [copilot.html,agent.html].map(markup => markup.replace(/<[^>]+>/g, ""))) {
      expect(html).toContain("中枢上沿12.50、中枢下沿10.80");
      expect(html).toContain("中国工程、XD中国建筑");
      expect(html).not.toMatch(/ZG|ZD|GG|DD|QFQ|latest_pivot/);
    }
  }
  expect(readable("latest_signal latest_divergence overlay_summary_cn watch_note_cn invalidation_price area_shrink_pct macd_area pivot_id start_stroke MACD_AREA_1")).not.toMatch(/[a-z_]/i);
  expect(readable("XD中国建筑 ADD 9ZG ZG_A")).toBe("XD中国建筑 ADD 9ZG ZG_A");
});

const bars = [1,2,3,4].map(i=>({iso:"2026-12-0"+i,o:10,h:12,l:9,c:11}));
const basis = { symbol, period:"day", adjust_mode:"qfq", range:"6m", bar_count:4,
  latest_trade_date:bars.at(-1)!.iso, adj_applied:false };
const current = {...anchor, price_low:10, price_high:12, label_cn:"中枢 10–12"};
function mini(chart = {}, overlay = {}, adjApplied = true) {
  client.setQueryData(marketQueryKeys.kline(symbol,"day","6m","qfq"), {...basis,bars,...chart});
  client.setQueryData(marketQueryKeys.chanStructure(symbol,"day","6m","qfq"),
    {...basis,strokes:[],signals:[],pivots:[],anchors:[current],summary_cn:"当前结构",...overlay});
  return view(<ChanMiniChartCard symbol={symbol} context={{...meta,adjApplied}} anchors={[anchor]}/>);
}

it("因子丢失、恢复和同口径价格变化均使用最新定位坐标", () => {
  for (const [saved,applied] of [[true,false],[false,true],[true,true]]) {
    const state = {adj_applied:applied};
    const page = mini(state,state,saved);
    expect(page.html).toContain("定位中枢 10–12");
    expect(page.html).toContain("定位以当前图表为准");
    expect(page.html).not.toContain("20–24");
    page.click("在看盘图展开缠论 ↗");
    expect(chan.getState().focusTarget).toMatchObject({priceLow:10,priceHigh:12,adjApplied:applied});
    expect(chan.getState().aiChanContext?.adjApplied).toBe(applied);
  }
  expect(mini({}, {anchors:[]}).html).not.toMatch(/定位中枢|20–24/);
});

it("小图的窗口、原始根数、尾日、复权和标的不符时不渲染图或旧定位", () => {
  for (const page of [mini({range:"1y"}),mini({}, {range:"1y"}),mini({}, {bar_count:3}),
    mini({}, {latest_trade_date:"2026-12-03"}),mini({}, {adj_applied:true}),mini({symbol:"000001.SZ"})]) {
    expect(page.html).toContain("暂无同周期行情");
    expect(page.html).not.toMatch(/<canvas|定位中枢|20–24/);
  }
});

it.each(["hideSymbols", "hideResearch"] as const)("%s 不因复盘二字放行个股，草稿至中断均保留大盘复盘", flag => {
  desk.setState({[flag]:true, recentSymbols:[], researchPool:[], watchlistItems:[]});
  for (const lens of ["balanced", "trend_chan"] as const) {
    const questions = [
      "宁德时代今天有背驰吗", "复盘宁德时代今天有背驰吗", "请帮我复盘茅台", "复盘大盘和宁德时代",
      "大盘有背驰吗", "复盘大盘今天有背驰吗", "复盘今日市场主线", "复盘今天大盘情绪和主线",
      "今日市场复盘", "策略周复盘",
    ];
    for (const question of questions) {
      const mask = /宁德时代|茅台/.test(question);
      const draft = view(<WarRoomChatPane {...war} lens={lens} chatInput={question}/>).html;
      expect(draft.includes(question)).toBe(!mask);
      expect(draft.includes("个股草稿已隐藏")).toBe(mask);
      for (const state of [
        {isStreaming:true, text:"", statusLabel:"正在核对行情日期和资料来源…"},
        {isStreaming:true}, {isStreaming:false}, {interrupted:true}, {stopped:true},
      ]) {
        const html = view(<WarRoomChatPane {...war} lens={lens} turns={[
          {id:"u",role:"user",text:question},
          {id:"a",role:"advisor",text:"回放结论",question,lens,tools:[],...state},
        ]}/>).html;
        expect(html.includes(question)).toBe(!mask);
        if (mask) expect(html).not.toMatch(/茅台|宁德时代|回放结论|正在核对行情|缠论小图|定位中枢/);
        else if (state.text !== "") expect(html).toContain("回放结论");
      }
    }
  }
  expect(client.getQueryCache().findAll({queryKey:["market"]})).toHaveLength(0);
});
