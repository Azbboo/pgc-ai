# ADR-007 · 双引擎板块发现（短线情绪 + 趋势轮动）与 250 日复权选股数据底座架构决策

- **状态**：Phase 1 & Phase 2 已在 `feat/dual-engine` 完成编码、历史实证回放与全栈门禁验收 · 待启动 Phase 3（4 套趋势战法、双轨差异化风控、T+10/T+20 进化与 AI 协同）
- **日期**：2026-12-11
- **适用范围**：`services/quant-api`、`services/quant-worker`、`apps/web`、`packages/api-contract`、`sql/schema.sql`（**美股 `/us/*` 与 `pgc_us_options.duckdb` 保持零侵入物理隔离**）
- **前置依赖**：
  - [ADR-001 · 商业化多用户目标架构](001-commercial-architecture.md)（PostgreSQL OLTP + Redis + DuckDB 只读 OLAP + 独立 `quant-worker`）
  - [ADR-005 · 专业交易 Agent 与回补自进化](005-trading-agent-architecture.md)
  - [ADR-006 · 单一事实源、09:25 竞价选股矩阵与去套话 AI](006-unified-data-auction-ai-architecture.md)（Alembic 已演进至 `0010_research_pool_lifecycle`，本 ADR 迁移编号顺延为 `0011_dual_engine_track`）

---

## 1. 背景、代码级审计根因与「大消费」实证复盘

### 1.1 代码级审计已核实的 10 大板块盲区与 4 大选股暗坑

现有系统以「超短线打板 / 09:25 竞价接力 / 游资连板情绪」为核心基因，对**温和普涨、多日资金慢吸、跨子行业轮动与政策催化驱动**的板块（如大消费、顺周期、红利、机构趋势）存在系统性失明：

1. **真实消费行业被直接拉黑**：`services/quant-api/app/domains/review/panoramic/diffusion_taxonomy.py`（L124–L138）将 `"食品饮料"`、`"服装家纺"`、`"跨境电商"`、`"农业"`、`"养殖"`、`"地产链"` 写入 `NOISE_THEME_TOKENS`，导致消费相关方向在扩散图谱与 `/atlas` 新兴雷达中被硬删除；内置 21 条 `/atlas` 赛道与 11 条产业链图谱中消费赛道为 `0`。
2. **消费政策快讯在上游门禁即被丢弃**：`services/quant-api/app/connectors/research_sources/base.py`（L16–L55）的高价值关键词 `_HIGH_IMPACT_KEYWORDS` 与 `extra_public_feeds.py` 的 `_FIN_KEEP_KEYWORDS` 缺少 `促消费/扩内需/以旧换新/消费券/免税/社零/文旅/零售/首发经济` 等词库，且命中 `atlas_tracks = 0`，导致政策快讯评分仅 22~34 分（`< 55` 门槛），未写入 `intel_catalyst_news` 即被丢弃。
3. **细分子行业碎片化稀释板块合力**：选股、梯队与热力图大量依赖 `stock_directory.industry` 单串细分标签，把「大消费」拆碎成 `食品(92)`、`百货(35)`、`乳制品(23)`、`白酒(19)`、`旅游景点(18)`、`商贸代理(16)`、`其他商业(12)`、`酒店餐饮(9)`、`超市连锁(8)`、`旅游服务(8)`、`渔业(7)`、`商品城(4)` 等近 20 个零散子行业，单个子行业既凑不够 `zt_cnt >= 3` 也过不了 `n >= 15` 门槛。
4. **板块排序强绑定单日短线情绪与原始成交额**：`/review` 仅截取单日 `strength` Top 8、`sector_strength.py` 要求竞价强票 `s5 >= 1`（否则保底 10 分）、`/echelon` 树图与桑基图按原始 `SUM(amount_yi) DESC` 排序（半导体/软件/券商长期霸屏），全站无板块广度（红盘率/中位数）、无相对大盘超额（RS）、无板块量能扩张倍率、无行业 ETF 申赎流向。
5. **主看盘页 `/` 缺乏板块被动发现入口**：顶栏仅指数、左栏 5 个 Tab 全是个股、右栏异动雷达只推送 `limit_pool_history` Top 16 涨停个股 + 静态种子 `sector_anomalies`（且 `sector_anomaly_engine.py` 为死代码并硬编码“主线=硬科技”）。
6. **选股底座 4 大隐蔽数据暗坑**：
   - **暗坑 A（盘中宽表静默清零）**：`domains/strategy/live_intraday_service.py`（L267–L277）盘中构建 `eff_bundle` 时漏传 `emotion_by_date / valuation_by_date / theme_flow_by_date / symbol_themes_by_date / auction_by_date / fd_frames_by_date / seat_winrate_map`，导致盘中策略赛马竞价策略返回空、题材加分失效；
   - **暗坑 B（KPL↔JX 命名空间错位 + `above_ma10` 伪退化）**：`theme_kpl_members`（KPL 码）与 `theme_daily_flow`（JX 码）直接等值关联漏匹配；且 `themedaily_jx` 无 `close` 列导致 `wide_table_hydrator.py` 写入 `close_idx=0.0`，`above_ma10` 静默退化为单日 `pct_chg >= 0`；
   - **暗坑 C（OLAP 全程不复权 + 估值裁切 + 窗口过短）**：DuckDB `screener_daily_snapshot` 无 QFQ 前复权因子（除权除息破坏均线与回测）；`meoz_adapter.py:502` 主动丢弃 `pe_ttm / pb / ps / total_mv / dv_ratio`；默认历史深度仅 10~45 日（`_compute_symbol_rolling_stats` 仅取 21 根 K 线），无法支撑 MA60/MA120 与中期 RS；
   - **暗坑 D（策略与风控单轨偏置）**：11 套策略中 10 套为超短打板/竞价；`strategy_arena` 绕过 `UnifiedSelectionEngine`；`unified_selection/scorer.py:109` 龙虎榜只认 `HOT_MONEY` 无视 `INSTITUTION` / `NORTHBOUND`；`gate.py` 的短线退潮铁闸会一刀切误杀“高位科技退潮→大消费/红利高低切换”。

### 1.2 「大消费」本地真实历史实证复盘（2026-11-12 ~ 2026-12-04）

基于本地 DuckDB `pgc_ai_20d.duckdb` 真实日线与涨停池，将大消费相关 19 个细分子行业（共 508 只非 ST 标的，含 `好当家 600467.SH`、`西安饮食 000721.SZ`、`杭州解百 600814.SH`、`中央商场 600280.SH`、`国芳集团 601086.SH`、`供销大集 000564.SZ`、`家家悦 603708.SH`、`黑芝麻 000716.SZ`、`珠免集团 600185.SH`）做聚合复盘：

| 交易日 | 大消费红盘率 | 大消费均涨 | 相对全市场超额 `RS` | 成交额(亿) | 涨停家数 / 分散子行业数 | 典型代表与现有系统漏盯原因 |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| `2026-11-20` | 4.7% | -4.56% | +0.27% | 981.1 | 3 家 / 2 行业 | `好当家`(渔业) 首板；全市场冰点，消费初现抗跌 |
| **`2026-11-23`** | **79.7%** | **+2.21%** | -0.75% | 971.5 | **11 家 / 7 行业** | `杭州解百`/`上海九百`(百货)、`好当家`/`东方海洋`(渔业 2板)、`金丹科技`(食品 20cm) 齐动；**拆碎后各行业仅 1~2 家涨停，未达任何主线门槛** |
| **`2026-11-25`** | 23.7% | -1.85% | **+1.89%** | 987.9 | **11 家 / 8 行业** | 全市场大跌日，大消费逆势领涨 +1.89%！`杭州解百` 3板、`中央商场`/`国芳集团`/`家家悦`/`桂发祥`/`好当家`/`獐子岛` 齐封板；**短线退潮风控反而在此高低切换日一刀切压制出票** |
| `2026-11-27` | **91.5%** | **+4.55%** | -2.89% | **1219.2** | **17 家 / 7 行业** | 板块成交放量 +28%，`中央商场` 3板、`莲花控股` 首板，全面扩散 |
| `2026-11-30` | **84.8%** | **+2.55%** | -1.27% | **1249.5** | **18 家 / 8 行业** | `好当家` 反包、`莲花控股` 2板、`黑芝麻` 1板、`西安饮食` 温和二连阳；高标进入拥挤分歧前夜 |
| **`2026-12-02`** | **67.1%** | **+1.19%** | -0.19% | 1071.0 | **9 家 / 7 行业** | 高标洗盘后二波轮动：`西安饮食`(酒店餐饮 1板)、`黑芝麻`(食品 3板)、`家家悦`(超市 1板)、`东方海洋`(渔业 1板)；**单子行业涨停均为 1 家，现有系统完全看不到板块共振** |

---

## 2. 决策一 · 双引擎架构与三级统一板块口径

```mermaid
flowchart TD
    SRC["单一事实源 (250日 QFQ DuckDB OLAP + Redis 热缓存)\n日线复权 / 完整估值 / 宽基基准 / ETF份额流 / 个股主力北向融资 / 轻量景气排雷 / 政策情报"] --> TAX
    TAX["三级统一板块口径 (sector_member_map)\nL1 12大超级主线 | L2 行业与精选/KPL概念归一 | L3 行业ETF资金锚"]
    TAX --> E1["引擎 A · 短线情绪/竞价引擎 (保留)\n09:25 板块强度v3 + 连板梯队 + 11套短线战法\n风控: 退潮/冰点铁闸 (ebb/ice) | 核销: T+1/T+3"]
    TAX --> E2["引擎 B · 趋势轮动/泛主线引擎 (新增)\n四维共振板块雷达 (潜伏起势/主线发酵/拥挤过热) + 4套趋势战法\n风控: 宽基体制 + 板块逆势豁免 + 雷区硬拦截 | 核销: T+10/T+20"]
    E1 --> UI["全站触达与协同\n首页左栏「主线」Tab / 右栏真实板块异动 / /theme 双视角 / /screener 双轨矩阵 / /atlas / /agent 早晚报"]
    E2 --> UI
```

### 2.1 三级统一板块口径

1. **L1 超级主线（12 个可配置一级父级聚合，代码定义于 `app/domains/sector/super_sectors.py`）**：
   - **`SUPER_CONSUMER`（大消费）**：聚合 `食品`、`白酒`、`啤酒`、`红黄酒`、`乳制品`、`百货`、`超市连锁`、`其他商业`、`商品城`、`商贸代理`、`酒店餐饮`、`旅游服务`、`旅游景点`、`家用电器`、`家居用品`、`服饰`、`日用化工`、`文教休闲`、`渔业` 等细分行业及对应消费概念（免税、预制菜、首发经济、银发经济、跨境电商零售、冰雪旅游等）。
   - 其余 11 个超级主线：`SUPER_AI_COMPUTE`（算力与 AI 应用）、`SUPER_SEMI_ELEC`（半导体与消费电子）、`SUPER_ROBOT_MFG`（机器人与高端智造）、`SUPER_NEW_ENERGY`（新能源与电力设备）、`SUPER_PHARMA`（医药生物与创新药）、`SUPER_DEFENSE_SPACE`（军工与商业航天/低空）、`SUPER_CYCLICAL_RES`（有色煤炭顺周期）、`SUPER_CHEM_MAT`（基础化工与新材料）、`SUPER_FIN_PROP`（大金融与地产链）、`SUPER_DIVIDEND_UTIL`（公用红利与交运基建）、`SUPER_AGRI_GRAIN`（农林牧渔与种业粮油）。
   - **映射规则**：同一只股票允许按业务实质归属主超级主线（及至多 1 个辅助概念超级主线），按日快照落盘至 `sector_member_map`（`level='SUPER'`），严禁历史回测使用未来成分漂移。
2. **L2 细分化行业与概念板块（彻底根治 KPL↔JX 命名空间错位）**：
   - 接入 MeoZ `theme_industry` / `theme_daily` / `theme_members` 补齐真实行业指数；
   - `theme_daily_flow` 补齐基于 `pct_chg` 复利累乘的合成指数 `close_idx`（基期 `1000.0`），确保 `above_ma10`、`above_ma20` 与 `cum_5d_pct` 100% 真实有效；
   - 在 `sector_member_map` 中以 `(trade_date, level, sector_code, symbol)` 统一承载 `INDUSTRY` 与 `CONCEPT` 映射，并通过规范化板块名称 + 代码桥接表打通 `theme_kpl_members` 与 `theme_daily_flow`，消除静默漏 JOIN。
3. **L3 行业 ETF 资金流锚点**：
   - 通过 MeoZ `etf_basic`、`etf_daily`、`etf_share_size` 每日同步核心宽基及行业代表 ETF（如消费 ETF `159928.SZ`、食品饮料 ETF `515170.SH`、酒 ETF `512690.SH`、旅游 ETF `159766.SZ`、家电 ETF `159996.SZ`、红利 ETF `510880.SH`、半导体 ETF `512480.SH`、人工智能 ETF `159819.SZ`、机器人 ETF `562500.SH`、军工 ETF `512660.SH`、医药 ETF `512010.SH`、有色 ETF `512400.SH`、新能源 ETF `516160.SH`、证券 ETF `512880.SH` 等可配置清单），估算份额变动资金净流 `est_net_inflow_yi = share_chg_wan * close / 1e4`（遇 403 自动降级置零不中断同步）。

### 2.2 清除消费黑名单与补齐图谱/政策词库

- **清除误杀黑名单**：从 `diffusion_taxonomy.py` `NOISE_THEME_TOKENS` 移除 `"食品饮料"`、`"服装家纺"`、`"跨境电商"`、`"农业"`、`"养殖"`、`"地产链"`、`"造纸"`，仅保留纯风格/地域/财报噪声标签。
- **补齐图谱与产业链**：`MAINLINE_CHAIN_SPECS` 新增「大消费（零售百货/食饮白酒/文旅免税/家电家居）」与「顺周期与红利防御」产业链；`anatomy_macro_ext.py` 新增「大消费·内需轮动全景」与「红利与顺周期防御」内置赛道。
- **补齐政策催化词库**：`connectors/research_sources/base.py` `_HIGH_IMPACT_KEYWORDS`、`extra_public_feeds.py` `_FIN_KEEP_KEYWORDS`、`panoramic/helpers.py` 同义词组与 `trading_agent/runtime.py` 选股意图词典统一补入 `大消费/促消费/扩内需/以旧换新/消费券/免税/社零/文旅/百货/零售/商超/餐饮/白酒/食品/首发经济/银发经济/消费补贴/降准降息/红利高股息`。

---

## 3. 决策二 · 四维共振板块发现引擎与全站前端透出

### 3.1 四维共振评分（`0 ~ 100`，零涨停数硬门槛）

针对 `sector_universe_daily` 中的每个 `SUPER` 与 `INDUSTRY`/`CONCEPT` 板块，基于截面百分位计算四维共振得分（遇缺失维度自动重归一化权重，保证防除零与无 `NaN`）：

$$\text{resonance\_score} = 0.25\,S_{\text{广度}} + 0.30\,S_{\text{趋势RS}} + 0.30\,S_{\text{量能资金}} + 0.15\,S_{\text{催化}}$$

- **$S_{\text{广度}}$（25%）**：成分股红盘比例 `red_ratio_pct` + 涨幅中位数 `median_pct` + 跨子行业活跃广度（超级主线看 `zt_sub_industries` 与涨幅 `>=2%` 子行业占比），过滤“单只庄股拉指数”。
- **$S_{\text{趋势RS}}$（30%）**：相对全市场等权/沪深300 的 `rs_1d_pct`、`rs_5d_pct`、`rs_20d_pct` 超额收益 + 站上 `MA10`/`MA20` 趋势确认 + 近 3 日全市场排名爬坡幅度 `rank_delta_3d`（识别从后排悄然走强的方向）。
- **$S_{\text{量能资金}}$（30%）**：板块成交额 5 日量比 `vol_ratio_5d`（温和放量 `1.2x ~ 2.6x` 得分最高，防缩量虚涨与天量见顶）+ 近 5 日主力净流入 `mf_net_5d_yi` + 对应行业 ETF 近 5 日申赎净流 `etf_net_5d_yi`。
- **$S_{\text{催化}}$（15%）**：近 72h 政策/研报/公告催化密度 `catalyst_cnt_72h` 及正向情感净值（催化为 0 时仍可凭盘面 85% 权重触发，不强制依赖新闻）。

### 3.2 四态生命周期分层（每日聚焦 Top 3~5）

| 阶段标签（界面纯中文） | 内部枚举 | 确定性判定条件 | 交易含义 |
| :--- | :--- | :--- | :--- |
| **潜伏起势** | `EMERGING` | `resonance_score >= 66` 且 `rs_20d_pct < 12%`（未过热）且 `(rank_delta_3d >= 8 OR (rs_5d_pct > 1.5 AND vol_ratio_5d >= 1.15) OR (rs_1d_pct >= 1.2 AND zt_sub_industries >= 3))` | **最早发现窗**：温和起势或逆势抗跌切入，早于涨停潮 1~3 日锁定 |
| **主线发酵** | `FERMENTING` | `resonance_score >= 72` 且 `above_ma10 = TRUE` 且 `rs_5d_pct >= 2.0` 且 `(mf_net_5d_yi > 0 OR etf_net_5d_yi > 0 OR zt_sub_industries >= 4)` 且未触及过热门槛 | 趋势主升与扩散确认，适合下钻选板块共振/中军回踩标的 |
| **拥挤过热** | `CROWDED` | `rs_20d_pct >= 18%` 或 `vol_ratio_5d >= 2.8` 且 `mkt_amt_share_pct` 处近 60 日 90%+ 分位或高位大幅放量分歧 | **防追高警示**：提醒止盈/防接盘，不再推荐新开仓追涨 |
| **弱势轮动** | `NEUTRAL` | 其余常态轮动 | 观察位 |

### 3.3 前端与 Agent 触达落点（严格遵守 AGENTS.md 术语与锁屏红线）

- **首页 `/`（一屏锁屏工作台）**：
  - 左栏 `LeftWatchlistPane` 新增「**主线**」Tab：按「潜伏起势 / 主线发酵 / 短线风口」分层呈现当日 Top 板块（含生命周期标签、红盘率、5日相对强弱、ETF/资金流向）；点击板块展开核心领涨/趋势中军清单并直接联动中栏大主图。
  - 右栏 `RightCopilotPane`「异动雷达」移除静态种子 `sector_anomalies`，改为实时/准实时推送真实板块放量、广度异动与生命周期跃迁脉冲（如“大消费触发逆势走强·7个子行业联动”）。
- **`/theme` 主战场**：新增顶栏「`短线风口` | `趋势轮动`」双视角下划线切换，趋势轮动视图展示 12 超级主线与细分化板块的四维雷达、广度、RS、ETF 流向，并支持**一键下钻至 `/screener` 对应板块选股**。
- **`/echelon` & `/atlas`**：`/echelon` 树图/桑基图新增「按共振强度 / 按成交规模」切换；`/atlas` 移除消费黑名单并展示新增的消费与顺周期图谱。
- **`/agent` 作战室与早晚报**：08:50 盘前与 15:40 盘后简报自动点名当日 Top 3~5 潜伏起势/主线发酵方向、催化依据与代表趋势核心，同步注入 AI 副驾驶工具箱。

---

## 4. 决策三 · 选股数据底座升级与 Phase 1 Schema DDL 清单（待审批）

### 4.1 4 大暗坑清扫方案（Phase 1 优先修复）

1. **`live_intraday_service.py` 宽表透传修复**：重建盘中 `eff_bundle` 时完整透传 `emotion_by_date`、`valuation_by_date`、`theme_flow_by_date`、`symbol_themes_by_date`、`auction_by_date`、`fd_frames_by_date`、`seat_winrate_map` 及新增的资金/排雷/基准宽表，并新增防回归单测。
2. **250 交易日全市场 QFQ 前复权体系**：落库 `stock_adj_factors`（`adj_factor`）并在 `screener_daily_snapshot` 冗余 `adj_factor`；`MarketHistoryBundle` 加载与 SQL 统计统一按 `px * (adj_t / adj_latest)` 计算精确前复权 OHLC，历史回填支持 `250` 交易日（日常盘后仅增量写最新 1 日，盘中维持轻量 60s 快照不拖慢步频）。
3. **修复板块映射与合成指数**：`wide_table_hydrator.py` 用复利累乘为 `theme_daily_flow` 计算真实 `close_idx`、`above_ma10`、`above_ma20`；所有选股与风控查询优先走 `sector_member_map`，根治 KPL 与 JX 代码错位。
4. **补全估值字段与全策略接入统一风控**：`meoz_adapter.py` 拉取 `valuation` 时补回 `total_mv,pe_ttm,pb,ps_ttm,dv_ratio`；`strategy_arena` 与 `scan_service` 全量消费估值/复权宽表并统一经过 `UnifiedSelectionEngine`。

### 4.2 Phase 1 数据库 Schema DDL 变更清单（高危节点 #2 · 需用户审批）

> [!IMPORTANT]
> 本清单严格遵循 **100% 增量向后兼容** 原则：仅新增表与 `ADD COLUMN IF NOT EXISTS`，**不删除、不改名、不改类型**任何现有列；不触碰美股库 `pgc_us_options.duckdb`。

#### A. DuckDB OLAP 变更（`sql/schema.sql` + `services/quant-api/app/storage/duckdb_client.py` 幂等迁列）

**1) 3 张现有表增量加列（均带安全默认值）：**

```sql
-- 1. screener_daily_snapshot: 增加前复权因子列（动态计算精确 QFQ，防除权断层）
ALTER TABLE screener_daily_snapshot ADD COLUMN IF NOT EXISTS adj_factor DOUBLE DEFAULT 1.0;

-- 2. daily_valuation: 补齐此前被裁切的完整估值与股息率字段
ALTER TABLE daily_valuation ADD COLUMN IF NOT EXISTS total_mv_yi DOUBLE DEFAULT 0.0;
ALTER TABLE daily_valuation ADD COLUMN IF NOT EXISTS pe_ttm DOUBLE DEFAULT 0.0;
ALTER TABLE daily_valuation ADD COLUMN IF NOT EXISTS pb DOUBLE DEFAULT 0.0;
ALTER TABLE daily_valuation ADD COLUMN IF NOT EXISTS ps_ttm DOUBLE DEFAULT 0.0;
ALTER TABLE daily_valuation ADD COLUMN IF NOT EXISTS dv_ratio DOUBLE DEFAULT 0.0;

-- 3. strategy_pick_outcomes: 扩展波段核销列（供趋势轨 T+10/T+20 与移动止盈进化）
ALTER TABLE strategy_pick_outcomes ADD COLUMN IF NOT EXISTS t10_max_pct DOUBLE;
ALTER TABLE strategy_pick_outcomes ADD COLUMN IF NOT EXISTS t10_close_pct DOUBLE;
ALTER TABLE strategy_pick_outcomes ADD COLUMN IF NOT EXISTS t20_max_pct DOUBLE;
ALTER TABLE strategy_pick_outcomes ADD COLUMN IF NOT EXISTS t20_close_pct DOUBLE;
ALTER TABLE strategy_pick_outcomes ADD COLUMN IF NOT EXISTS max_dd_20d_pct DOUBLE;
ALTER TABLE strategy_pick_outcomes ADD COLUMN IF NOT EXISTS split_trail_ret_pct DOUBLE;
ALTER TABLE strategy_pick_outcomes ADD COLUMN IF NOT EXISTS exit_reason VARCHAR(32) DEFAULT '';
```

**2) 7 张新增 OLAP 分析宽表（全部由 `quant-worker` 单写并原子发布）：**

```sql
-- 4. 全市场日度前复权因子表（MeoZ adj_factor，250 交易日滚动）
CREATE TABLE IF NOT EXISTS stock_adj_factors (
    trade_date DATE NOT NULL,
    symbol VARCHAR(16) NOT NULL,
    adj_factor DOUBLE NOT NULL DEFAULT 1.0,
    PRIMARY KEY (trade_date, symbol)
);
CREATE INDEX IF NOT EXISTS ix_stock_adj_factors_sym ON stock_adj_factors (symbol, trade_date);

-- 5. 宽基基准指数日线表（上证/创业板/科创50/沪深300/中证500/中证1000，支撑宽基体制与RS计算）
CREATE TABLE IF NOT EXISTS index_benchmark_daily (
    trade_date DATE NOT NULL,
    symbol VARCHAR(16) NOT NULL,
    name VARCHAR(32) DEFAULT '',
    close DOUBLE DEFAULT 0.0,
    pct_chg DOUBLE DEFAULT 0.0,
    amount_yi DOUBLE DEFAULT 0.0,
    ma10 DOUBLE DEFAULT 0.0,
    ma20 DOUBLE DEFAULT 0.0,
    ma60 DOUBLE DEFAULT 0.0,
    PRIMARY KEY (trade_date, symbol)
);

-- 6. 行业/主题 ETF 日线与份额申赎资金流表（MeoZ etf_basic + etf_daily + etf_share_size）
CREATE TABLE IF NOT EXISTS etf_daily_flow (
    trade_date DATE NOT NULL,
    etf_symbol VARCHAR(16) NOT NULL,
    etf_name VARCHAR(64) DEFAULT '',
    super_sector_id VARCHAR(32) DEFAULT '',
    sub_sector_name VARCHAR(64) DEFAULT '',
    close DOUBLE DEFAULT 0.0,
    pct_chg DOUBLE DEFAULT 0.0,
    amount_yi DOUBLE DEFAULT 0.0,
    share_wan DOUBLE DEFAULT 0.0,
    share_chg_wan DOUBLE DEFAULT 0.0,
    est_net_inflow_yi DOUBLE DEFAULT 0.0,
    PRIMARY KEY (trade_date, etf_symbol)
);
CREATE INDEX IF NOT EXISTS ix_etf_daily_flow_sector ON etf_daily_flow (super_sector_id, trade_date);

-- 7. 个股主力/北向/融资资金流日表（MeoZ level2_money_flow_history / fundflow_kp + northbound + margin，遇 403 自动降级）
CREATE TABLE IF NOT EXISTS stock_capital_flow_daily (
    trade_date DATE NOT NULL,
    symbol VARCHAR(16) NOT NULL,
    main_net_yi DOUBLE DEFAULT 0.0,
    super_large_net_yi DOUBLE DEFAULT 0.0,
    large_net_yi DOUBLE DEFAULT 0.0,
    main_net_pct DOUBLE DEFAULT 0.0,
    northbound_hold_yi DOUBLE DEFAULT 0.0,
    northbound_net_yi DOUBLE DEFAULT 0.0,
    margin_balance_yi DOUBLE DEFAULT 0.0,
    margin_net_buy_yi DOUBLE DEFAULT 0.0,
    source_flags VARCHAR(64) DEFAULT '',
    PRIMARY KEY (trade_date, symbol)
);
CREATE INDEX IF NOT EXISTS ix_stock_capflow_sym ON stock_capital_flow_daily (symbol, trade_date);

-- 8. 个股轻量景气与排雷快照表（MeoZ finance_indicator/forecast/express/disclosure_date/holder_number + st/suspend + CNINFO 公告）
CREATE TABLE IF NOT EXISTS stock_fundamental_risk (
    as_of_date DATE NOT NULL,
    symbol VARCHAR(16) NOT NULL,
    report_period VARCHAR(16) DEFAULT '',
    roe_pct DOUBLE,
    rev_yoy_pct DOUBLE,
    net_profit_yoy_pct DOUBLE,
    forecast_type VARCHAR(32) DEFAULT '',
    forecast_profit_min_pct DOUBLE,
    forecast_profit_max_pct DOUBLE,
    next_disclosure_date DATE,
    holder_num INTEGER,
    holder_num_chg_pct DOUBLE,
    is_st_official BOOLEAN DEFAULT FALSE,
    is_suspended BOOLEAN DEFAULT FALSE,
    major_risk_flag BOOLEAN DEFAULT FALSE,
    risk_tags_json VARCHAR DEFAULT '[]',
    PRIMARY KEY (as_of_date, symbol)
);
CREATE INDEX IF NOT EXISTS ix_stock_fund_risk_sym ON stock_fundamental_risk (symbol, as_of_date);

-- 9. 统一三级板块成员映射快照表（SUPER / INDUSTRY / CONCEPT，消除 KPL 与 JX 命名空间错位与成分漂移）
CREATE TABLE IF NOT EXISTS sector_member_map (
    trade_date DATE NOT NULL,
    level VARCHAR(16) NOT NULL,
    sector_code VARCHAR(64) NOT NULL,
    sector_name VARCHAR(128) DEFAULT '',
    parent_sector_id VARCHAR(32) DEFAULT '',
    symbol VARCHAR(16) NOT NULL,
    source VARCHAR(24) DEFAULT '',
    PRIMARY KEY (trade_date, level, sector_code, symbol)
);
CREATE INDEX IF NOT EXISTS ix_sector_member_sym ON sector_member_map (trade_date, symbol, level);

-- 10. 统一三级板块四维共振日度宽表（趋势轮动与超级主线发现唯一事实源）
CREATE TABLE IF NOT EXISTS sector_universe_daily (
    trade_date DATE NOT NULL,
    level VARCHAR(16) NOT NULL,
    sector_code VARCHAR(64) NOT NULL,
    sector_name VARCHAR(128) DEFAULT '',
    parent_sector_id VARCHAR(32) DEFAULT '',
    member_count INTEGER DEFAULT 0,
    adv_count INTEGER DEFAULT 0,
    red_ratio_pct DOUBLE DEFAULT 0.0,
    avg_pct DOUBLE DEFAULT 0.0,
    median_pct DOUBLE DEFAULT 0.0,
    rs_1d_pct DOUBLE DEFAULT 0.0,
    rs_5d_pct DOUBLE DEFAULT 0.0,
    rs_20d_pct DOUBLE DEFAULT 0.0,
    amount_yi DOUBLE DEFAULT 0.0,
    vol_ratio_5d DOUBLE DEFAULT 1.0,
    mkt_amt_share_pct DOUBLE DEFAULT 0.0,
    mf_net_yi DOUBLE DEFAULT 0.0,
    mf_net_5d_yi DOUBLE DEFAULT 0.0,
    etf_net_5d_yi DOUBLE DEFAULT 0.0,
    zt_cnt INTEGER DEFAULT 0,
    zt_sub_industries INTEGER DEFAULT 0,
    catalyst_cnt_72h INTEGER DEFAULT 0,
    close_idx DOUBLE DEFAULT 1000.0,
    above_ma10 BOOLEAN DEFAULT FALSE,
    above_ma20 BOOLEAN DEFAULT FALSE,
    rank_today INTEGER DEFAULT 999,
    rank_delta_3d INTEGER DEFAULT 0,
    resonance_score DOUBLE DEFAULT 0.0,
    lifecycle_stage VARCHAR(24) DEFAULT 'NEUTRAL',
    PRIMARY KEY (trade_date, level, sector_code)
);
CREATE INDEX IF NOT EXISTS ix_sector_universe_rank ON sector_universe_daily (trade_date, level, resonance_score);
```

#### B. PostgreSQL OLTP 变更（Alembic `0011_dual_engine_track.py`）

- `revision = "0011_dual_engine_track"`（22 字符，安全满足 `alembic_version.version_num VARCHAR(32)` 约束）
- `down_revision = "0010_research_pool_lifecycle"`
- 仅增量加列（无新增 OLTP 表，`OLTP_TABLES` 集合无需变更，本地 DuckDB 镜像同步更新 `sql/schema.sql` 与 `duckdb_client.py`）：

```sql
ALTER TABLE strategy_versions
    ADD COLUMN IF NOT EXISTS strategy_track VARCHAR(16) NOT NULL DEFAULT 'SHORT_TERM';

ALTER TABLE strategy_evolution_proposals
    ADD COLUMN IF NOT EXISTS strategy_track VARCHAR(16) NOT NULL DEFAULT 'SHORT_TERM';

ALTER TABLE strategy_evolution_proposals
    ADD COLUMN IF NOT EXISTS eval_horizon VARCHAR(16) NOT NULL DEFAULT 'T1_T3';
```

*(注：`agent_daily_briefs` 已有 `structured_json` 列，直接复用承载双引擎主线结构化摘要，无需 DDL 变更。)*

---

## 5. 决策四 · 双轨策略矩阵、差异化风控、波段进化与 AI 协同

### 5.1 趋势轮动轨新增 4 套战法（`strategy_track = 'TREND_ROTATION'`）

所有趋势战法在 `/screener` 中与现有 11 套短线战法（`SHORT_TERM`）分轨分组展示，并支持从任意「潜伏起势 / 主线发酵」板块传入 `sector_code` 一键下钻过滤：

1. **`sector_resonance_trend`（板块共振·趋势启动）**：隶属当日 `EMERGING`/`FERMENTING` 板块 + QFQ 收盘站稳 MA20/MA60 + 20/60 日相对沪深300 RS 走强 + 温和放量（1.3~2.8x）且自由换手率健康（`<= 18%`）+ 近 3~5 日主力或行业 ETF 净流入。
2. **`inst_vcp_breakout`（机构吸筹·缩量突破 VCP）**：近 15~30 日振幅逐级收敛贴近 60 日箱体上沿 + 连续主力/北向/融资净流入或股东户数环比下降 + 放量阳线突破（收盘位 `(C-L)/(H-L) >= 0.65` 过滤长上影诱多）。
3. **`trend_core_dip_v2`（趋势中军·均线低吸 2.0）**：流通市值 `>= 80 亿` 或板块成交额前 20% 趋势中军 + QFQ 多头排列（`MA10 >= MA20 >= MA60`）+ 缩量回踩 MA10/MA20 支撑带 + 所属板块非退潮 + 机构/主力承接无雷。
4. **`consumer_dividend_rotation`（消费/红利·景气防御轮动）**：隶属大消费/红利/公用/医药等防御或内需主线 + 低估值分位或高股息率（`dv_ratio >= 2.5%`）或业绩预增/ROE 稳健 + 弱市/分歧日相对全市场正超额（RS）+ 温和放量或 ETF 份额净申购。

### 5.2 双轨差异化风控与机构/北向加权（`UnifiedSelectionEngine` 升级）

- **Layer 1 差异化闸门**：
  - `SHORT_TERM`（短线轨）：维持现行 `ebb / ice` 短线退潮铁闸、监管异动红线与拉萨/套壳席位否决；业绩预亏/减持等挂黄色警示徽标不阻断游资博弈。
  - `TREND_ROTATION`（趋势轨）：**豁免纯短线连板退潮（`ebb`）一刀切**，改以**宽基体制（沪深300/中证500 均线）+ 所属超级主线逆势 RS** 控仓（高位科技退潮但大消费/红利逆势放量走强时照常放行；仅在沪深300 与中证500 双破 MA20 且板块同步走弱时降仓熔断）；同时对 **官方 ST / 停牌、业绩预告首亏或大幅预减（`<= -50%`）、重大减持/立案公告** 执行 **Layer 1 硬拦截**。
- **Layer 2 客观加权升级**：
  - `unified_selection/scorer.py` 龙虎榜除 `HOT_MONEY` 外，新增 **`INSTITUTION`（机构净买）** 与 **`NORTHBOUND`（北向/陆股通净买）** 正向加分；
  - 叠加连续 3~5 日个股主力净流入、行业 ETF 申赎流向与 `sector_universe_daily` 四维共振加权；
  - 全量接通 `strategy_arena` 走 `UnifiedSelectionEngine` 裁决，消除各引擎评级冲突。

### 5.3 波段评估进化与 AI 协同

- `exit_simulator.py` 新增 `TREND_ROTATION_PROFILE`（`trail_ma="ma20"`, `tp1_pct=0.12`, `hard_stop_pct=0.08`, `max_hold=25`）；
- `backtest.py` 扩展 `T+10 / T+20` 收益与 20 日最大回撤核销；
- `evolution.py` 按 `strategy_track` 分流优化目标：短线轨维持 `T+1/T+3` 样本内外双正与大面率约束；趋势轨以 `T+10/T+20` 分批移动止盈收益、夏普比与最大回撤驱动参数寻优，杜绝次日溢价指标误杀波段好策略；
- `/agent` 作战室参谋工具箱与盘前/盘后简报、主工作台 AI 副驾驶同步注入双引擎板块状态与趋势轨评级。

---

## 6. 决策五 · 三阶段交付路线与「大消费」无未来函数回放验收标准

| 阶段 | 交付边界 | 硬验收标准 |
| :--- | :--- | :--- |
| **Phase 1 · 数据底座与 4 大暗坑清扫** | 审批后落地 DuckDB 7 新表 + 3 表加列 & Alembic `0011`；修复 `live_intraday_service` 宽表丢失、KPL↔JX 错位与真 `above_ma10`；实现 `quant-worker` 250 日 QFQ、完整估值、宽基基准、ETF 流、主力/北向融资流（403 降级）与轻量景气排雷同步及 `backfill_250d` 命令 | 4 大暗坑各自配可复现回归单测；`ruff` + `pytest` 全绿；本地库完成 250 日 QFQ 与估值/基准/映射补齐无报错 |
| **Phase 2 · 双引擎板块发现与前端透出** | 落地 12 超级主线与三级映射、四维共振引擎与生命周期分层、清消费黑名单、补消费/顺周期图谱与政策词库；上线首页左栏「主线」Tab、右栏真实板块异动、`/theme` 双引擎视角、`/echelon` 强度切换与 `/atlas` 新图谱 | **无未来函数历史回放基准（2026-11-12 ~ 12-04 大消费：好当家/西安饮食/杭州解百/中央商场/国芳集团/供销大集/家家悦/黑芝麻/珠免集团）**：① `11-23` 或 `11-25`（涨停高潮 `11-27` 前 2~4 天）「大消费」进入 Top 5 并标为 `EMERGING`/`FERMENTING`；② `12-02`（跨 7 子行业各 1 涨停轮动日）仍稳居活跃主线；③ `11-30`/`12-01` 高标分歧触发过热警示；④ 前端 `typecheck`/`lint`/`test`/`build` 全绿且纯股民中文无研发词汇 |
| **Phase 3 · 4 套趋势策略、差异化风控、波段进化与 AI 联动** | 上线 4 套 `TREND_ROTATION` 策略与板块一键下钻；`UnifiedSelectionEngine` 双轨差异化风控 + 机构/北向加权 + 趋势轨雷区硬拦截；扩展 `T+10/T+20` 核销与进化分流；打通 `/agent` 早晚报与 AI 副驾驶 | ① `2026-11-25`（全市场大跌退潮风控日）趋势轨不误杀大消费逆势核心标；② 业绩预亏/ST 样本在趋势轨 100% 拦截；③ AI 改动提交 >= 5 组正/反例 Before/After 留痕；④ 全栈门禁与本地 Docker 冒烟全绿 |
