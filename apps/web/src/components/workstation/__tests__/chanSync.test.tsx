import React from "react";
import { afterEach, expect, it, vi } from "vitest";
import { client, stock, view } from "@/components/advisor/__tests__/advisorFixtures";
import { useChanOverlayStore as chan } from "@/stores/chanOverlayStore";
import { useTerminalStore as desk } from "@/stores/useTerminalStore";
import { api } from "@/lib/api";
import { marketQueryKeys } from "@/hooks/useMarketQueries";
import { resolveChanFocus } from "@/lib/chanAnchors";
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
