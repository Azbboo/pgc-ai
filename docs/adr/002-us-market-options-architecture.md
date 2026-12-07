# ADR-002 · PGC-AI 多市场演进与美股期权工作台目标架构决策

- **状态**：已批准（2026-12-01）
- **前置依赖**：[ADR-001 · 商业化多用户目标架构](001-commercial-architecture.md)（Phase 0 → Phase 4 已完成）
- **适用范围**：`apps/web`、`services/quant-api`、`services/quant-worker`、`packages/api-contract`、`docker-compose.yml`

---

## 1. 背景与演进战略

PGC-AI 已完成面向 A 股的多用户商业化底座重构（Next.js 15 App Router + FastAPI 垂直领域 + PostgreSQL/Alembic + Redis + DuckDB 只读分析层 + 独立 `quant-worker`）。下一阶段的核心业务演进是**接入美股数据**，采取「**一期聚焦美股期权精锐看盘闭环 → v1.1 深化波动率/财报专题 → 二期平滑延展美股正股**」的渐进路径：

- **一期（Phase U1–U4，美股期权 v1.0）**：锁定高流动性核心精锐池（20~30 只标的），交付完整的美股期权综合盯盘工作台；同时在底层数据模型、连接器抽象与路由体系上一步到位完成多市场化，避免二期扩展美股正股时推翻重构。
- **v1.1 增强**：补齐 IV 期限结构（Term Structure）、波动率偏度（Skew）及财报前隐含涨跌幅（Expected Move）专题分析。
- **二期（Phase 2，美股正股）**：复用既有 `USMarketAdapter`、美东交易时段状态机与 `/us/*` 顶栏多市场框架，无缝挂载美股正股全市场搜索、盘前/盘后/夜盘 K 线、美股选股与复盘视图。

---

## 2. 七项核心架构与产品决策

### 决策 1：产品定位与 v1.0 功能边界
一期定位为**综合期权盯盘工作台**（延续 PGC-AI 高密度实时看盘 + 异动雷达 + 沙盘推演 + AI 副驾驶基因），v1.0 首期交付五大核心闭环模块：
1. **标的 K 线 + T 型期权链**：支持 `0DTE` / 周度 / 月度到期日快速切换、ITM/OTM 高亮、Bid/Ask/Mid/IV/Delta/Gamma/Theta/Vega/Vol/OI 高密度展示，点击任意合约直达沙盘与 AI 对话上下文。
2. **GEX 伽马墙与最大痛点结构叠加**：基于全链持仓与 Gamma 实时计算净 Gamma 敞口（GEX）、Zero Gamma Flip（零伽马翻转位）、Call/Put OI Wall 与 Max Pain（最大痛点），并将关键结构价位直接叠加绘制在标的 `lightweight-charts` 主图 K 线上。
3. **异动大单流雷达（Unusual Flow）**：围绕核心精锐池过滤大额权利金与 `Vol/OI` 突变异动合约，支持按方向情绪、到期天数与权利金门槛筛选。
4. **盈亏与 Greeks 推演沙盘（Payoff & Greeks Lab）**：支持单腿、垂直价差（Vertical Spread）、跨式/宽跨式（Straddle/Strangle）等多腿策略构建，提供标的价格、IV 变动（模拟 IV Crush）与剩余天数（T+N）实时滑块推演。
5. **期权专属盯盘告警规则**：扩展既有 `monitor_rules` 引擎，支持合约价格、IV 异动及标的触及 GEX 关键墙位（Call Wall / Put Wall / Zero Gamma）时经 Redis Pub/Sub 推送实时提醒。

> 注：IV 期限结构 / Skew 曲面与财报 Expected Move 专题规划在 **v1.1**；系统化卖方波动率扫描（Wheel / Iron Condor 选股器）作为后续迭代扩展。

---

### 决策 2：一期精锐标的池与二期正股底座预留
- **一期覆盖范围**：收敛在 **20~30 只极高流动性核心美股期权标的**（默认包含指数 ETF：`SPY`、`QQQ`、`IWM`、`TLT`、`GLD`；科技与 Mag7：`NVDA`、`AAPL`、`MSFT`、`AMZN`、`META`、`GOOGL`、`TSLA`、`AMD`、`AVGO`、`NFLX`、`PLTR`；高波与中概代表：`COIN`、`MSTR`、`BABA`、`PDD`、`BILI` 等），**一期不开放全市场 4,000+ 长尾标的搜索**，将算力、带宽与界面打磨集中在极致核心体验上。
- **动态配置化**：核心精锐池存储于 PostgreSQL `us_universe_symbols` 表并由管理员 RBAC（`require_admin`）维护，严禁在业务代码中硬编码死名单。
- **正股演进预留**：所有底层资产主键、行情契约与用户态表统一采用 `(market, asset_class, symbol)` 多市场分类，确保二期接入美股正股全市场时零 Schema 破坏性重构。

---

### 决策 3：数据源选型、抽象适配与合规路径
- **一期使用形态**：个人自用 / 小圈子内测。
- **首选供应商**：接入 **Massive（原 Polygon.io）Options & Stocks API**。
- **统一适配器抽象（`USMarketAdapter`）**：在 `services/quant-api/app/connectors/us_market/` 抽象协议无关接口（标的快照、K 线聚合、期权链快照、逐笔/流式订阅），首期落地 `MassiveAdapter`，将供应商字段格式与核心量化计算彻底解耦。
- **Starter / Advanced 双模优雅降级**：
  - **开发与验证阶段（Massive Starter，15 分钟延迟快照）**：通过定时拉取核心池全链快照驱动 GEX/Max Pain/盈亏沙盘，异动流雷达自动切换为「快照间隔成交量增量 + Vol/OI 突变估算」模式，并在界面清晰标注数据延迟状态；
  - **实盘验证阶段（Massive Advanced，实时 OPRA WebSocket）**：同一套代码在检测到实时权限后自动启用 WebSocket 逐笔成交 + NBBO 主动买卖向判定与 Sweep 归集，**严禁伪造任何模拟价格或假异动单**。
- **商业化合规演进**：若未来转向公网多用户商用，需遵守 OPRA 交易所商业再分发授权规范（升级 Massive 商用授权 / 切换 Databento Enterprise / 或对未付费用户降级为延迟与盘后衍生结构信号）。
- **密钥零泄露**：`MASSIVE_API_KEY` 仅从服务端环境变量读取（`SecretStr`），严禁出现在前端包、日志、异常堆栈或 Git 提交中。

---

### 决策 4：前端多市场工作台融合、配色与术语规范
- **顶栏全局市场切换**：在既有 44px `TopWorkstationBar` 最左侧品牌旁新增 **「A股 | 美股」全局市场切换胶囊**。
  - 切换为 **A股** 时，完整保留现有 `/`, `/screener`, `/theme`, `/echelon`, `/review` 五视图、上证/创业板/科创50指数条与 A 股盘段状态，零破坏现有体验；
  - 切换为 **美股** 时，顶栏指数条切换为 `SPY` / `QQQ` / `IWM` / `VIX`，状态灯切换为美东盘段（盘前 / 盘中 / 盘后 / 休市，自动标注美东与北京时间），`⌘K` 搜索作用域切至美股精锐池，主导航切换为美股专属 App Router 路由：
    - `/us/options`：**期权看盘**（锁屏三栏工作台：左「精锐池 + IVR/净Gamma」、中「标的 K 线 + T 型期权链/GEX 墙」、右「AI 期权副驾驶 / 异动流 / 盈亏沙盘 / 盯盘规则」）
    - `/us/flow`：**异动雷达**（全核心池异动大单流瀑布、权利金统计与多空情绪汇总）
    - `/us/lab`：**策略沙盘**（多腿组合构建器、盈亏/Greeks 情景推演与轻量模拟/记录账本）
    - `/us/stocks`（二期预留）：**美股正股**
    - `/us/review`（二期预留）：**美股复盘**
- **涨跌配色规范**：全站默认统一沿用 **红涨（`#F23645`）绿跌（`#089981`）**，并在右上角「设置」弹窗提供**「涨跌配色方案（红涨绿跌 / 绿涨红跌）」**用户级偏好开关（持久化至本地/用户设置）。
- **美股期权术语规范**：采用**「中文主界面 + 国际通用期权简称」**——允许在美股界面自然使用 `Call` / `Put`、`IV` / `IVR`、`Delta` / `Gamma` / `Theta` / `Vega`、`OI`、`GEX`、`0DTE`、`Max Pain`、`ITM` / `ATM` / `OTM` 等交易者标准术语，并配中文悬停释义 Tooltip；但研发与工程词（`API`、`JSON`、`DuckDB`、`Redis`、`WebSocket`、`Polygon`、`Massive`、`OPRA`、`JWT` 等）依然严格禁止暴露在主界面。

---

### 决策 5：存储分层、Schema 演进与 Worker 物理隔离
严格延续 ADR-001 的四层架构，并针对美股期权高频/长代码/跨时区特征做如下隔离设计：

1. **PostgreSQL OLTP 共享演进（Alembic `0002_multi_market_and_us_options`）**：
   - **既有表向后兼容扩展**（`user_watchlists`、`monitor_rules`、`agent_messages`）：
     - `symbol` 由 `VARCHAR(12)` 扩至 `VARCHAR(32)`（完整容纳 21~23 位 OCC 合约代码如 `O:NVDA261218C00150000`）；
     - 新增 `market VARCHAR(8) NOT NULL DEFAULT 'CN_A'`（枚举 `CN_A` / `US`）、`asset_class VARCHAR(16) NOT NULL DEFAULT 'EQUITY'`（枚举 `EQUITY` / `OPTION` / `ETF`）；
     - `monitor_rules` 额外新增 `underlying_symbol VARCHAR(16)` 与 `meta_json TEXT`（承载 IV 阈值、GEX 墙触发条件等结构化规则参数），`user_watchlists` 主键演进为 `(user_id, market, symbol)`。
   - **新增美股期权专用 OLTP 表**：
     - `us_universe_symbols`：核心精锐池配置（`symbol`, `name_cn`, `sector`, `asset_class`, `enabled`, `sort_order`, `updated_at`）；
     - `us_option_strategies`：用户保存的盈亏沙盘多腿策略模板与推演快照；
     - `us_option_positions`：轻量化期权模拟/记录账本（合约代码、标的、方向、腿位分组、开仓均价、张数、开/平仓时间、状态与复盘笔记）。
2. **Redis 实时热数据层（共享实例，独立 Key 命名空间）**：
   - `pgc:us:quote:{symbol}`：核心池标的最新现货与盘前/盘后报价；
   - `pgc:us:chain:{underlying}:{expiration}`：全链结构化快照（含 Bid/Ask/Mid/IV/Greeks/Vol/OI）；
   - `pgc:us:structure:{underlying}`：实时计算好的 GEX 分布、Zero Gamma Flip、Call/Put Wall、Max Pain；
   - `pgc:us:flow:recent`：异动大单流环形列表（支持按标的与权利金过滤）；
   - `pgc:us:sf:{key}`：Single-Flight 分布式防击穿锁；
   - 独立 Pub/Sub 频道：`pgc:us:ticks`、`pgc:us:flow`、`pgc:us:alerts`，由 FastAPI WebSocket 网关 `/ws/us/options` 扇出至前端。
3. **独立美股 DuckDB + Parquet 历史分析层**：
   - 物理独立于 A 股 `pgc_ai_20d.duckdb`，建立 `data/pgc_us_options.duckdb` 与按月分区 Parquet 目录 `data/us_parquet/`；
   - 美东盘后（16:30 ET）落盘每日 EOD 期权链快照、标的日/分钟 K 线、252 交易日历史 IV/IVR 序列与历史 GEX 轨迹，支撑 IV Rank 计算、盘后复盘与后续研究回测，与 A 股读写彻底无锁冲突。
4. **独立后台采集进程 `quant-worker-us`**：
   - 在 `services/quant-worker/worker/` 新增独立入口 `us_main.py`（及 `docker-compose.yml` 独立服务 `quant-worker-us`），内置基于 `zoneinfo("America/New_York")` 的美东夏/冬令时与盘段状态机（`PRE_MARKET` 04:00–09:30 ET、`REGULAR` 09:30–16:00 ET、`INDEX_EXTENDED` 16:00–16:15 ET、`AFTER_HOURS` 16:00–20:00 ET、`CLOSED`）；
   - 负责核心池期权链与标的采集、GEX/Max Pain 增量计算、异动大单过滤、期权告警规则评估及盘后 EOD Parquet 归档；与 A 股 Worker 完全进程隔离、互不影响重启与稳定性。

---

### 决策 6：核心期权量化计算引擎规范
在 `services/quant-api/app/engines/us_options/` 下按单一职责分包（严控单文件 `< 500` 行）：
- **`pricing_bsm.py`**：Black-Scholes-Merton 理论定价、隐含波动率反推（Brent/Newton-Raphson 混合收敛）及一/二阶 Greeks 计算。用于盈亏沙盘 T+N 曲线与 IV Crush 滑块实时推演，并对上游 Greeks 缺失或盘前/盘后场景提供数值兜底；强制防御 `T <= 0`、`sigma <= 0`、`spot <= 0` 除零与奇点，输出严禁出现 `NaN` / `Infinity`。
- **`gex_engine.py`**：按做市商净敞口口径（Call 正 Gamma、Put 负 Gamma）计算各行权价 `GEX = OI × Gamma × 100 × Spot² × 0.01`，输出总净 GEX、Zero Gamma Flip（插值过零点）、最大 Call Wall / Put Wall 与各到期日 Max Pain。
- **`flow_detector.py`**：双模异动检测（Starter 快照增量模式 vs Advanced 逐笔 NBBO 主动性/Sweep 归集模式），统一输出标准化 `OptionFlowEvent` 模型。

---

### 决策 7：AI 期权副驾驶与轻量化组合账本边界
- **AI 上下文增强**：在 `domains/copilot/` 新增美股期权领域上下文构建器，自动注入当前标的现货价、涨跌幅、IVR、最近 3 个关键到期日摘要、GEX Call/Put Wall、Zero Gamma Flip、Max Pain 及近 30 分钟异动大单；复用既有平台 LLM 托管与用户小时配额限流。
- **自然语言策略一键回填沙盘**：支持用户输入交易观点与风控预算（如「NVDA 下周温和看涨到 155，单笔最大亏损 ≤ \$500」），AI 返回经 Pydantic 严格校验的 `OptionStrategyDraft`（合法 OCC 合约腿位、买卖方向、张数与逻辑拆解），前端渲染结构化卡片并支持**一键载入盈亏沙盘**。
- **轻量化期权模拟/记录账本**：允许用户将沙盘策略一键记入 `us_option_positions`，盘中结合 Redis 最新期权链快照自动计算浮动盈亏与**组合汇总 Greeks（净 Delta / Gamma / Theta / Vega）**，并支持平仓记账与复盘；**一期不对接任何券商实盘下单或账户鉴权**，仅在架构上预留 `BrokerAdapter` 扩展位。

---

## 3. 分阶段实施路线图

| 阶段 | 目标与核心交付物 | 关键验收门禁 |
| :--- | :--- | :--- |
| **Phase U1 · 多市场底座与数据通道** | Alembic `0002` 迁移（扩 `symbol(32)` + `market` + 新增美股表）；`USMarketAdapter` + `MassiveAdapter`（Starter/Advanced 双模）；美东时段状态机；`quant-worker-us` 骨架与独立 `pgc_us_options.duckdb` 初始化 | `alembic upgrade/downgrade` 幂等通过；Starter 密钥实测拉通 20~30 核心池链快照并写入 Redis 与 Parquet；零密钥泄露 |
| **Phase U2 · 量化引擎与美股 API 契约** | `pricing_bsm.py`、`gex_engine.py`、`flow_detector.py`；新增 `/api/v1/us/*` 垂直领域路由与 `/ws/us/options` 推送网关；期权 `monitor_rules` 评估接入；自动导出更新 `packages/api-contract` | BSM / GEX / Max Pain 单元测试覆盖 `T→0`、深度虚值、零成交量等边界条件；`ruff` + `pytest` 全绿 |
| **Phase U3 · 美股工作台前端（v1.0 MVP）** | `TopWorkstationBar`「A股 \| 美股」全局切换与设置页红/绿配色互换；`/us/options` 三栏工作台（精锐池 + K 线叠加 GEX/痛点墙 + T 型链 + 异动/告警）；`/us/flow` 异动雷达；`/us/lab` 盈亏沙盘 | 一屏锁屏无溢出；WebSocket/图表/ResizeObserver 切换市场无内存泄漏；`typecheck` + `lint` + `test` + `build` 全绿 |
| **Phase U4 · AI 副驾驶与模拟账本闭环** | AI 期权结构解读与 `OptionStrategyDraft` 一键回填沙盘；`us_option_positions` 模拟/记录账本与组合总 Greeks 实时监控；端到端联调与盘后 EOD 归档验真 | 沙盘→记账→实时 Greeks→平仓复盘完整闭环；未登录访客严格只读隔离；管理员动态维护精锐池生效 |
| **v1.1 · 波动率与财报深化** | IV 期限结构图、Skew 偏度曲线、252D IV Rank 榜单、财报前 Expected Move 历史兑现率分析 | 独立 DuckDB/Parquet 历史库支撑 252D IVR 计算 |
| **Phase 2 · 美股正股全市场演进** | 复用 `MassiveAdapter` 与 `/us/*` 框架，开放 `/us/stocks`（美股全市场代码秒搜、盘前/盘中/盘后 K 线与美股选股/复盘视图），视商业进展评估 OPRA 商用授权与券商只读持仓同步 | 零 OLTP 破坏性迁移接入全美股正股目录与行情 |
