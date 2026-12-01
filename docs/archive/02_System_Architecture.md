# 02 · 前后端分离系统架构设计书 (System Architecture)

## 1. 总体分层架构

系统分为四层解耦架构：
1. **外部行情与另类信源层**：
   - `猫爪数据 (meoz)`：盘后与集合竞价批处理源（日线 OHLCV、涨跌停池、连板晋级、龙虎榜席位、融资融券、严重异动偏离指标）。
   - `猫头鹰数据 (meoz-market)`：盘中实时流式源（1分钟 K 线、分笔成交聚合 VWAP 黄线、板块分钟级异动涨速触发）。
2. **量化计算与列式存储层 (`services/quant-api`)**：
   - `DuckDB` 本地分析型数据库承担近 20 交易日热数据高频切片与全历史回测存储。
   - 四大纯函数量化计算引擎：`FunnelScreener`（四级漏斗）、`PullbackValidator`（回踩四维核验）、`SectorAnomalyEngine`（盘中异动定性）、`DriverAttributionEngine`（基本面/身位/玄学三维拆解）。
3. **API 网关层 (`FastAPI`)**：
   - RESTful `/api/v1/*` 提供确定性 JSON 契约，响应耗时目标 `< 35ms`（P95）。
   - WebSocket `/ws/v1/intraday-flash`（盘中可选开启）推送实时板块异动电报。
4. **响应式交互终端层 (`apps/web`)**：
   - Next.js 15 + TypeScript 前端，通过 `useTerminalStore`（Zustand）维护单一可信状态树，驱动五大席位零闪烁切换。

## 2. 前端全局状态机设计 (`useTerminalStore.ts`)

```typescript
export type SeatId = "overview" | "theme" | "select" | "echelon" | "deduction";
export type PoolLens = "ALL" | "PULLBACK" | "LEADER" | "REF";
export type ScenarioKey = "base" | "bull" | "bear";

export interface TerminalState {
  // 导航与时间轴
  activeSeat: SeatId;
  dayIdx: number;              // 0..19 对应近 20 交易日索引，19 为最新交易日
  hoverIdx: number;            // K线十字光标悬停索引
  isReplaying: boolean;

  // 题材台状态
  ovRightTab: "seesaw" | "flash";
  flashFilter: "ALL" | "IGNITE" | "BLEED" | "LAGGARD";
  activeThemeId: string;       // CHIP | HUAWEI | CPO | ROBOT | FINTECH | META_EBB

  // 选股与图表台状态
  poolLens: PoolLens;
  activeSymbol: string;        // 如 "600410.SH"
  paneMode: "dual" | "konly" | "vbp";
  showBoll: boolean;
  pickMode: "trig" | "stop" | null;
  customTrigPrice: number;
  customStopPrice: number;
  riskBudgetPct: 1.5 | 2.5;

  // 梯队与推演台持久化状态
  echelonMode: "TODAY" | "EVO";
  sopStep: 0 | 1 | 2 | 3;
  sopRegime: string;
  sopTheme: string;
  sopPicks: string[];
  activeScenario: ScenarioKey;
  slots: PositionSlot[];       // 固定 5 个仓位槽，防分仓过度发散
  tradeLogs: TradeMirrorEntry[];
}
```

## 3. 双擎 K 线与分时同屏渲染架构
- **TradingView 主引擎 (`TradingViewSuperchart.tsx`)**：
  - 使用 `createChart` 挂载蜡烛图（`CandlestickSeries`）、`MA5 / MA10 / MA20` 均线（`LineSeries`）、可选 `BOLL` 上下轨、底部 `vol_mult_5d` 量比柱状图（`HistogramSeries`，当 `1.5 <= vMult <= 3.0` 时强制着色为琥珀金 `rgba(245,158,11,0.85)`）及 `createPriceLine` 绘制低吸线与止损线。
  - 通过 `subscribeClick` + `series.coordinateToPrice(point.y)` 实现「点图设低吸价 / 设止损价」交互，直接触发右侧赔率测算器重算。
- **自定义 Canvas 增强层（回放幕布与筹码峰 VBP）**：
  - 当 `paneMode === "vbp"` 或处于历史截面回放模式（`dayIdx < 19`）时，叠加或切换至高 DPI `<canvas>` 层，精准绘制 **金色半透明回踩击球带矩形区**、**右侧成交密集筹码峰水平柱** 以及 **`dayIdx` 右侧半透明后验演化区灰幕**。
- **分时均价黄线副图 (`IntradayVWAPChart.tsx`)**：
  - 独立 4 列面板，以昨收价为 `0%` 水平基准虚线，上下对称量纲绘制当日分时价格曲线（`#38BDF8`）与成交额加权均价黄线 VWAP（`#F59E0B`），底部附带红绿分时量柱与盘口承接文字定性。
