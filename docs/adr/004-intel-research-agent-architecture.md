# ADR-004 · PGC-AI 信息收集、选股研判 Agent 与全站联动目标架构决策

- **状态**：已批准并与 ADR-005 融合落地（2026-12-03）
- **融合说明**：本 ADR 与 [ADR-005 · 专业交易 Agent、全时段数据联动与回补自进化](005-trading-agent-architecture.md) 合并实施为统一交易与情报 Agent 平台：
  - 统一数据库迁移：`0004_unified_trading_intel_agent.py`（共享 `agent_runs`、`agent_daily_briefs`、`agent_decision_ledger`、`agent_episodic_memories`、`user_trading_profiles` 及情报表 `intel_raw_items`、`intel_agent_catalysts`、`intel_agent_picks`、`user_agent_sync_log`）；
  - 统一定时调度：`services/quant-worker/worker/agent_scheduler.py` 串联 `08:45 盘前情报定调 → 09:26 竞价核验 → 盘中门控增量巡检与硬事件哨兵 → 15:25 零大模型账本结算 → 17:15 龙虎榜终版剧本、S/A/B 精选、S 级自动静默同步与错题记忆提炼`；
  - 统一前端入口：顶栏仅新增一个一级路由 **「情报作战室」（`/agent`，兼容 `/intel` 重定向）**，顶部常驻「今日天时风控闸门条」，内置 **「情报选股」** 与 **「交易参谋」** 双模式并打通全站五大模块联动；
  - 分级写回融合：定时盘后 **S 级标的** 按每日限额与防覆盖护栏全自动静默同步至「AI精选」自选/研究池待审区/复盘待审区；精细建仓计划、盯盘规则、仓位槽位与策略进化走 **Human-in-the-Loop 行动提案审批（`agent_proposals`）**。
- **前置依赖**：
  - [ADR-001 · 商业化多用户目标架构](001-commercial-architecture.md)（PostgreSQL OLTP + Redis + DuckDB OLAP + 独立 `quant-worker`）
  - [ADR-003 · 用户运营管理后台、审计日志与会员权益体系](003-user-admin-membership-architecture.md)（`platform_settings`、`EntitlementService`、`ai_usage_events`、`audit_logs`、`/admin/ops`）
- **协同演进**：[ADR-002 · 多市场演进与美股期权工作台](002-us-market-options-architecture.md)（统一 `market` 字段抽象，一期聚焦 A 股并支持海外/美股硬科技催化向 A 股映射，底层预留美股标的研判扩展）
- **适用范围**：`apps/web`、`services/quant-api`、`services/quant-worker`、`packages/api-contract`、`sql/schema.sql`

---

## 1. 背景与建设目标

PGC-AI 现有情报与 AI 能力存在四项结构性断层：

1. **信息来源偏窄且割裂**：目前站内情报（`app/domains/intel`）主要依赖 MeoZ 结构化接口（人气榜/龙虎榜/涨停原因/异动红线）及人工粘贴的论坛剪报（`intel_clips`），缺少对**盘前隔夜海外硬科技/宏观催化、交易所正式公告、实时公开财经电报**的自动化聚合，也缺少面向开放题材的按需联网深度检索能力；
2. **AI 副驾驶停留在单轮问答**：`agent_service.py` 内的诊股、哨兵与复盘脚本属于单次 Prompt 响应，不具备「多源采集 → 去重聚类 → 产业链/标的映射 → 站内量化硬核筛查 → 多空证伪研判 → 定级输出」的完整 Agent 流水线；
3. **情报与交易工作流缺乏自动闭环**：新催化与高确定性标的未能自动回流至用户的「AI精选」自选分组、研究池待审区、实盘 K 线叠加层、副驾驶上下文、题材异动/产业全景高亮及盘后明日复盘计划；
4. **成本、配额与防噪音治理待统一**：若盘中高频直调大模型或无节制写入用户自选/研究池，会导致 Token 成本激增、用户自选污染及触发研究池月度配额阻断。

本决策确立 **「三层信息源采集 + 规则门控混合漏斗研判 + 定时共享巡检与按需定向深挖双模式 + 全站五大模块深度联动 + 每日限额滚动防噪音治理」** 的完整目标架构，并在前端以全新一级工作台 **「情报研判」（`/intel`）** 及全站轻联动入口呈现（100% 交易者自然中文，零研发/供应商词汇）。

---

## 2. 十项核心架构与产品决策

### 决策 1：市场范围与多市场抽象边界
- **一期聚焦 A 股选股与研判**：覆盖全市场 5,000+ A 股标的；海外/美股科技与宏观资讯（如英伟达、特斯拉、算力供应链、美联储宏观、地缘事件）作为**上游催化源**，经产业链映射引擎落位到对应 A 股核心标的与「产业全景」节点。
- **多市场扩展预留**：所有新增情报、研判任务、候选标的与用户联动表均携带 `market VARCHAR(8) NOT NULL DEFAULT 'CN_A'` 与 `symbol VARCHAR(32)`，与 ADR-002 保持一致，二期可无缝挂载美股核心池与期权研判。

---

### 决策 2：三层信息数据源与严格合规采集边界
采集层封装在 `services/quant-api/app/connectors/research_sources/`，所有外部源均采用独立超时（`<= 6s`）、指数退避熔断（连续失败冷却 `180s`）、严格公开只读（**严禁绕过登录墙、付费墙或验证码**），任一源失败均不影响主流程：

| 数据源层级 | 覆盖渠道 | 角色与降级策略 |
| :--- | :--- | :--- |
| **L1 · 站内结构化底库** | MeoZ 快讯/涨停原因/全网人气榜/龙虎榜席位/异动红线 + 站内 7 大量化策略快照 + 用户个人剪报（仅本人任务可见，严禁跨用户泄露） | 零额外成本高可靠基座；离线/无外网环境下可独立支撑研判 |
| **L2 · 免费公开财经与海外源** | 财联社/东财公开快讯流、巨潮/交易所公开公告摘要（中标/业绩预告/回购/重大合同/减持排雷）、海外硬科技与宏观公开 RSS（如半导体/AI/新能源/地缘资讯） | 零配置开箱即用；内容经标准化哈希去重（`content_hash`）与时效窗口过滤后入库，并同步桥接写入 `intel_catalyst_news` 供既有看板复用 |
| **L3 · 可选联网搜索双适配器** | **博查（Bocha）**（中文财经/政策/产业链检索优选）+ **Tavily**（海外英文科技/宏观/财报催化优选） | 可插拔适配器；密钥仅存于 `.env` 或 `platform_settings`（管理员在 `/admin/ops` 维护，严禁明文回显/入前端包/入日志）；未配置密钥时自动无感降级为 L1 + L2 |

---

### 决策 3：双模式运行架构、三段式定时节奏与成本门控
严禁在可水平扩展的 API 副本中新增常驻写库线程；定时调度统一归口 `services/quant-worker`（本地单机开发可通过既有 `ENABLE_EMBEDDED_SCHEDULERS` 开关兼容）：

1. **模式 A · 平台级定时共享巡检（`quant-worker` 三段式调度，全站共享底座，单次算力服务全量用户）**：
   - **08:30 盘前早报（`premarket`）**：汇总隔夜海外科技/宏观催化 + 昨夜今晨重要公告 → 产业链与「产业全景」映射 → 输出盘前主线催化简报与竞价重点锚定标的；
   - **盘中增量巡检（`intraday`，交易时段每 20 分钟）**：拉取最新电报/公告并去重 → **确定性规则门控（Materiality Gate）**（仅当新催化命中高权重关键词、多源交叉印证、重大合同/业绩超预期或叠加盘中放量异动时才触发大模型研判；普通噪音电报仅做结构化入库，**零 LLM 消耗**）；
   - **17:00 盘后完整选股与联动（`postmarket`，在收盘行情与龙虎榜归档完成后触发）**：综合全天催化情报 + 收盘量价 + 情绪周期 + 龙虎榜席位 + 人气拥挤度 + 异动红线，跑完整混合漏斗，产出当日 `S / A / B / 回避` 终版榜单，并执行 **S 级标的自动静默同步**。
2. **模式 B · 用户按需定向深挖任务（`/api/v1/intel-agent/missions` + SSE 流式进度）**：
   - 用户在「情报研判」工作台输入主题、个股、自然语言指令或粘贴线索（如“调研液冷最新海外订单催化并筛出缩量低吸前排”），选择交易风格后实时触发 Agent 任务流；
   - 前端通过 SSE 实时展示阶段步骤（`采集多源情报 → 提炼催化与产业链映射 → 站内量价与龙虎榜核验 → 多空证伪与定级`）；
   - 按用户粒度计入现有 `EntitlementService` AI 额度（`ai_usage_events.agent_role = 'intel_mission'`），任务结果归属发起用户私有，**不污染平台共享底库**。
3. **可选双模型路由降本**：
   - 扩展 `platform_settings.llm_config` 增加可选字段 `fast_model`（情报清洗/实体抽取/催化初筛）与 `reasoning_model`（多空证伪/最终 S-A-B 定级）；
   - 两者均默认回落至现有单一平台模型（`model`），实现零配置平滑兼容；无有效 `LLM_API_KEY` 时整条漏斗自动切换为**内置量化与词典规则引擎**，保证 100% 可用与零空态。

---

### 决策 4：四阶段混合漏斗引擎与三套可切换交易风格
Agent 严禁仅凭大模型记忆“空口荐股”或编造价格/涨跌幅，必须严格执行 **四阶段混合漏斗**：

```mermaid
flowchart LR
    S1["1. 多源采集与去重<br/>L1站内 / L2公开源 / L3可选搜索"] --> S2["2. 催化提炼与双向映射<br/>股票词典 + 题材库 + 产业全景20赛道"]
    S2 --> S3["3. 站内量化硬核核验<br/>量价/情绪/龙虎榜/拥挤度/玄学/异动红线"]
    S3 --> S4["4. 证据链多空证伪与定级<br/>S重点 / A关注 / B观察 / 回避 + 参考位"]
```

1. **阶段 1（采集与去重）**：按时间窗拉取 L1/L2/L3 原始情报，依据 URL/标题规范化指纹去重，记录 `source_tier`、`source_name`、`published_at` 与原文链接作为可溯源证据。
2. **阶段 2（催化提炼与实体/产业链映射）**：
   - 提取核心事件类型（政策突破 / 订单业绩 / 海外映射 / 涨价周期 / 技术迭代 / 风险利空）、催化等级（`HIGH`/`MEDIUM`/`LOW`）与方向；
   - 双向映射候选股池：**文本显式提及**（本地 5,600+ A 股词典精确匹配）+ **产业链图谱映射**（直接匹配 `ANATOMY_TRACK_SPECS` 20 条赛道 `match_keywords` 与 `parts.core_stocks` 以及站内题材成分股），同时打上对应的 `atlas_track_key` 与 `atlas_part_id`。
3. **阶段 3（站内量化硬核核验 · 防幻觉核心闸门）**：
   - 调用站内真实行情与引擎为每只候选股补齐结构化硬事实：最新收盘/现价、涨跌幅、成交额、量比、MA5/MA10/MA20/MA60、筹码密集峰、所属板块当日涨停活口数、情绪周期阶段、龙虎榜席位定性（拉萨散户/量化一日游/游资机构共振）、全网人气拥挤度、`10D/30D` 监管异动红线余量、以及玄学/题材退潮反例识别（严格遵守红线 #4：`688`/`300` 绝不误判为玄学）；
   - 所有参考低吸区（`strike_low ~ strike_high`）、纪律止损位（`stop_price`）与波段目标位（`target_price`）均由**确定性量化引擎计算并做除零防御**，大模型只做逻辑校准与文字阐释，杜绝幻觉点位。
4. **阶段 4（证据链多空证伪与定级）**：
   - 强制要求输出结构化 JSON：**核心催化总结**、**多头共振证据（绑定 `evidence_ids`）**、**反方证伪与排雷风险**（如拉萨接盘、高位一致、临近异动红线、减持/解禁公告、板块无梯队孤立）、**最终评级（`S`/`A`/`B`/`AVOID`）**与纯股民中文操盘建议。

#### 三套可切换交易风格口径（`style_mode`）

| 风格代码 | 前端中文名 | 核心量化权重与准入门槛 | 适用催化类型 |
| :--- | :--- | :--- | :--- |
| **`short_mainline`**（默认） | 短线主线与分歧低吸 | 强耦合站内情绪周期、早盘先手/首板缩量回踩、板块活口 `>=3`、龙虎榜游资/机构共振；对高位一致拥挤、午后弱跟风、拉萨接盘与异动红线高压直接降级或标 `AVOID` | 盘前/盘中突发主线题材、海外爆款映射、政策强催化 |
| **`trend_leader`** | 趋势中军波段 | 侧重日成交额容量（如 `>=8亿`）、MA20/MA60 多头排列、机构专用/北向净买入、回踩 10/20 日线承接；弱化连板高度依赖 | 行业景气度上行、大厂资本开支/产业链扩容、龙头业绩驱动 |
| **`event_lurk`** | 公告与事件潜伏 | 侧重正式交易所公告（重大中标/业绩预增/回购/重组进展）、低位放量温和启动（量比 `1.3~3.0`）、近 5 日涨幅未透支、筹码单峰密集 | 盘后/盘前公告掘金、事件催化低位潜伏 |

---

### 决策 5：全站四大模块联动方案与全自动静默写入治理
一期聚焦用户锁定的 4 条联动主线（盯盘预警自动挂载与事后战绩评分卡留作二期，表结构预留 `pick_id` 外键以便平滑扩展）：

#### 5.1 四大联动触点设计
1. **研究池与自选股联动（`research_pool` + `watchlist`）**：
   - **定时盘后 S 级全自动静默写入**：系统每日自动将 S 级精选写入已开启自动同步的用户个人资产：
     - **自选股**：写入专属分组 **`「AI精选」`**；**防覆盖铁律**：由于 `user_watchlists` 主键为 `(user_id, market, symbol)`，若该股已在用户手动分组（如「默认自选」「核心持仓」）中，**严禁覆盖用户原有分组名**，仅通过状态标签展示其命中今日「AI精选」；
     - **研究池**：写入 `user_research_pool`（`source_tag = 'AI精选自动'`），并在 `user_battle_plan_meta` 中置 `plan_status = 'AI_PENDING'`（前端在「选股入池」研究池侧边栏展示「AI待审」高亮区，用户可一键「确认入战 / 移出」）。
   - **手动一键操作**：A 级、B 级或用户按需定向任务产出的任意标的，均提供「一键入研究池」「加入AI精选自选」按钮。
2. **实盘看盘与右侧副驾驶联动（`/` + `ProKlineChart` + `RightCopilotPane` + `StockIntelTab`）**：
   - 点击「情报研判」内任意标的直达实盘看盘主图，并在 K 线图叠加层渲染最新 Agent 研判标注（催化事件日标记 + 低吸区/止损参考横线，支持一键显隐）；
   - 右侧「情报」Tab（`StockIntelTab`）新增「AI 最新研判与证据链」折叠卡（含评级、多空证据、来源原文链接与反方风险）；
   - 点击「继续追问」直接切至「AI 副驾驶」Tab，并将该条研判摘要与原文证据注入 `_build_stock_grounding_context`，支持围绕催化真伪与买点连续对话。
3. **盘后复盘与竞价推演联动（`/review` + `SOPWizard` + `AuctionJudgePanel`）**：
   - 每日 17:00 盘后 S 级精选与盘前 08:30 早报重点自动注入 `/review` 的「明日计划」与「竞价推演」模块；
   - **防覆盖铁律**：绝不覆盖用户在 `user_risk_book.slots` 中已锁定的仓位槽位；AI 精选以独立的「AI 明日备选（待审）」区块呈现，支持一键填入空闲槽位、修改价位或划掉移除。
4. **题材异动与产业全景联动（`/theme` + `/atlas`）**：
   - **题材异动**：新采集并核验通过的高权重催化自动写入/关联 `intel_catalyst_news` 及主题催化聚合视图，`ThemeConstituentsTable` 顶部催化条实时透出新来源（财联社/公告/海外映射）与催化强度标签；
   - **产业全景**：Agent 映射命中的 `atlas_track_key` 与 `atlas_part_id` 汇总为实时催化热力角标（`GET /api/v1/intel-agent/atlas-overlays`），在 `/atlas` 左侧赛道树与 2.5D/地图/传导图节点上高亮脉冲徽章，悬浮/点击即可查看最新催化原文及一键跳转对应研判详情；反之在「情报研判」卡片上点击产业链标签可直接深链 `/atlas?track=<track_key>&part=<part_id>`。

#### 5.2 全自动静默写入的防噪音与多租户治理铁律
为避免长时间运行导致自选膨胀、触发配额拦截或破坏多租户隔离，确立五条硬约束：
1. **每日硬上限**：每个交易日平台自动写入的 S 级标的严格限制在 **3 ~ 5 只**（默认 `max_daily_auto_picks = 5`，管理员可在 `/admin/ops` 微调），按综合证据分 + 量化评分择优截断；
2. **配额豁免**：自动静默写入的标的标记 `origin_type = 'AGENT_AUTO'`，**不计入** `EntitlementService` 的用户手动研究池月度配额与自选上限硬阻断；
3. **滚动淘汰与过期归档**：
   - **研究池**：次一交易日开盘前/新批次写入时，将超过 `1` 个交易日且仍处于 `AI_PENDING`（用户未手动确认转入 `READY`/`EXECUTED`）的旧自动项自动归档为 `AI_ARCHIVED`（不再占主列表，可在历史折叠中回看）；用户一旦确认或编辑过，则永久转为个人资产永不自动清理；
   - **「AI精选」自选分组**：仅清理 `origin_type = 'AGENT_AUTO'` 且归属 `group_name = 'AI精选'`、连续超过 `3` 个交易日未再命中且用户未移动分组的过期标的，保持 1~3 日活口鲜度；
4. **用户自主控制开关**：在「情报研判」顶栏与右上角「设置」弹窗提供开关 **「自动同步 S 级 AI 精选到自选/研究池/复盘」**（对已登录用户默认开启，随时可一键暂停或恢复）；
5. **多租户隔离与懒同步/活跃同步机制**：
   - **严禁写入共享演示账号或未登录匿名态**；
   - 采用 **「最近活跃用户后台轻同步 + 登录/打开终端时幂等补齐（Lazy Sync）」** 混合机制：17:00 批次先落库平台级 `intel_agent_picks`，对近 14 日活跃且开启开关的账号按幂等键 `(user_id, trade_date, symbol)` 批量同步，冷启动回归用户在访问 `/watchlist`、`/research-pool` 或 `/review` 时按需触发幂等补齐，既保证实时性又避免全表僵尸用户写放大。

---

### 决策 6：前端「情报研判」三栏锁屏工作台与零研发词规范
- **顶栏新增一级路由**：A 股顶栏导航扩展为 7 项（保持单行紧凑不折行）：`实盘看盘`、`情报研判`（`/intel`，快捷键 `2`，其余顺延）、`选股入池`、`题材异动`、`连板梯队`、`盘后复盘`、`产业全景`。
- **一屏锁定三栏工作台布局（`/intel`）**：
  - **左栏（约 26%，实时催化与早晚报流）**：顶部切换「全部催化 / 盘前早报 / 盘中异动 / 公告掘金 / 海外映射」，展示带时间、来源标签、催化强度与关联赛道胶囊的高密度情报卡片；点击任意催化过滤中栏标的或直达产业全景；
  - **中栏（约 46%，定向研判台与精选标的池）**：
    - 顶部精简「定向调研指令栏」：输入框 + 交易风格胶囊（短线主线 / 趋势中军 / 公告潜伏）+ 「发起研判」按钮；运行中原地展开 4 步实时进度条（SSE）；
    - 主区展示最新批次或当前任务产出的分级标的卡片（`S 重点盯 / A 重点关注 / B 观察 / 回避排雷`），金融等宽数字展示现价、涨跌幅、量比、低吸区、止损位、板块活口与龙虎榜标签，并带「自动同步已生效」状态标识与一键入池/跳转看盘按钮；
  - **右栏（约 28%，深度证据链与跨模块联动舱）**：选中任意标的或催化后展示「多头共振证据 + 反方证伪风险 + 原文来源列表 + 关联产业全景节点 + 快捷动作（跳实盘主图 / 带上下文问副驾驶 / 跳产业全景 / 跳题材异动）」；支持一键复制复盘要点。
- **术语合规红线**：前端 A 股主界面**严禁出现** `Agent`、`LLM`、`SSE`、`RSS`、`Tavily`、`Bocha`、`MeoZ`、`API`、`Pipeline`、`Prompt` 等技术/供应商词；统一使用「情报研判」「盘前早报」「实时催化」「联网检索」「深度核验」「证据链」「自动同步」等纯交易者中文；搜索 Key、模型路由与定时巡检运维入口统一收口至管理员后台 `/admin/ops`。

---

### 决策 7：数据模型演进（OLTP / OLAP 双层存储 + Alembic 0004）
严格延续 ADR-001/003 双层存储架构：全部新增与扩展表均同步维护 **Alembic 迁移 `0004_intel_research_agent.py`**、**`sql/schema.sql`（本地 DuckDB 与离线 pytest 零配置兼容）** 以及 **`app/infra/oltp_store.py` 的 `OLTP_TABLES` 与 `_OLTP_CONFLICT_KEYS`**。

> [!IMPORTANT]
> 以下 Schema 变更清单涉及数据库 DDL 与新迁移脚本（属于高危确认节点），将在你确认批准后再正式落库编码。

#### 7.1 新增表结构清单

| 表名 | 存储层 | 核心职责与关键字段/索引 |
| :--- | :---: | :--- |
| **`intel_raw_items`** | OLTP / 共享 | 多源原始情报归档与去重库：`item_id VARCHAR(64)` (PK)、`market VARCHAR(8) DEFAULT 'CN_A'`、`trade_date DATE`、`source_tier VARCHAR(16)` (`INTERNAL`/`PUBLIC_FEED`/`WEB_SEARCH`)、`source_name VARCHAR(32)`（如 `财联社`/`巨潮公告`/`海外科技RSS`/`博查搜索`）、`category VARCHAR(24)` (`FLASH`/`ANNOUNCEMENT`/`OVERSEAS`/`LHB`/`CLIP`)、`title VARCHAR(256)`、`summary VARCHAR(1500)`、`url VARCHAR(512)`、`content_hash VARCHAR(64)` (UNIQUE 局部/去重索引)、`published_at TIMESTAMP`、`symbols_json JSON`、`themes_json JSON`、`atlas_tracks_json JSON`、`importance_score INTEGER DEFAULT 0`、`materiality_passed BOOLEAN DEFAULT FALSE`、`created_at TIMESTAMP`；索引 `(market, trade_date, published_at DESC)`、`(content_hash)` |
| **`intel_agent_runs`** | OLTP | 定时巡检与用户定向调研任务主表：`run_id VARCHAR(36)` (PK)、`market VARCHAR(8) DEFAULT 'CN_A'`、`trade_date DATE`、`run_kind VARCHAR(24)` (`SCHEDULED_PREMARKET`/`SCHEDULED_INTRADAY`/`SCHEDULED_POSTMARKET`/`USER_MISSION`)、`owner_user_id VARCHAR(36)`（`NULL` 表示全站共享定时批次；非空表示用户私有定向任务）、`style_mode VARCHAR(24)` (`short_mainline`/`trend_leader`/`event_lurk`)、`query_text VARCHAR(500)`、`status VARCHAR(16)` (`RUNNING`/`COMPLETED`/`PARTIAL`/`FAILED`)、`engine_mode VARCHAR(32)`（如 `双模型研判`/`单模型研判`/`内置量化降级`）、`brief_title VARCHAR(160)`、`brief_summary VARCHAR(2000)`、`steps_json JSON`（四阶段耗时与计数）、`source_stats_json JSON`、`error_message VARCHAR(500)`、`started_at TIMESTAMP`、`finished_at TIMESTAMP`；索引 `(market, trade_date, run_kind)`、`(owner_user_id, started_at DESC)` |
| **`intel_agent_catalysts`** | OLTP | 单次任务提炼出的结构化主线催化：`catalyst_id VARCHAR(36)` (PK)、`run_id VARCHAR(36)`、`market VARCHAR(8) DEFAULT 'CN_A'`、`trade_date DATE`、`title VARCHAR(160)`、`event_type VARCHAR(24)`（政策/订单/海外映射/涨价/技术/利空）、`strength VARCHAR(16)` (`HIGH`/`MEDIUM`/`LOW`)、`direction VARCHAR(16)` (`BULL`/`BEAR`/`MIXED`)、`summary VARCHAR(1000)`、`themes_json JSON`、`atlas_track_key VARCHAR(48)`、`atlas_part_id VARCHAR(48)`、`evidence_item_ids_json JSON`、`created_at TIMESTAMP`；索引 `(run_id)`、`(market, trade_date, strength)`、`(atlas_track_key, trade_date)` |
| **`intel_agent_picks`** | OLTP | 经量化核验 + 证据链证伪后的最终选股与研判明细：`pick_id VARCHAR(36)` (PK)、`run_id VARCHAR(36)`、`catalyst_id VARCHAR(36)`、`market VARCHAR(8) DEFAULT 'CN_A'`、`trade_date DATE`、`symbol VARCHAR(32)`、`name VARCHAR(32)`、`industry VARCHAR(48)`、`style_mode VARCHAR(24)`、`grade VARCHAR(12)` (`S`/`A`/`B`/`AVOID`)、`composite_score DOUBLE`、`quant_score DOUBLE`、`catalyst_score DOUBLE`、`conviction_summary VARCHAR(600)`、`bull_points_json JSON`（含绑定 `evidence_item_ids`）、`risk_counterpoints_json JSON`（反方证伪与排雷点）、`quant_facts_json JSON`（现价/涨跌幅/量比/龙虎榜/拥挤度/异动红线/玄学占比快照）、`strike_low DOUBLE`、`strike_high DOUBLE`、`stop_price DOUBLE`、`target_price DOUBLE`、`rr_ratio DOUBLE`、`atlas_track_key VARCHAR(48)`、`atlas_part_id VARCHAR(48)`、`auto_sync_eligible BOOLEAN DEFAULT FALSE`、`created_at TIMESTAMP`；索引 `(run_id, grade, composite_score DESC)`、`(market, symbol, trade_date DESC)` |
| **`user_agent_sync_prefs`** | OLTP | 用户自动静默写入偏好与幂等同步水位线：`user_id VARCHAR(36)` (PK)、`auto_sync_enabled BOOLEAN DEFAULT TRUE`、`sync_watchlist BOOLEAN DEFAULT TRUE`、`sync_research_pool BOOLEAN DEFAULT TRUE`、`sync_review_plan BOOLEAN DEFAULT TRUE`、`preferred_style VARCHAR(24) DEFAULT 'short_mainline'`、`watchlist_retention_days INTEGER DEFAULT 3`、`last_synced_run_id VARCHAR(36)`、`last_synced_trade_date DATE`、`updated_at TIMESTAMP` |
| **`user_agent_sync_log`** | OLTP | 用户级幂等同步台账（防重复写入、支撑精准滚动淘汰与用户手动移除后不再重复塞回）：`sync_id VARCHAR(36)` (PK)、`user_id VARCHAR(36)`、`trade_date DATE`、`run_id VARCHAR(36)`、`pick_id VARCHAR(36)`、`symbol VARCHAR(32)`、`target_module VARCHAR(24)` (`WATCHLIST`/`RESEARCH_POOL`/`REVIEW_PLAN`)、`status VARCHAR(16)` (`ACTIVE`/`CONFIRMED`/`DISMISSED`/`ARCHIVED`)、`created_at TIMESTAMP`、`updated_at TIMESTAMP`；唯一索引 `(user_id, trade_date, symbol, target_module)` |

#### 7.2 既有表轻量扩展清单（向后兼容，均带默认值）

| 既有表 | 新增列 | 用途说明 |
| :--- | :--- | :--- |
| **`user_watchlists`** | `origin_type VARCHAR(16) NOT NULL DEFAULT 'MANUAL'`、`agent_pick_id VARCHAR(36)`、`added_trade_date DATE` | 精准识别系统自动写入「AI精选」的条目，滚动清理绝不误删用户手动自选 |
| **`user_battle_plan_meta`** | `origin_type VARCHAR(16) NOT NULL DEFAULT 'MANUAL'`、`agent_run_id VARCHAR(36)`、`agent_pick_id VARCHAR(36)` | 区分 `MANUAL` 与 `AGENT_AUTO`/`AGENT_MISSION`，用于免扣研究池月配额及支持 `AI_PENDING` / `AI_ARCHIVED` 状态流转 |

#### 7.3 `platform_settings` 新增配置键与 Redis 键规范
- **`platform_settings` 新增键**（全部通过管理员后台 `/admin/ops` 维护并走脱敏审计日志）：
  - `intel_search_config`：`{"bocha_api_key": "...", "tavily_api_key": "...", "preferred_cn": "bocha", "preferred_global": "tavily", "enabled": true}`（输出一律脱敏）；
  - `intel_agent_policy`：`{"max_daily_auto_picks": 5, "intraday_poll_minutes": 20, "enable_premarket": true, "enable_intraday": true, "enable_postmarket": true}`；
  - `llm_config`（原键扩展可选字段）：`fast_model`、`reasoning_model`（未设置自动回落主 `model`）。
- **Redis 键命名空间**（沿用 `RedisRuntime` 内存降级）：
  - `pgc:intel_agent:lock:{run_kind}:{trade_date}`：定时批次 Single-Flight 分布式锁，防止多 Worker 重复跑批；
  - `pgc:intel_agent:latest:{market}`：最新共享早晚报与 S/A 精选短缓存（TTL 120s，新批次落库即时失效）；
  - `pgc:intel_agent:atlas_overlays:{trade_date}`：产业全景 20 赛道催化热力角标缓存（TTL 180s）；
  - `pgc:intel_agent:source_cb:{source_name}`：外部采集源熔断冷却键（TTL 180s）。

---

### 决策 8：后端垂直分包、API 契约与权限治理
严格遵守单文件 `< 500` 行与路由层零裸 SQL 约束：

- **后端新增模块结构**：
  - `services/quant-api/app/connectors/research_sources/`：
    - `base.py`（标准化 `RawIntelRecord`、去重指纹与熔断基类）
    - `public_feeds.py`（公开财经电报、交易所公告摘要、海外科技 RSS 采集器）
    - `web_search.py`（博查 + Tavily 可插拔双搜索适配器与无 Key 优雅降级）
  - `services/quant-api/app/domains/intel_agent/`：
    - `schemas.py`（强 Pydantic 响应与 SSE 事件模型）
    - `collector_service.py`（L1/L2/L3 聚合、规则门控 Materiality Gate 与 `intel_catalyst_news` 桥接）
    - `mapper_service.py`（本地股票词典 + 题材库 + `ANATOMY_TRACK_SPECS` 产业链双向映射）
    - `funnel_engine.py`（量化硬核核验 + 三套风格打分 + LLM 证据链多空证伪 + 无 LLM 确定性降级）
    - `sync_service.py`（全自动静默写入引擎、懒同步补齐、滚动归档与防覆盖护栏）
    - `service.py`（定时批次入口、用户定向任务 SSE 编排、跨视图查询聚合）
  - `services/quant-api/app/routes/intel_agent.py`（路由前缀 `/api/v1/intel-agent`）
  - `services/quant-worker/worker/intel_agent_scheduler.py`（三段式定时调度器接入 `worker/main.py`）

- **核心 API 路由清单**（同步导出至 `packages/api-contract`）：
  - **情报流与共享简报**：
    - `GET /api/v1/intel-agent/feed`（按类别/来源/赛道/关键词分页查询多源催化流）
    - `GET /api/v1/intel-agent/briefings/latest`（获取最新盘前/盘中/盘后共享简报、主线催化与 S/A/B/回避精选）
    - `GET /api/v1/intel-agent/runs` & `GET /api/v1/intel-agent/runs/{run_id}`（查询历史共享批次与本人定向任务详情及完整证据链）
  - **用户按需定向调研（需登录 + AI 额度校验）**：
    - `POST /api/v1/intel-agent/missions/stream`（SSE 流式执行定向主题/个股调研任务，实时推送四阶段进度与终版结构化卡片）
  - **联动查询与写操作**：
    - `GET /api/v1/intel-agent/stock/{symbol}/verdict`（供实盘主图 K 线标注与右侧情报/副驾驶读取该股最新研判与证据链）
    - `GET /api/v1/intel-agent/atlas-overlays`（供 `/atlas` 渲染 20 赛道催化热力角标与节点摘要）
    - `GET /api/v1/intel-agent/review-picks`（供 `/review` 明日计划与竞价推演加载当日 AI 精选待审卡）
    - `POST /api/v1/intel-agent/picks/{pick_id}/action`（手动一键入池 / 加自选 / 确认待审项 / 忽略不再推回）
    - `GET /api/v1/intel-agent/sync-prefs` & `PUT /api/v1/intel-agent/sync-prefs`（读取/切换个人自动静默同步开关与偏好风格）
  - **管理员运维接口（强制 `require_admin` + 审计日志）**：
    - `GET /api/v1/admin/ops/intel-agent` & `PUT /api/v1/admin/ops/intel-agent`（搜索双适配器脱敏配置、快/强双模型路由、每日自动写入上限与定时策略）
    - `POST /api/v1/admin/ops/intel-agent/trigger`（管理员手动触发一次 `premarket` / `intraday` / `postmarket` 批次运行，便于联调与补跑）

---

### 决策 9：安全、隐私与真实性红线校验
1. **密钥零泄露**：博查/Tavily/LLM 密钥仅存环境变量或服务端 `platform_settings`，经 `audit/redaction.py` 掩码，严禁输出到前端接口、错误堆栈、审计详情或 Git；
2. **个人剪报隔离**：定时共享批次严禁读取任何用户的私有 `intel_clips`；仅用户本人发起的 `USER_MISSION` 可选引用其本人剪报；
3. **行情与点位真实性**：严禁大模型编造不存在的股票代码、价格、涨跌幅或龙虎榜席位；所有股票代码必须经 `stock_directory` 白名单校验，所有量价与买卖参考位必须来自站内真实快照计算且完成除零防御。

---

### 决策 10：AI 质量评估与回归门禁（遵循 `az-dev-workflow`）
除常规前后端单测与类型/构建检查外，本模块引入专项 **Agent 评测回归套件**（离线确定性运行，不依赖外网）：
- 构造 ≥ 6 组覆盖典型场景的 Golden 评测样本：
  1. 隔夜海外硬科技重磅催化 → 正确映射 A 股「产业全景」对应赛道与核心股；
  2. 交易所重大订单公告 + 低位温和放量 → `event_lurk` 正确判为 `S/A`；
  3. 热门题材高位一致 + 拉萨散户接盘 + 临近 10 日异动红线 → 证伪逻辑强制降级或标 `AVOID`（反例防误报）；
  4. `688`/`300` 正常硬科技龙头 → 不触发玄学误杀；
  5. 无 `LLM_API_KEY` + 无搜索 Key 全离线降级 → 完整产出纯中文结构化研判且零 `NaN`/`undefined`；
  6. 自动静默写入防覆盖回归 → 已有手动自选分组与已锁定复盘槽位绝不被篡改，次日过期未确认项正确归档。

---

## 3. 三阶段实施路线图

| 里程碑 | 核心交付范围 | 关键验收门禁 |
| :--- | :--- | :--- |
| **M1 · 数据底座、三层采集、混合漏斗与 Worker 调度** | Alembic `0004` 迁移 + `sql/schema.sql` + `OLTP_TABLES` 同步；L1/L2 公开采集器与 L3 博查/Tavily 双适配器（含熔断与离线降级）；催化提炼 + 产业链映射 + 量化硬核核验 + 三风格混合漏斗引擎；`quant-worker` 三段式定时调度与门控；全套 `/api/v1/intel-agent/*` 与管理员 `/admin/ops` 搜索/双模型配置接口；离线 Golden 评测样本与后端单测 | `alembic upgrade/downgrade` 幂等；离线降级与 6 组 Golden 样本全部通过；无密钥泄露；`uv run ruff check app/ tests/ && uv run pytest -q` 全绿 |
| **M2 · 前端一级工作台「情报研判」（`/intel`）与管理员运维配置** | 顶栏新增「情报研判」一级路由与快捷键；三栏锁屏工作台（左栏多源催化流与早晚报、中栏定向调研指令台 + SSE 实时步骤进度 + 分级标的卡、右栏证据链与多空证伪面板）；自动同步开关与偏好设置；`/admin/ops` 新增搜索密钥、快/强模型路由与手动触发巡检卡片；同步更新 `packages/api-contract` | 一屏锁定无纵向失控；A 股界面零研发/供应商词汇；SSE 断连/卸载清理完备；`pnpm typecheck && pnpm lint && pnpm test && pnpm build` 全绿 |
| **M3 · 全站四大模块深度联动与自动静默同步闭环** | 17:00 S 级自动静默写入引擎 + 活跃/懒同步 + 每日上限与 1~3 日滚动归档（严守防覆盖护栏）；联动「选股入池」（研究池 `AI待审` 分区与确认/忽略）与「自选」（`「AI精选」` 分组与手动分组共存徽标）；联动「实盘看盘」（K 线催化/关键位叠加层 + `StockIntelTab` 证据链 + 副驾驶带证据追问）；联动「题材异动」新催化源与「产业全景」20 赛道脉冲热力角标及双向深链；联动「盘后复盘」明日待审计划与竞价观察 | 全自动静默写入防覆盖/免配额/滚动淘汰回归测试通过；五大视图跨页跳转与上下文联动端到端验证通过；前后端全套自检与安全基线扫描全绿 |
