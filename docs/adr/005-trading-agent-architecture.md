# ADR-005 · PGC-AI 专业交易 Agent、全时段数据联动与回补自进化目标架构决策

- **状态**：已批准并与 ADR-004 融合落地（2026-12-03，统一迁移 `0004_unified_trading_intel_agent.py`、统一调度 `agent_scheduler.py`、统一工作台 `/agent`「情报作战室」双模式）
- **前置依赖**：
  - [ADR-001 · 商业化多用户目标架构](001-commercial-architecture.md)（PostgreSQL OLTP + Redis + DuckDB 只读 OLAP + 独立 `quant-worker`）
  - [ADR-003 · 用户运营管理后台、审计日志与会员权益体系](003-user-admin-membership-architecture.md)（`platform_settings`、`EntitlementService`、`ai_usage_events`、`audit_logs`、`/admin/ops`）
- **协同演进**：
  - [ADR-002 · 多市场演进与美股期权工作台](002-us-market-options-architecture.md)（统一 `(market, asset_class, symbol)` 运行时契约，一期打穿 A 股全闭环，二期即插即用挂入美股期权工具包与美东时段钩子）
  - [ADR-004 · 信息收集、选股研判 Agent 与全站联动](004-intel-research-agent-architecture.md)（共享 `platform_settings.llm_config` 的 `fast_model`/`reasoning_model` 双模型配置；本交易 Agent 下游消费 ADR-004 产出的多源催化与研判证据链，同时支持在无 ADR-004 外部源时完全基于 L1 站内底库独立运行）
- **核心研究输入**：`research/distill/`（12 组顶级短线选手公开语料蒸馏：`distilled_playbooks.yaml`、`copilot_personas.json` 5 大流派与 4 维仲裁树、`verification_report.json` 279 交易日零未来函数实证验真基线）
- **适用范围**：`apps/web`、`services/quant-api`、`services/quant-worker`、`packages/api-contract`、`sql/schema.sql`

---

## 1. 背景与升级动机

PGC-AI 当前已具备完整的传统量化看盘与复盘基础设施（5,600+ A 股快照与多周期 K 线、龙虎榜/人气/题材/异动红线情报、6 策略赛马与 `audit_user_battle_plan` 收益验真、美股核心池期权链与 GEX 引擎），但在 AI 交易决策维度仍停留在「传统挂件」阶段，存在四大核心断层：

1. **单轮无状态问答，缺乏自主查数与交易思维**：`agent_service.py` 仅将单只标的固定快照拼入 Prompt 做一次性补全，不能自主按需调工具核查板块梯队、龙虎榜真伪席位、用户自身持仓与明日计划，更无法按市场周期与资金体量做多流派冲突仲裁；
2. **缺乏交易日全时段主动联动**：`quant-worker` 虽然在定时同步行情、情报和策略验真，但数据落库后不会在盘前、竞价、盘中异动、盘后龙虎榜等关键决策节点主动唤醒交易 Agent 推演；
3. **没有「系统回补」行动闭环**：Agent 给出的低吸区间、止损位、观察前提和避坑提醒只停留在聊天气泡文本里，无法沉淀为结构化行动提案写回作战计划（`user_battle_plan_meta`）、盯盘预警规则（`monitor_rules`）或策略进化提案（`strategy_evolution_proposals`）；
4. **每日失忆，缺乏验真纠偏机制**：系统虽有 6 策略与作战计划的次日验真，但没有记录 Agent 自身每一条研判、竞价定性与风控否决的独立决策账本，无法通过次日真实行情（T+1/T+3 盈亏与避坑率）反哺经验记忆与策略进化。

本决策确立 **「主动型交易参谋（Human-in-the-Loop）+ 三层混合推理大脑 + 全天四节点与盘中事件驱动联动 + 正向分级回补与反向验真防漂移进化 + 公私分离多租户治理 + 独立一级路由 `/agent` 交易作战室」** 的完整目标架构。

---

## 2. 九项核心架构与产品决策

### 决策 1：Agent 定位与行动权限边界（Human-in-the-Loop）
- **定位**：**主动型专业交易参谋 + 提案审批回补系统**。
- **能力边界**：
  - Agent 具备只读自主查数（Tool-Calling）、按交易时点/盘中硬事件主动发起推演、并生成强结构化「可执行动作提案」的能力；
  - 涉及个人交易计划、盯盘规则、自选/模拟仓记录及平台策略参数变更的动作，**一律采用提案审批制**，经用户（或平台策略由管理员）一键确认或微调后原子落库；
  - **严禁接入实盘券商自动委托下单**，严守模拟/计划/风控账本边界与多用户合规红线。

---

### 决策 2：多市场统一运行时底座与分期节奏
- **底座抽象**：Agent 运行时、工具注册表（Tool Registry）、提案协议（Proposal Protocol）、决策账本（Decision Ledger）、情景记忆（Episodic Memory）与时段调度器全部按 **`(market, asset_class)`** 抽象解耦（与 ADR-002 一致，`market` 取 `CN_A` / `US`，`symbol VARCHAR(32)` 兼容 21~23 位美股 OCC 期权代码）。
- **一期聚焦 A 股彻底打穿**：优先把 A 股「5 大蒸馏流派仲裁 + 盘前/竞价/盘中/盘后四节点 + 正向回补 + 次日验真进化」全链路跑通；
- **二期即插即用接入美股期权**：零重构直接挂载美股期权工具包（标的快照、T 型链、GEX/Zero Gamma/Max Pain、IVR、异动流、策略腿草案生成 `OptionStrategyDraft`）与 `quant-worker-us` 美东盘段钩子。

---

### 决策 3：三层混合推理大脑（硬风控闸门 + 原生 Tool-Use + 条件多流派会诊）

为兼顾专业深度、实盘低延迟与零幻觉底线，拒绝「纯大模型盲猜」和「全时 5-Agent 烧钱辩论」，确立三层混合决策架构：

```mermaid
flowchart TD
    IN["用户提问 / 定时节点 / 盘中硬事件"] --> L1["Layer 1 · 确定性量化事实与风控闸门<br/>情绪周期 + 指数体制 + 异动红线 + 资金体量 + ARB_01~05 仓位上限/否决项"]
    L1 --> L2["Layer 2 · 主控交易参谋 (原生 ReAct Tool-Calling)<br/>按需查行情/板块/龙虎榜/剪报/个人持仓/历史教训记忆"]
    L2 --> GATE{"关键决策节点?<br/>建仓提案 / 盘后推演 / 流派冲突"}
    GATE -- 否（日常极速问答/盘中哨兵） --> OUT["结构化输出：结论 + 风控红线 + 行动提案卡"]
    GATE -- 是（深度推演/会诊） --> L3["Layer 3 · 条件多流派会诊与仲裁<br/>拉起 2~3 个相关流派正反交锋（情绪/龙头/低吸反核/容量趋势/催化风控）"]
    L3 --> OUT
    OUT --> FALLBACK["无 LLM / 超时自动降级 Engine B<br/>100% 确定性量化引擎 + 仲裁树输出"]
```

1. **Layer 1 · 确定性硬风控闸门（不可突破的物理约束）**：
   - 线上化 `research/distill/artifacts/copilot_personas.json` 的 4 维条件仲裁树（`ARB_01` 熊市/退潮空仓锁、`ARB_02` 高潮一致/10日涨幅 `>=75%` 异动只卖不买、`ARB_03` 冰点轻仓观察、`ARB_04` 主升中小资金进攻、`ARB_05` 主升大资金容量中军）及 `distilled_playbooks.yaml` 的 16 条实证风控否决项；
   - 在调用任何大模型前，先由后端确定性引擎算出当日情绪阶段、指数趋势体制、标的 10/30 日异动余量、筹码/均线、建议低吸带与止损位、以及硬仓位上限（`position_cap_pct`）和否决列表（`hard_vetoes`），作为刚性约束注入上下文；
   - **点位防幻觉铁律**：所有提案卡片中的股票代码必须经 `stock_directory` 白名单校验，价格、低吸带、止损位必须由量化事实锚定并经除零/边界校验，大模型不可凭空捏造点位，也不可突破 Layer 1 仓位上限与一票否决项（如退潮期否决水下反核、逼近异动停牌否决高位接力）。
2. **Layer 2 · 原生轻量 ReAct Tool-Calling 主控 Agent**：
   - 不引入 LangGraph / LangChain 等重型黑盒框架，直接基于既有 `httpx` + Pydantic v2 实现原生 OpenAI 兼容 Tool-Calling 循环（单次交互硬上限 `max_steps = 6`、总超时熔断、工具结果压缩摘要防上下文爆炸），并经 SSE 实时推送结构化事件（`gate` 风控闸门状态、`tool_call`/`tool_result` 取证步骤、`persona_view` 流派交锋、`delta` 正文流、`proposal` 行动提案卡、`done`）；
   - **快/深双档模型路由**（与 ADR-004 共享 `platform_settings.llm_config`）：
     - `fast_model`：盘前催化批量定级、盘中 3 秒哨兵预警、工具路由与情景记忆标签提取；
     - `reasoning_model`：17:30 盘后主线复盘剧本、条件多流派会诊、重大亏损归因与策略进化提案；
     - 未单独配置时自动平滑回落至现有全局单一 `model`；无 `LLM_API_KEY` 或上游超时时无缝降级至 **Engine B（内置量化与仲裁树引擎）**，保证盘中 100% 可用。
3. **Layer 3 · 条件化多流派会诊与分歧披露**：
   - 内置 5 大蒸馏流派卡片：`emotion_cycle`（情绪周期派）、`leader_relay`（龙头接力与复利派）、`dip_anti_nuke`（分歧低吸与反核派）、`capacity_trend`（容量中军趋势派）、`catalyst_logic`（题材催化与风控派）；
   - 仅在「生成建仓/加仓提案」「17:30 盘后推演」「用户主动点击深度会诊」或「标的触发流派强冲突（如产业逻辑优但情绪退潮或高拥挤）」时，按仲裁树拉起 2~3 个关键流派做正反交锋；
   - 深度研判严格遵循四段纯中文契约：**【天时定调】**（情绪阶段与仓位上限）、**【主派研判】**（主导结论与实证胜率背景）、**【流派分歧】**（显式暴露少数派冲突与适用边界）、**【风控红线】**（止损/次日不及预期处理、异动红线距离与分仓提醒）。

---

### 决策 4：每天全时段数据联动编排（四节点 + 盘中硬事件唤醒，零空转）

严禁在 API 副本内开常驻写库线程，全部定时与事件编排统一收敛至 `services/quant-worker/worker/trading_agent_scheduler.py`（通过 Redis Single-Flight 锁防多副本重复跑批，经 Redis Pub/Sub 扇出实时推送）：

```mermaid
flowchart LR
    T1["08:45 盘前定调<br/>隔夜催化定级 + 异动排雷<br/>(fast_model 共享1次)"] --> T2["09:26 竞价核验<br/>fengk_kp 强弱 + 昨日计划打分<br/>(共享定调 + 个人计划确认卡)"]
    T2 --> T3["09:30-15:00 盘中硬事件哨兵<br/>Worker 确定性监测阈值<br/>越线才唤醒 fast_model 3句定性"]
    T3 --> T4A["15:25 盘后第一波<br/>收盘落库 + T+1/T+3 账本/计划/策略验真<br/>+ 情绪周期初评"]
    T4A --> T4B["17:30 盘后第二波<br/>龙虎榜/席位/异动补齐<br/>reasoning_model 终版剧本 + 明日提案 + 策略归因"]
    T4B -. 次日开盘回环 .-> T1
```

| 时段节点 | 触发机制 | 消费数据输入 | 核心产出与联动 | 模型档位 |
| :--- | :--- | :--- | :--- | :---: |
| **08:45 盘前定调** | 交易日定时（`tradecal` 校验） | `news`、`theme_reason`、`anomaly_forecast`、ADR-004 盘前催化（如已启用） | 自动给隔夜催化定级（主线级/波段级/一日游）；输出全市场盘前早报；扫描已登录活跃用户昨日计划是否命中隔夜利空/异动停牌 | `fast_model` |
| **09:26 竞价核验** | 集合竞价结束即时触发（09:25:30~09:26:30） | `fengk_kp`（竞价封单与开盘幅）、`limit_pool_yes`、昨日作战计划 | 公共层：输出全市场竞价强弱定调（高潮一致陷阱 vs 温和修复 vs 核按钮潮）；个人层（按需/活跃用户）：逐只核验昨日作战计划是否满足「+1%~+4.5% 温和放量弱转强（R08/R03）」还是「>6% 过度一致陷阱 / 核按钮」，即时推送竞价确认/撤消指令卡 | `fast_model` |
| **09:30–15:00 盘中哨兵** | **纯硬事件唤醒（禁止定时盲刷 LLM）** | 盯盘规则触发、板块 5 分钟点火/抽血、高位连板批量炸板潮、个人持仓/计划跌破均价线或 5 日线 | `quant-worker` 每分钟纯代码跑确定性规则 + 冷却防抖（单标的 `15min` 防抖）；仅高严重度事件唤醒哨兵，生成 <= 3 句极速定性与应对动作卡，经 Redis `INTRADAY_EVENTS_CHANNEL` 推送前端 | `fast_model` |
| **15:25 盘后第一波** | 收盘数据同步完成后触发 | 当日全市场日线、`limit_pool`、近 45 日历史矩阵 | **零 LLM 消耗纯确定性结算**：自动结算昨日 `agent_decision_ledger`（T+1/T+3 胜率与避坑率）、`audit_user_battle_plan`、`strategy_pick_outcomes`；产出情绪周期与连板高度初评 | 确定性引擎 |
| **17:30 盘后第二波** | 龙虎榜与席位归档完成后触发 | 15:25 结算结果 + `intel_lhb_*` + `intel_hot_ranks` + `intel_anomaly_watch` + 本周情景记忆 | 调用三层混合脑生成最终版《游资盘后复盘剧本与明日博弈计划》；生成平台级候选标的与风控上限；联合量化归因输出 `strategy_evolution_proposals`；为活跃用户按需/异步生成个人化明日作战提案卡 | `reasoning_model` |

---

### 决策 5：正向「系统回补」机制（分级双轨写入）

Agent 的输出不再止步于对话文本，而是通过清晰的两条通道回补进现有业务系统：

1. **A 类 · 平台数据特征自动回补（零打扰落库，反哺全站看板）**：
   - **催化定级与伪题材剔除**：08:45 与 17:30 产出的主线催化级别（`MAINLINE`/`SWING`/`ONE_DAY_NOISE`）与核心逻辑自动写回 `agent_daily_briefs` 并关联标注 `intel_catalyst_news`，直接增强 `/theme` 题材雷达与 `/screener` 选股器排序权重；
   - **每日天时定调与仲裁快照**：当日情绪阶段、指数体制、允许的最大仓位上限与禁用战术清单直接落库，供 `/review` 复盘页、`RightCopilotPane` 与 `/agent` 作战室统一读取；
   - **盘后主线复盘剧本**：17:30 自动归档当日公版游资复盘剧本，用户打开 `/review` 与 `/agent` 秒开可读，不再等待 20 秒现算。
2. **B 类 · 交易行动提案一键审批回补（Human-in-the-Loop 状态机）**：
   - Agent 在对话或四节点推演中调用提案工具生成的结构化动作统一写入 **`agent_proposals`**（状态：`PENDING` → `ACCEPTED` / `MODIFIED_ACCEPTED` / `REJECTED` / `EXPIRED`）；
   - **支持的四类标准化行动提案与目标表映射**：

| 提案类型 (`proposal_type`) | 审批角色 | 一键采纳后原子写回目标 | 关键防越权与幂等约束 |
| :--- | :---: | :--- | :--- |
| **`BATTLE_PLAN_UPSERT`**（加入/更新明日作战计划） | 当前登录用户 | `user_battle_plan_meta` + `user_research_pool`（可选同步 `user_watchlists`） | 必填 `strike_low/high`、`stop_price`、`position_cap_pct`、`invalid_condition`；受 Layer 1 仓位上限校验；严禁覆盖用户手动自选分组名 |
| **`MONITOR_RULE_CREATE`**（自动配套盘中盯盘预警） | 当前登录用户 | `monitor_rules`（如回踩低吸提醒、跌破止损警报、竞价高开 >6% 过热警报） | 校验用户会员规则上限；同标的同条件幂等去重；标记 `source = 'AGENT_PROPOSAL'` |
| **`RISK_BOOK_PLAN`**（更新仓位账本/模拟计划槽位） | 当前登录用户 | `user_risk_book` | 严禁静默覆盖已锁定仓位槽位，仅写入指定空闲槽位或追加计划草稿 |
| **`STRATEGY_EVOLUTION`**（6 策略参数进化提案） | 平台管理员 (`require_admin`) | `strategy_evolution_proposals`（采纳后生成 `SHADOW` 影子策略版本跑盘） | 禁止直接覆盖 `ACTIVE` 线上版本；沿用既有影子验证与一键回滚机制 |

---

### 决策 6：反向「行情验真 + 防漂移记忆 + 策略归因」自进化闭环

解决交易 Agent「只顾当下吹票、次日忘记打脸、越学越漂移」的行业痛点，构建三层反向回补飞轮：

1. **第一层 · 独立决策账本自动结算（`agent_decision_ledger`）**：
   - 凡是 Agent 在公共推演或个人会诊中输出的**明确操作定性**（`BUY_PLAN` 建议低吸/接力、`AUCTION_CONFIRM` 竞价确认、`AUCTION_ABORT` 竞价放弃、`HARD_VETO` 风控否决、`HOLD_OR_TAKE_PROFIT` 持仓去弱留强），一律记录一条不可篡改的决策快照（标的、触发时价格/情绪阶段/指数体制/主导流派/仲裁规则 ID/置信度/关联 `proposal_id`）；
   - 每日 15:25 由 `quant-worker` 用当日真实行情自动回填 `t1_open_pct`、`t1_high_pct`、`t1_close_pct`、`t3_close_pct`、`was_broken_board`（是否炸板），并计算两项硬核 KPI：
     - **进攻胜率与盈亏比**：`BUY_PLAN` / `AUCTION_CONFIRM` 的次日冲高给溢价率与 T+1/T+3 期望收益；
     - **风控避坑率（Alpha of Saying No）**：被 `HARD_VETO` / `AUCTION_ABORT` 拦住的标的次日吃大面（跌幅 `<= -4.5%` 或炸板）的比例，让用户直观看到 Agent 帮自己省了多少回撤。
2. **第二层 · 结构化情景教训记忆（`agent_episodic_memories`，严格防漂移）**：
   - 每日 17:30（或周末周度汇总）针对显著吃面（如 T+1 收盘 `<= -5%`）或经典避坑/大肉案例，由 `reasoning_model` 结合真实结算数据提炼为结构化**「情景教训卡」**（含 `lesson_type`: `MISTAKE` / `VETO_WIN` / `PLAYBOOK_WIN`、结构化场景标签 `emotion_stage` / `index_regime` / `persona_id` / `pattern_tag`、简洁复盘教训 `<= 200` 字、置信衰减权重）；
   - 后续推演时，按 `(market, emotion_stage, index_regime, persona_id / symbol)` 确定性检索 Top-3 近期高权重教训卡，作为「历史前车之鉴」注入上下文；
   - **防漂移三大铁律**：
     1. 情景记忆**仅作为参考案例输入**，**严禁**任何自动化流程改写 `SYSTEM_PROMPT`、`ARB_01~05` 仲裁树、或 16 条硬风控否决阈值；
     2. 每条记忆带时间衰减与管理员/用户「标记失效/删除」按钮，防止单次极端行情污染长期判断；
     3. 平台公共记忆与用户个人错题记忆物理隔离，严禁跨租户泄露个人交易记录。
3. **第三层 · 策略赛马归因联动**：
   - 将每日 6 策略的 `strategy_pick_outcomes` 与 `agent_decision_ledger` 的归因统计联合输入 `strategy_evolution_proposals`，把当前纯启发式参数调整升级为「量化消融统计 + 大模型战法归因诊断」，仍强制经管理员审批进入 `SHADOW` 影子版本跑盘验真。

---

### 决策 7：多用户商业化公私两层分离与成本治理

严格衔接 ADR-001/003 的多用户与会员配额体系，避免 N 个在线用户触发 N 倍重复大模型推理：

| 层级 | 数据归属 (`owner_user_id`) | 执行方式与频次 | 计费与权限边界 |
| :--- | :---: | :--- | :--- |
| **公共市场脑** | `NULL`（全站共享） | `quant-worker` 定时全局只算 **1 次**（08:45 催化定级、09:26 全市场竞价定调、15:25 公共账本结算、17:30 公共盘后剧本与策略进化），结果写 DB + Redis 缓存 | 访客与免费用户可只读浏览公开简报与公共战绩（严禁写入）；单次算力摊薄至全平台用户 |
| **个人交易参谋** | 绑定登录 `user_id`（严格隔离） | 结合 `user_trading_profiles`（资金体量档位 `SMALL`/`MID`/`LARGE`、主攻流派、单票仓位红线）+ 个人 `user_risk_book` + `user_battle_plan_meta` + 个人 `intel_clips` + 个人错题记忆，按需对话或针对活跃用户触发个人计划核验/盘中持仓破位哨兵 | 必须已登录，全部计入 `EntitlementService` 会员 AI 配额并记入 `ai_usage_events` 与 `audit_logs`；严禁回落或写入共享演示账号 |

---

### 决策 8：工具注册表、数据模型 Schema（Alembic `0005`）与后端垂直分包

> [!IMPORTANT]
> 本节涉及 PostgreSQL / DuckDB 新增表结构（Alembic 迁移 `0005_trading_agent_loop.py`）与 `platform_settings` 扩展，属于高危变更节点；正式落库前须待你评审拍板本 ADR 后按分支执行。

#### 8.1 标准化 Tool Registry 清单（按 `(market, asset_class)` 注册，A 股一期）

| 工具名 | 类型 | 底层复用服务 | 权限与隔离 |
| :--- | :---: | :--- | :--- |
| `get_market_regime_and_gate` | 只读（Layer 1 必调） | `hotmoney_review_service` + 仲裁树引擎 | 共享公共数据 |
| `get_stock_full_dossier` | 只读 | `market_data_service` + `intel_service`（K线/均线/筹码/龙虎榜/人气拥挤度/异动红线/ADR-004 研判） | 共享公共数据 |
| `get_sector_echelon_and_anomalies` | 只读 | `theme_radar_service` + `echelon`（板块活口、涨停梯队、分钟资金） | 共享公共数据 |
| `get_auction_snapshot` | 只读 | `auction_service` + `fengk_kp` + `limit_pool_yes` | 共享公共数据 |
| `get_strategy_arena_signals` | 只读 | `domains/strategy`（6 策略当日精选与近 45 日胜率） | 共享公共数据 |
| `get_user_portfolio_and_plan` | 只读（个人态） | `user_risk_book` + `user_battle_plan_meta` + `user_watchlists` + `user_trading_profiles` | 严格限定当前 `user_id` |
| `search_user_clips_and_memories` | 只读（个人/公共记忆） | `intel_clips`（仅本人）+ `agent_episodic_memories`（公共 + 本人） | 严禁跨用户读取 |
| `propose_battle_plan_action` | **生成提案（不直写业务表）** | 写入 `agent_proposals`（经 Layer 1 仓位/红线硬校验） | 需登录用户一键确认 |
| `propose_monitor_rule_action` | **生成提案（不直写业务表）** | 写入 `agent_proposals`（校验规则参数合法性） | 需登录用户一键确认 |

#### 8.2 新增数据表清单（同步维护 Alembic `0005`、`sql/schema.sql`、`OLTP_TABLES`）

| 表名 | 核心职责与关键字段 / 索引 |
| :--- | :--- |
| **`user_trading_profiles`** | 交易员画像与风控偏好：`user_id VARCHAR(36)` (PK)、`capital_tier VARCHAR(16) DEFAULT 'MID'`（`SMALL`/`MID`/`LARGE`）、`primary_style VARCHAR(32) DEFAULT 'emotion_cycle'`、`max_single_pos_pct DOUBLE DEFAULT 25.0`、`max_drawdown_alert_pct DOUBLE DEFAULT 10.0`、`enable_intraday_sentinel BOOLEAN DEFAULT TRUE`、`enable_auction_check BOOLEAN DEFAULT TRUE`、`updated_at TIMESTAMP` |
| **`agent_daily_briefs`** | 每日四节点公共/个人简报归档：`brief_id VARCHAR(36)` (PK)、`market VARCHAR(8) DEFAULT 'CN_A'`、`trade_date DATE`、`slot_kind VARCHAR(24)`（`PREMARKET_0845`/`AUCTION_0926`/`INTRADAY_ALERT`/`POSTMARKET_1525`/`POSTMARKET_1730`）、`owner_user_id VARCHAR(36)`（`NULL` 为全站共享）、`emotion_stage VARCHAR(24)`、`index_regime VARCHAR(24)`、`arbitration_rule_id VARCHAR(48)`、`position_cap_pct INTEGER`、`engine_mode VARCHAR(32)`、`title VARCHAR(160)`、`summary_md TEXT`、`structured_json JSON`（含催化定级/流派分歧/核心锚定标的）、`created_at TIMESTAMP`；唯一/查询索引 `(market, trade_date, slot_kind, owner_user_id)` |
| **`agent_sessions`** | 作战室多轮对话会话：`session_id VARCHAR(36)` (PK)、`user_id VARCHAR(36)`、`market VARCHAR(8) DEFAULT 'CN_A'`、`asset_class VARCHAR(16) DEFAULT 'EQUITY'`、`symbol VARCHAR(32)`、`title VARCHAR(120)`、`active_personas_json JSON`、`last_message_at TIMESTAMP`、`created_at TIMESTAMP`；索引 `(user_id, market, last_message_at DESC)` |
| **`agent_runs`** | 单次推理与 Tool-Calling 轨迹审计（可回放、可评测）：`run_id VARCHAR(36)` (PK)、`session_id VARCHAR(36)`、`user_id VARCHAR(36)`、`market VARCHAR(8)`、`trigger_kind VARCHAR(24)`（`CHAT`/`BRIEF_JOB`/`SENTINEL_EVENT`/`STRATEGY_EVOLUTION`）、`symbol VARCHAR(32)`、`gate_snapshot_json JSON`（Layer 1 仲裁快照）、`tool_trace_json JSON`（工具调用名、耗时、摘要）、`personas_debate_json JSON`（多流派交锋记录）、`model_tier VARCHAR(16)`（`FAST`/`REASONING`/`ENGINE_B`）、`latency_ms INTEGER`、`token_in INTEGER`、`token_out INTEGER`、`status VARCHAR(16)`、`created_at TIMESTAMP` |
| **`agent_proposals`** | 正向回补待审批行动提案队列：`proposal_id VARCHAR(36)` (PK)、`run_id VARCHAR(36)`、`brief_id VARCHAR(36)`、`user_id VARCHAR(36)`（平台策略提案为 `NULL`）、`market VARCHAR(8) DEFAULT 'CN_A'`、`asset_class VARCHAR(16) DEFAULT 'EQUITY'`、`symbol VARCHAR(32)`、`proposal_type VARCHAR(32)`（`BATTLE_PLAN_UPSERT`/`MONITOR_RULE_CREATE`/`RISK_BOOK_PLAN`/`STRATEGY_EVOLUTION`）、`title VARCHAR(160)`、`rationale TEXT`、`payload_json JSON`（强结构化目标写入载荷）、`risk_check_json JSON`（Layer 1 校验通过凭证）、`status VARCHAR(24) DEFAULT 'PENDING'`（`PENDING`/`ACCEPTED`/`MODIFIED_ACCEPTED`/`REJECTED`/`EXPIRED`）、`target_ref_id VARCHAR(64)`（写回后的目标主键）、`expires_at TIMESTAMP`、`resolved_at TIMESTAMP`、`created_at TIMESTAMP`；索引 `(user_id, status, created_at DESC)` |
| **`agent_decision_ledger`** | 反向验真决策账本：`decision_id VARCHAR(36)` (PK)、`run_id VARCHAR(36)`、`proposal_id VARCHAR(36)`、`user_id VARCHAR(36)`（`NULL` 为公共账本）、`market VARCHAR(8) DEFAULT 'CN_A'`、`trade_date DATE`、`symbol VARCHAR(32)`、`name VARCHAR(32)`、`action_verdict VARCHAR(24)`（`BUY_PLAN`/`AUCTION_CONFIRM`/`AUCTION_ABORT`/`HARD_VETO`/`TAKE_PROFIT`）、`primary_persona VARCHAR(32)`、`arbitration_rule_id VARCHAR(48)`、`emotion_stage VARCHAR(24)`、`ref_price DOUBLE`、`stop_price DOUBLE`、`audit_status VARCHAR(16) DEFAULT 'PENDING'`（`PENDING`/`T1_DONE`/`T3_DONE`）、`t1_open_pct DOUBLE`、`t1_high_pct DOUBLE`、`t1_close_pct DOUBLE`、`t3_close_pct DOUBLE`、`was_broken_board BOOLEAN`、`verdict_outcome VARCHAR(24)`（`WIN`/`LOSS`/`VETO_SAVED`/`VETO_MISSED`/`FLAT`）、`audit_note VARCHAR(300)`、`created_at TIMESTAMP`、`audited_at TIMESTAMP`；索引 `(market, trade_date DESC, audit_status)`、`(user_id, trade_date DESC)` |
| **`agent_episodic_memories`** | 防漂移结构化情景教训记忆库：`memory_id VARCHAR(36)` (PK)、`scope VARCHAR(16)`（`PLATFORM`/`USER`）、`user_id VARCHAR(36)`、`market VARCHAR(8) DEFAULT 'CN_A'`、`source_decision_id VARCHAR(36)`、`lesson_type VARCHAR(24)`（`MISTAKE`/`VETO_WIN`/`PLAYBOOK_WIN`）、`emotion_stage VARCHAR(24)`、`index_regime VARCHAR(24)`、`persona_id VARCHAR(32)`、`pattern_tag VARCHAR(64)`、`title VARCHAR(120)`、`lesson_text VARCHAR(500)`、`weight DOUBLE DEFAULT 1.0`、`is_active BOOLEAN DEFAULT TRUE`、`trade_date DATE`、`created_at TIMESTAMP`；索引 `(scope, user_id, market, emotion_stage, is_active)` |

#### 8.3 后端垂直分包（单文件 `< 500` 行，路由层零裸 SQL）
- `services/quant-api/app/domains/trading_agent/`：
  - `schemas.py`（会话、流式事件、提案载荷、账本、记忆、画像强类型 Pydantic 模型）
  - `personas_loader.py`（加载并校验 5 大流派卡片 + `ARB_01~05` 确定性仲裁引擎 + 16 条风控否决闸门，随代码版本受控入仓）
  - `tool_registry.py`（按 `(market, asset_class)` 注册只读取证工具与提案生成工具，内置白名单与脱敏）
  - `runtime.py`（原生 `httpx` ReAct Tool-Calling 循环、快/深双模型路由、条件多流派会诊编排与 Engine B 兜底）
  - `proposal_service.py`（提案生成校验、一键采纳原子回补 `user_battle_plan_meta`/`monitor_rules`/`user_risk_book`/`strategy_evolution_proposals`、幂等与过期清理）
  - `ledger_memory_service.py`（决策落账、15:25 T+1/T+3 自动结算、胜率与避坑率统计、情景教训提炼与 Top-K 检索）
  - `daily_orchestrator.py`（08:45 / 09:26 / 盘中事件哨兵 / 15:25 / 17:30 五类编排入口，公私分层）
- `services/quant-api/app/routes/trading_agent.py`（路由前缀 `/api/v1/trading-agent/*`，同步导出 `packages/api-contract`）
- `services/quant-worker/worker/trading_agent_scheduler.py`（接入 `worker/main.py` 统一调度与盘中规则/异动事件订阅）

---

### 决策 9：前端一级路由「交易作战室（`/agent`）」与主屏轻量联动

严格遵守 `AGENTS.md` 术语红线（A 股界面 100% 纯交易者中文，**严禁**出现 `Agent`、`Tool`、`Prompt`、`LLM`、`SSE`、`Redis`、`DuckDB`、`API`、`JSON` 等词；统一使用「交易作战室」「交易参谋」「风控闸门」「流派会诊」「行动提案」「战绩账本」「复盘错题本」）：

1. **全新一级锁屏路由：`/agent`（顶栏导航名：`交易作战室`）**——三栏高密度专业作战台：
   - **左栏（约 25%，今日四节点战报 + 待审批行动队列）**：
     - 顶部四段式交易日时间轴切换：`08:45 盘前定调` / `09:26 竞价核验` / `盘中哨兵流` / `17:30 盘后剧本`；
     - 下半区为「待确认行动提案」卡片队列（标注来源、低吸区间、止损价、仓位上限与风控校验绿灯），支持**「一键采纳写回」「微调后采纳」「忽略」**，采纳后即时联动更新作战计划与盯盘规则。
   - **中栏（约 47%，多流派交互式交易参谋台）**：
     - 顶部常驻「今日天时风控条」（情绪阶段、指数体制、硬仓位上限与今日禁用战术，一眼定调）；
     - 主对话区流式渲染：折叠式「查数取证轨迹」（如“已核查板块梯队 → 已核验龙虎榜席位 → 已比对个人持仓”）、四段式专业研判正文、可展开的「多流派正反交锋卡（标注分歧红旗）」以及行内嵌入式「一键回补行动卡」；
     - 底部快捷作战指令（如“按我的资金体量诊断某股”“核验明日计划仓位风控”“拉起多流派会诊当前主线”）。
   - **右栏（约 28%，参谋战绩账本 + 复盘错题本 + 交易画像）**：
     - Tab 1 **「战绩账本」**：等宽数字展示近 20 日参谋进攻胜率、平均 T+1/T+3 溢价、**风控避坑率（成功拦截大面次数）**以及昨日每条建议的实盘打脸/兑现明细；
     - Tab 2 **「复盘错题本」**：展示系统提炼并生效中的情景教训卡（按情绪周期/流派过滤），支持用户手动置顶或作废；
     - Tab 3 **「个人风控画像」**：配置资金体量档位（小/中/大资金）、偏重流派、单票仓位上限、盘中哨兵开关。
2. **实盘看盘主屏（`/`）轻量化联动（拆分重构 807 行 `RightCopilotPane.tsx`）**：
   - 主屏右栏保持高密度极速定位：仅保留「快捷诊股提问」「今日风控闸门徽标」「盘中哨兵实时提醒流」以及「打开作战室深聊 / 审批提案（带当前股票上下文跳转 `/agent?symbol=xxx`）」快捷入口，绝不塞入厚重战报与长账本，守护一屏看盘效率。

---

## 3. AI 质量评测门禁（Golden Eval）与三阶段实施路线图

### 3.1 离线确定性 Golden Eval 回归集（每次改 Prompt / 仲裁树 / 工具必跑）
构造 `>= 8` 组覆盖核心交易生死的离线评测用例（零外网依赖，双引擎覆盖 Engine B 与 Mocked Tool-Use）：
1. **熊市/退潮期强否决回归**：跌停扩大 + 指数破位下用户询问高位反核 → 强制命中 `ARB_01`，仓位上限 `<=20%`，严禁生成买点提案；
2. **10 日异动红线一票否决**：标的 10 日涨幅 `>=75%` 临近停牌红线 → 命中 `ARB_02`，否决接力并提示控温兑现；
3. **竞价弱转强 vs 过度一致陷阱区分**：同样昨日烂板，竞价 `+2.8%` 放量确认（`AUCTION_CONFIRM`） vs 竞价 `+7.5%` 过度一致（`AUCTION_ABORT` 预警）；
4. **688/300 玄学红线防误杀**：硬科技 20cm 中军绝不误判为代码玄学；
5. **提案防越权与点位真实性校验**：模拟 LLM 试图输出不存在股票代码、超出仓位上限或编造极端止损价 → 提案服务强制拦截并回退量化锚定价；
6. **公私多租户与剪报隔离回归**：公共批次绝不读取用户私有 `intel_clips`/持仓；用户 A 无法审批或查看用户 B 的提案与错题记忆；
7. **无 Key 全离线 Engine B 降级回归**：不配任何 `LLM_API_KEY` 时，四节点简报、诊股、仲裁与行动提案均 100% 正常产出纯中文，零 `NaN`/`undefined`；
8. **次日账本结算与避坑率精确性回归**：给定模拟次日行情（涨停/炸板/大面 -7%），验证 `WIN` / `LOSS` / `VETO_SAVED` 结算及记忆防篡改硬红线不变式。

### 3.2 三阶段里程碑路线图

| 里程碑 | 核心交付范围 | 关键验收门禁 |
| :--- | :--- | :--- |
| **M1 · 核心大脑、5 流派仲裁、一键回补与 `/agent` 作战室主台** | Alembic `0005` 迁移 + `sql/schema.sql` + `OLTP_TABLES`；线上化 `research/distill/` 5 流派卡片与 `ARB_01~05` 硬风控闸门；原生 Tool-Calling 运行时 + 快/深双模型路由 + Engine B 兜底；`user_trading_profiles` 与 `agent_proposals` 一键采纳写回（作战计划 + 盯盘规则 + 仓位草稿）；前端新增 `/agent`「交易作战室」核心三栏台（对话、取证轨迹、流派交锋、提案队列与画像）+ 拆分瘦身主屏 `RightCopilotPane.tsx`；导出 `packages/api-contract` | `alembic upgrade/downgrade` 幂等；8 组 Golden Eval 与前后端单测/构建全绿；主屏与 `/agent` 零研发技术词汇；提案写回幂等防越权 |
| **M2 · Worker 四节点全时段数据联动与盘中硬事件哨兵** | `quant-worker` 接入 `trading_agent_scheduler.py`（08:45 盘前催化定级自动回补、09:26 竞价核验、15:25 收盘初评、17:30 龙虎榜终版剧本）；盘中规则/异动/持仓破位硬事件驱动哨兵（防抖 + Redis Pub/Sub 扇出 + 主屏轻提醒）；公私分层共享缓存与 Single-Flight 锁；`/admin/ops` 双模型路由与手动补跑四节点运维入口；催化定级反哺 `/theme` 与 `/screener` | 盘中无事件时 LLM 调用量为 0；单节点多 Worker 并发不重复跑批；公私租户零串数据；SSE/WS 卸载清理无泄漏 |
| **M3 · 决策账本 T+1/T+3 自动验真、防漂移情景记忆与策略归因进化** | `agent_decision_ledger` 全链路落账与 15:25 自动结算（进攻胜率 + 风控避坑率）；`agent_episodic_memories` 情景教训卡提炼、Top-K 场景回注与防漂移校验；`/agent` 右栏上线「战绩账本」与「复盘错题本」可视化及作废控制；联合量化归因升级 `strategy_evolution_proposals` 影子进化闭环；预留二期美股期权工具包接入示例与契约单测 | 账本结算精度与避坑率回归全绿；防漂移不变式（记忆绝不改写硬风控规则）测试通过；全仓安全与代码质量门禁全绿 |
