import React from "react";
import { afterEach, expect, it, vi } from "vitest";
import { client, stock, user, view } from "@/components/advisor/__tests__/advisorFixtures";
import { useChanOverlayStore as chan } from "@/stores/chanOverlayStore";
import { useTerminalStore as desk } from "@/stores/useTerminalStore";
import { api } from "@/lib/api";
import { marketQueryKeys } from "@/hooks/useMarketQueries";
import { ChanMiniChartCard } from "@/components/advisor/ChanMiniChartCard";
import { chartQuoteKey } from "@/lib/klineHelpers";
import type { UniversalKlineResponse } from "@/types/terminal";
import { matchesChanPrices, visiblePriceDigest, resolveChanFocus } from "@/lib/chanAnchors";
import type { ChanOverlayResponse } from "@/lib/chanApi";
import { getThemeColors } from "@/lib/themeColors";
import { paintChanOverlay } from "../chanCanvas";
import { ChanInteractiveLayer } from "../ChanInteractiveLayer";
import type { ChanLayerProps } from "../useChanChartOverlay";
import { scheduleChanSync } from "../useChanSync";

const effects = vi.hoisted(() => ({
  capture:false, failed:"", fns:[] as Array<() => void | (() => void)>,
}));
vi.mock("react", async load => {
  const real = await load<typeof import("react")>();
  return {...real,
    useEffect:(fn:React.EffectCallback,deps:React.DependencyList) =>
      effects.capture ? effects.fns.push(fn) : real.useEffect(fn,deps),
    useState:(value:unknown) => effects.capture && value === "" ?
      [effects.failed,(v:string) => { effects.failed=v; }] : real.useState(value),
  };
});

const symbol = stock.symbol;
const bars = [1,2,3,4].map(i=>({iso:"2026-12-0"+i,o:10,h:12,l:9,c:11}));
const anchor = {kind:"pivot", start_date:bars[0].iso, end_date:bars[3].iso,
  price_low:20, price_high:24, label_cn:"中枢 20–24", signal_id:null} as const;
const meta = {symbol,period:"day",adjustMode:"qfq",adjApplied:true} as const;
const key = marketQueryKeys.chanStructure(symbol,"day","6m","qfq");
const data = {symbol,period:"day",adjust_mode:"qfq",range:"6m",bar_count:4,latest_trade_date:bars[3].iso,
  adj_applied:false,strokes:[],pivots:[],signals:[],fractals:[],divergence_pairs:[],anchors:[],summary_cn:"暂无结构",
} as unknown as ChanOverlayResponse;
const ref = () => ({current:null});
const props = {symbolKey:symbol,period:"day",rawBarCount:4,adjusted:false,bars,opticTheme:"console",
  subIndicator:"vol",structureKey:"test",chart:ref(),candle:ref(),repaint:ref(),averages:ref(),bands:ref(),
} as unknown as ChanLayerProps;

afterEach(() => {
  effects.capture=false;
  effects.failed="";
  effects.fns=[];
  chan.setState({focusTarget:null});
  vi.useRealTimers();
});

function start() {
  vi.useFakeTimers();
  vi.spyOn(api,"getChanOverlay").mockResolvedValue({...data,adj_applied:true});
  desk.setState({showChan:true,activeSymbol:symbol,klinePeriod:"day",klineRange:"6m",klineAdjustMode:"qfq"});
  chan.getState().focusChanAnchor({...meta,...anchor});
}

function mount(adjusted:boolean) {
  client.setQueryData(key,{...data,adj_applied:adjusted});
  effects.capture=true;
  effects.fns=[];
  const page = view(<ChanInteractiveLayer {...props}/>);
  effects.capture=false;
  // Only the layer's effects touch the chart and the retry timer.
  const cleanups = effects.fns.slice(-6).map(f=>f());
  return {...page,unmount:() => cleanups.forEach(f=>f?.())};
}

it("首帧不匹配、无新行情时仅自动重读两次并可点击重试，卸载后停止", async () => {
  start();
  vi.stubGlobal("window",{setTimeout,clearTimeout});
  const read = vi.spyOn(client,"refetchQueries").mockResolvedValue();
  const page = mount(true);
  expect(page.html).toContain("正在核对最新行情");
  await vi.advanceTimersByTimeAsync(499);
  expect(read).not.toHaveBeenCalled();
  await vi.advanceTimersByTimeAsync(1);
  expect(read).toHaveBeenCalledTimes(1);
  await vi.advanceTimersByTimeAsync(1200);
  expect(read).toHaveBeenCalledTimes(2);
  await vi.advanceTimersByTimeAsync(1000);
  expect(read).toHaveBeenCalledTimes(2);
  const failed = mount(true);
  expect(failed.html).toContain("行情口径暂未对齐");
  expect(failed.html).not.toContain("正在核对最新行情");
  failed.click("重试");
  expect(read).toHaveBeenCalledTimes(3);
  page.unmount();
  failed.unmount();
  await Promise.resolve();
  expect(chan.getState().focusTarget).toBeNull();
  await vi.advanceTimersByTimeAsync(3000);
  expect(read).toHaveBeenCalledTimes(3);
});

it("行情不变时第二次请求恢复，口径切换后不再触发旧定时器", async () => {
  start();
  vi.stubGlobal("window",{setTimeout,clearTimeout});
  const read = vi.spyOn(client,"refetchQueries").mockResolvedValue();
  const page = mount(true);
  await vi.advanceTimersByTimeAsync(500);
  page.unmount();
  const recovered = mount(false);
  expect(recovered.html).not.toMatch(/正在核对最新行情|行情口径暂未对齐/);
  expect(recovered.html).toContain("该位置与当前行情不符");
  desk.setState({klinePeriod:"week"});
  expect(chan.getState().focusTarget).toBeNull();
  await vi.advanceTimersByTimeAsync(3000);
  expect(read).toHaveBeenCalledTimes(1);
  recovered.unmount();
});

it("重读未完成时退出不能留下后续任务，焦点即使图未挂载也独立过期", async () => {
  start();
  vi.stubGlobal("window",{setTimeout,clearTimeout});
  let resolve!: () => void;
  const pending = new Promise<void>(done=>{resolve=done;});
  const read=vi.fn(()=>pending), failed=vi.fn();
  const clear=scheduleChanSync(read,failed);
  await vi.advanceTimersByTimeAsync(500);
  clear();
  resolve();
  await vi.advanceTimersByTimeAsync(3499);
  expect(chan.getState().focusTarget).toBeTruthy();
  await vi.advanceTimersByTimeAsync(1);
  expect(chan.getState().focusTarget).toBeNull();
  expect(read).toHaveBeenCalledOnce();
  expect(failed).not.toHaveBeenCalled();
});

it("旧信号按当前编号重算，旧中枢按日期重算，无法映射时禁止绘制焦点框", () => {
  start();
  const target = chan.getState().focusTarget!;
  const strokeRect=vi.fn();
  const ctx = new Proxy({strokeRect},{get:(o,k)=>Reflect.get(o,k)??vi.fn()}) as unknown as CanvasRenderingContext2D;
  const paint = (d:ChanOverlayResponse) => paintChanOverlay(ctx,{data:d,focus:target,plotW:300,maxY:210,chartHeight:250,
    x:day=>day===bars[0].iso?10:110,y:n=>200-n*5,layers:{...chan.getState().layers,pivots:false},
    pal:getThemeColors("console","red-up")});
  paint(data);
  expect(strokeRect).not.toHaveBeenCalled();
  const fresh = {...data,pivots:[{...anchor,zd:10,zg:12}]} as unknown as ChanOverlayResponse;
  paint(fresh);
  expect(strokeRect).toHaveBeenCalledWith(-6,128,132,34);
  const signal = {...target,kind:"signal",signalId:"b1"} as const;
  expect(resolveChanFocus({...data,signals:[{signal_id:"b1",anchor_date:bars[2].iso,price:10.5,
    label_cn:"一买"}]} as ChanOverlayResponse,signal)).toMatchObject({priceLow:10.5,adjApplied:false,startDate:bars[2].iso});
  expect(resolveChanFocus(data,signal)).toBeUndefined();
});

it("可见摘要与服务端一致，末根高低收、任一笔端点和信号价格均单独核对", () => {
  expect(visiblePriceDigest(bars)).toBe("e30f13c3");
  const snapshot = {...data,latest_bar_high:12,latest_bar_low:9,latest_bar_close:11,visible_price_digest:"e30f13c3"};
  expect(matchesChanPrices(snapshot, bars)).toBe(true);
  for (const patch of [{latest_bar_high:12.01},{latest_bar_low:8.99},{latest_bar_close:11.01}])
    expect(matchesChanPrices({...snapshot,...patch}, bars)).toBe(false);
  expect(matchesChanPrices(snapshot, bars.map((b,i)=>i===1?{...b,c:10.99}:b))).toBe(false);
  const stroke = {start_date:bars[0].iso,end_date:bars[2].iso,start_price:9,end_price:12};
  const signal = {anchor_date:bars[1].iso,price:10};
  const check = (s = {}, t = {}) => matchesChanPrices({...snapshot,strokes:[{...stroke,...s}],
    signals:[{...signal,...t}]} as ChanOverlayResponse,bars);
  expect(check({start_price:9.005}, {price:12.005})).toBe(true);
  expect(check({start_date:"2026-11-30",start_price:8})).toBe(true);
  expect(check({start_price:10})).toBe(false);
  expect(check({end_price:12.01})).toBe(false);
  expect(check({}, {price:8.99})).toBe(false);
  expect(check({}, {price:12.01})).toBe(false);
});

function intradaySnapshot(mini: boolean) {
  start();
  vi.stubGlobal("window",{setTimeout,clearTimeout});
  const series = Array.from({length:125},(_,i)=>({
    iso:new Date(Date.UTC(2026,11,9 - 124 + i)).toISOString().slice(0,10),o:23,h:23.53,l:22,c:23.3,
  }));
  const end = series[124].iso;
  const tip = {...anchor,kind:"stroke",start_date:series[123].iso,end_date:end,
    price_low:22,price_high:23.93,label_cn:"上升笔延伸中"} as const;
  const fresh = series.map(b=>b.iso===end?{...b,h:23.93,c:23.93}:b);
  const basis = {symbol,adjust_mode:"qfq",adj_applied:false,period:"day",range:"6m",latest_trade_date:end,bar_count:125};
  const overlay = {...data,...basis,latest_bar_high:23.93,latest_bar_low:22,latest_bar_close:23.93,
    visible_price_digest:visiblePriceDigest(fresh),anchors:[tip],
    strokes:[{...tip,start_price:22,end_price:23.93}]} as unknown as ChanOverlayResponse;
  const chartKey = mini ? marketQueryKeys.kline(symbol,"day","6m","qfq")
    : chartQuoteKey(user.user_id,symbol,"day","6m","qfq");
  client.setQueryData(key,overlay);
  client.setQueryData(chartKey,{...basis,bars:series});
  const chartRead = vi.spyOn(api,"kline").mockResolvedValue({...basis,bars:fresh} as UniversalKlineResponse);
  const overlayRead = vi.spyOn(api,"getChanOverlay").mockResolvedValue(overlay);
  function render() {
    effects.capture=true;
    effects.fns=[];
    const shown = client.getQueryData<UniversalKlineResponse>(chartKey)!;
    const page = view(mini ? <ChanMiniChartCard symbol={symbol} context={{...meta,adjApplied:false}} anchors={[tip]}/>
      : <ChanInteractiveLayer {...props} bars={shown.bars} rawBarCount={125} />);
    effects.capture=false;
    const cleanup = effects.fns.slice(mini ? -2 : -6).map(f=>f());
    return {...page,unmount:()=>cleanup.forEach(stop=>stop?.())};
  }
  return {chartRead,overlayRead,chartKey,render};
}

it.each([false,true])("同尾日同根数的异价立即停画，强刷后回写对应行情并恢复定位，小图 %s",async mini=>{
  const {chartRead,overlayRead,chartKey,render}=intradaySnapshot(mini);
  const first=render();
  expect(first.html).toContain("正在核对最新行情");
  expect(first.html).not.toContain("定位上升笔");
  if (mini) expect(first.html).not.toMatch(/<canvas|在看盘图展开缠论/);
  else expect(first.html).toMatch(/<canvas[^>]*hidden/);
  await vi.advanceTimersByTimeAsync(500);
  expect(chartRead).toHaveBeenCalledWith(symbol,"day","6m",{adjust:"qfq",refresh:true});
  expect(overlayRead).toHaveBeenCalledOnce();
  expect(client.getQueryData<UniversalKlineResponse>(chartKey)?.bars.at(-1)?.h).toBe(23.93);
  first.unmount();
  const aligned=render();
  expect(aligned.html).not.toMatch(/正在核对最新行情|<canvas[^>]*hidden/);
  if (mini) expect(aligned.html).toContain("定位上升笔延伸中");
  await vi.advanceTimersByTimeAsync(1600);
  expect(chartRead).toHaveBeenCalledOnce();
  aligned.unmount();
});

it.each([false,true])("持续异价时自动强刷两次，手动重试，退出停止，小图 %s",async mini=>{
  const {chartRead,chartKey,render}=intradaySnapshot(mini);
  chartRead.mockResolvedValue(client.getQueryData<UniversalKlineResponse>(chartKey)!);
  const first=render();
  await vi.advanceTimersByTimeAsync(2500);
  expect(chartRead).toHaveBeenCalledTimes(2);
  first.unmount();
  const failed=render();
  expect(failed.html).toContain("行情口径暂未对齐");
  expect(failed.html).not.toContain("定位上升笔");
  failed.click("重试");
  expect(chartRead).toHaveBeenCalledTimes(3);
  failed.unmount();
  await vi.advanceTimersByTimeAsync(2200);
  expect(chartRead).toHaveBeenCalledTimes(3);
});
