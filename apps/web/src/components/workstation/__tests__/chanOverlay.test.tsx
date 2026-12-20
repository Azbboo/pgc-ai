import React from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { beforeEach, expect, it, vi } from "vitest";
import { client, view, stock } from "@/components/advisor/__tests__/advisorFixtures";
import { useChanOverlayStore } from "@/stores/chanOverlayStore";
import { useTerminalStore } from "@/stores/useTerminalStore";
import { OPTIC_THEMES } from "@/lib/themeRegistry";
import { getThemeColors } from "@/lib/themeColors";
import type { ChanOverlayResponse, ChanSignalItem } from "@/lib/chanApi";
import { ChanPeriodAdjustHint, ChanSignalButtons } from "../ChanInteractiveLayer";
import { Indicators, ToolPopover } from "../ChartToolPopover";
import { marketQueryKeys } from "@/hooks/useMarketQueries";
import { sanitizeAshareBars } from "@/lib/klineHelpers";
import type { UniversalKlineBar } from "@/types/terminal";
import { ProKlineChart } from "../ProKlineChart";
import { chanBarLocator, paintChanOverlay } from "../chanCanvas";
import { chanLineColors } from "../useChanChartOverlay";

const signal: ChanSignalItem = {
  kind: "buy1", side: "buy", label_cn: "一买", signal_id: "b1", divergence_pair_id: "d1",
  anchor_date: "2026-12-01", anchor_index: 1, confirmed_date: "2026-12-10", confirmed_index: 10,
  invalidation_cn: "跌破 10.30 元失效", invalidation_price: 10.30, area_shrink_pct: 33,
  pivot_id: "p", price: 10.30, reason_cn: "底背驰，绿柱面积萎缩 33%",
};
const desk = useTerminalStore.getState;
const store = useChanOverlayStore.getState;
beforeEach(() => useChanOverlayStore.setState(useChanOverlayStore.getInitialState()));

it("默认隐藏，手动关闭后尊重当前会话，手动重开恢复自动跟随", () => {
  expect(desk().showChan).toBe(false);
  expect(store().layers).toEqual({ strokes:true, pivots:true, signals:true, fractals:false });
  store().enableChanAuto();
  expect(desk().showChan).toBe(true);
  store().toggleChanManual(false);
  store().enableChanAuto();
  expect(desk().showChan).toBe(false);
  store().toggleChanManual(true);
  expect(store().autoDismissedSession).toBe(false);
  store().toggleLayer("fractals");
  expect(store().layers.fractals).toBe(true);
});

it("指标面板的缠论结构主开关控制四个子开关", () => {
  function Menu() {
    const element = Indicators({});
    expect(element.type).toBe(ToolPopover);
    return element.props.children(vi.fn());
  }
  const closed = view(<Menu />);
  expect(closed.html).not.toContain("顶底分型");
  closed.click("缠论结构");
  const open = view(<Menu />);
  for (const text of ["笔（含右缘延伸）", "中枢区间", "买卖点与背驰", "顶底分型"]) expect(open.html).toContain(text);
  open.click("顶底分型");
  expect(store().layers.fractals).toBe(true);
});

it("分时和复权、周期提示逐项对齐", () => {
  useTerminalStore.setState({ showChan:true, klinePeriod:"intraday", klineAdjustMode:"none", activeSymbol: stock.symbol });
  const hint = () => view(<ChanPeriodAdjustHint />);
  expect(hint().html).toContain("分时图暂不标注缠论结构");
  hint().click("切至日K查看");
  expect(desk().klinePeriod).toBe("day");
  store().setAiChanContext({ ...stock, period:"day", adjustMode:"qfq" });
  hint().click("切换前复权对齐");
  expect(desk().klineAdjustMode).toBe("qfq");
  store().setAiChanContext({ ...stock, period:"month", adjustMode:"none" });
  hint().click("切至月K对齐");
  expect(desk().klinePeriod).toBe("month");
  expect(hint().html).toBe("");
});

function contrast(a: string, b: string) {
  function luminance(hex: string) {
    return hex.slice(1).match(/../g)!.reduce((sum, v, i) => {
      const c = Number.parseInt(v, 16) / 255;
      return sum + [.2126,.7152,.0722][i] * (c <= .04045 ? c/12.92 : ((c+.055)/1.055) ** 2.4);
    },0);
  }
  const x = luminance(a), y = luminance(b);
  return (Math.max(x,y) + .05) / (Math.min(x,y) + .05);
}

it.each(OPTIC_THEMES)("%s 双配色主副图各自裁切，柔化可逆，文字与底色有足够对比", theme => {
  for (const scheme of ["red-up","green-up"] as const) {
    const pal = getThemeColors(theme, scheme);
    const rect = vi.fn(), fillText = vi.fn();
    const ctx = new Proxy({ rect, fillText, measureText: () => ({ width: 72 }) }, {
      get: (obj,key) => Reflect.get(obj,key) ?? vi.fn(),
    }) as unknown as CanvasRenderingContext2D;
    const data = {
      strokes:[{start_date:"a",end_date:"b",start_price:10,end_price:12,direction:"up",is_confirmed:false}],
      pivots:[{start_date:"a",end_date:"b",zd:10,zg:12}], signals:[signal],
      fractals:[{kind:"top",price:12,anchor_date:"b"}],
      divergence_pairs:[{start_date:"a",first_end_date:"b",second_start_date:"b",end_date:"c",area_shrink_pct:33}],
    } as ChanOverlayResponse;
    const hits = paintChanOverlay(ctx, { data, pal, x:d => d === "a" ? -12 : d === "b" ? 156 : 230,
      y:p => 450-p*30, plotW:320, maxY:260, chartHeight:380, macd:true, layers:{ ...store().layers, fractals:true } });
    expect(rect.mock.calls).toEqual([[0,0,320,260],[0,260,320,120]]);
    expect(hits[0].signal).toEqual(signal);
    expect(fillText.mock.calls.flat().join(" ")).toMatch(/柱面积 -33%/);
    expect(contrast(pal.ink1,pal.panelBg)).toBeGreaterThanOrEqual(4.5);
    for (const color of Object.values(chanLineColors(pal,true))) expect(color).toMatch(/0\.3[2-8]\)$/);
    expect(chanLineColors(pal,false)).toMatchObject({ma5:pal.optic, ma60:pal.axisText, bU:pal.purpleRgba(.7)});
  }
});

it("点击徽标触发联动并显示信号、确认日与失效位", () => {
  const activate = vi.fn();
  const element = <ChanSignalButtons activate={activate} hits={[{signal,x:100,y:170,width:42}]} />;
  view(element);
  const button = vi.mocked(React.createElement).mock.calls.find(([tag]) => tag === "button");
  (button?.[1] as { onClick: (e: object) => void }).onClick({stopPropagation:vi.fn()});
  expect(activate).toHaveBeenCalledWith("b1");
  const html = renderToStaticMarkup(React.cloneElement(element, { active: activate.mock.calls[0][0] }));
  for (const label of ["一买","已确认","2026-12-10","失效位","萎缩","10.30"]) expect(html).toContain(label);
});

it.each([1, 2])("第 %i 根零价线被过滤时仍按原始窗口、根数与尾日核对", bad => {
  const bars = ["2026-12-01","2026-12-02","2026-12-03"].map((iso, i) =>
    ({iso, h:11, l:9, o:10, c:i === bad ? 0 : 10})) as UniversalKlineBar[];
  const clean = sanitizeAshareBars(bars);
  expect(clean).toHaveLength(2);
  useTerminalStore.setState({showChan:true, klineRange:"1y", klineAdjustMode:"none"});
  const key = marketQueryKeys.chanStructure(stock.symbol,"day","6m","none");
  const overlay = {symbol: stock.symbol, period:"day", range:"6m", adjust_mode:"none", adj_applied:false,
    latest_bar_high:11, latest_bar_low:9, latest_bar_close:10,
    bar_count:bars.length, latest_trade_date:bars.at(-1)?.iso, strokes:[{}], watch_note_cn:"右侧仍在延伸中"};
  const render = (price?: number) => view(<ProKlineChart compact symbol={stock.symbol}
    liveTick={price ? {symbol:stock.symbol, trade_date:clean.at(-1)!.iso, synced_at:"14:03",
      price, pct_chg:null, vwap:null} : undefined} period="day" klineRange="6m"
    adjusted={false} bars={bars} prevClose={10} chipBins={[]} showMA showBoll={false} showChip={false}
    subIndicator="macd" pickMode={null} trigPrice={0} stopPrice={0} opticTheme="console" onPickPrice={vi.fn()} />).html;
  client.setQueryData(key, overlay);
  const html = render();
  expect(html).toContain("右侧仍在延伸中");
  // Same raw bars, but the chart now displays a newer trade at the high or low.
  for (const tick of [11.4, 8.9, 10.7]) {
    expect(render(tick)).toContain("正在核对最新行情");
    expect(render(tick)).toMatch(/aria-label="缠论结构"[^>]*hidden/);
  }
  expect(html).not.toMatch(/正在核对最新行情|aria-label="缠论结构"[^>]*hidden/);
  for (const mismatch of [{bar_count:2},{latest_trade_date:"2026-12-02"},{adj_applied:true},{range:"1y"}]) {
    client.setQueryData(key,{...overlay,...mismatch});
    expect(render()).toContain("正在核对最新行情");
  }
});

it("小图按原始笔跨度裁剪左端，忽略不在窗口内的端点", () => {
  const bars = ["c","d","e","f"].map(iso => ({iso}));
  const strokes = [
    {start_date:"a",end_date:"d",start_idx:21,end_idx:31,start_price:10,end_price:20,direction:"up",is_confirmed:true},
    {end_date:"z",end_idx:99},
  ] as ChanOverlayResponse["strokes"];
  const locate = chanBarLocator(bars,strokes);
  expect(locate("a",21)).toBe(-9);
  expect(locate("b",29)).toBe(-1);
  expect(locate("d",31)).toBe(1);
  expect(chanBarLocator(bars,strokes.slice(1))("a",21)).toBe(-1);
  const moveTo = vi.fn(), lineTo = vi.fn();
  const ctx = new Proxy({moveTo,lineTo},{get:(obj,key) => Reflect.get(obj,key) ?? vi.fn()}) as unknown as CanvasRenderingContext2D;
  paintChanOverlay(ctx, {data:{strokes:strokes.slice(0,1)} as ChanOverlayResponse, mini:true,
    layers:{...store().layers,pivots:false,signals:false}, pal:getThemeColors("console","red-up"),
    x:(date,idx) => (locate(date,idx)+.5)*10, y:p=>p, plotW:40, maxY:176, chartHeight:176});
  expect(moveTo).toHaveBeenCalledWith(-85,10);
  expect(lineTo).toHaveBeenCalledWith(15,20);
});

it.each([390, 322, 264, 760])("宽度 %i 下多组柱面积徽标分行避让且留在副图", plotW => {
  const fillText = vi.fn();
  const ctx = new Proxy({fillText, measureText: () => ({width:78})}, {
    get:(obj,key) => Reflect.get(obj,key) ?? vi.fn(),
  }) as unknown as CanvasRenderingContext2D;
  const data = { divergence_pairs:[32,48,65].map((v,i) => ({
    start_date:"10", first_end_date:"50", second_start_date:String(75+i*4), end_date:String(110+i*4),
    signal_id:"s"+i, kind:"bullish", area_shrink_pct:v,
  })), signals:[], strokes:[], pivots:[], fractals:[] } as unknown as ChanOverlayResponse;
  paintChanOverlay(ctx, { data, pal:getThemeColors("daylight","red-up"), x:Number, y:Number, active:"s2",
    macd:true, layers:store().layers, plotW, maxY:220, chartHeight:320, readoutBounds:{right:210,bottom:242} });
  expect(fillText.mock.calls.map(([s])=>s)).toEqual(["柱面积 -65%","柱面积 -32%","柱面积 -48%"]);
  const positions = fillText.mock.calls.map(([,x,y])=>[x-6,y-8.5]);
  for (const [i,[left,top]] of positions.entries()) {
    expect(left).toBeGreaterThanOrEqual(Math.min(200,Math.round(plotW*.45)));
    expect(left+90).toBeLessThan(plotW);
    if (plotW === 390) expect(left+90).toBeLessThan(332);
    expect(left > 210 || top > 242).toBe(true);
    expect(top).toBeGreaterThanOrEqual(222);
    expect(top+17).toBeLessThan(320);
    for (const [x,y] of positions.slice(0,i)) expect(Math.abs(left-x)>=90 || Math.abs(top-y)>=17).toBe(true);
  }
});

it.each([false, true])("连续有效序号抵消窗口中间与左侧的零价行，左侧含坏行 %s", extra => {
  const bars = sanitizeAshareBars([10,11,12,13].map(i => ({ iso:"2026-12-"+i,
    o:10, h:12, l:9, c:i === 11 ? 0 : 10 })) as UniversalKlineBar[]);
  const stroke = {start_date:"2026-12-07",end_date:"2026-12-13",start_idx:7,end_idx:13,
    valid_start_index:7,valid_end_index:extra ? 11 : 12,start_price:10,end_price:20,direction:"up",is_confirmed:true};
  const pivot = {...stroke, start_date:"2026-12-06", start_index:6, end_index:13, valid_start_index:6, zd:11,zg:17};
  const data = { strokes:[stroke], pivots:[pivot] } as unknown as ChanOverlayResponse;
  const locate = chanBarLocator(bars,data.strokes);
  const start = extra ? -2 : -3;
  expect(locate(stroke.start_date,stroke.start_idx)).toBe(start);
  expect(locate(stroke.end_date,stroke.end_idx)).toBe(2);
  expect(locate(pivot.start_date,pivot.valid_start_index)).toBe(start-1);
  const x = vi.fn((day:string, idx?:number) => (locate(day,idx)+.5)*10);
  const moveTo = vi.fn(), lineTo = vi.fn(), fillRect = vi.fn();
  const ctx = new Proxy({moveTo,lineTo,fillRect},{get:(o,k)=>Reflect.get(o,k)??vi.fn()}) as unknown as CanvasRenderingContext2D;
  paintChanOverlay(ctx,{data, x, mini:true, y:Number, plotW:30, maxY:176, chartHeight:176,
    pal:getThemeColors("console","red-up"), layers:{...store().layers,signals:false}});
  const [x1,y1] = moveTo.mock.calls.at(-1)!;
  const [x2,y2] = lineTo.mock.calls.at(-1)!;
  expect(y1-x1*(y2-y1)/(x2-x1)).toBeCloseTo(extra ? 13.75 : 15);
  expect(x).toHaveBeenCalledWith(pivot.end_date,pivot.valid_end_index);
  expect(fillRect).toHaveBeenCalledWith(-1,17,26,-6);
});
