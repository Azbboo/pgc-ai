# ADR-006 · PGC-AI 单一事实源、09:25 竞价选股矩阵与去套话 AI 统一架构决策

- **状态**：已审批启动 Phase 1（`feat/kol-live-roster` 已并入 `main`，Alembic 迁移编号顺延为 `0008_unified_auction_and_calibration.py`）
- **前置依赖**：
  - [ADR-001 · 商业化多用户目标架构](001-commercial-architecture.md)（PostgreSQL OLTP + Redis + DuckDB 只读 OLAP + 独立 `quant-worker`）
  - [ADR-002 · 多市场演进与美股期权工作台](002-us-market-options-architecture.md)（A 股与美股物理/命名空间隔离及 `us_copilot_service` 边界）
  - [ADR-003 · 用户运营管理后台、审计日志与会员权益体系](003-user-admin-membership-architecture.md)（`platform_settings.llm_config`、AI 配额拦截 `EntitlementService` 与审计日志）
  - [ADR-004 · 信息收集、选股研判 Agent 与全站联动](004-intel-research-agent-architecture.md)（信息漏斗与全站板块联动）
  - [ADR-005 · 专业交易 Agent、全时段数据联动与回补自进化](005-trading-agent-architecture.md)（三层混合脑、账本核销、情景记忆与 `/agent` 作战室）
- **核心研究与实战输入**：
  - `research/distill/`（279 交易日零未来函数实证：`distilled_playbooks.yaml`、`verification_report.json` 全局铁闸 `G1~G5` 与实证战法 `R03`/`R08`/`R09`/`R16`，以及 `research/pipelines/` Step-6c 双指数与题材资金流消融结论）
  - 原战法融合输入：竞价猎手池 `auction_hunter`（两层评分 + 9:20/9:25 双帧封单状态机）+ 开盘啦题材板块强度 v3（截面百分位 + 流出占比双向广度）+ `gen_auction_cards.py dual_score`（`pro`/`k3` 双通道 3 采样中位数 + 相似案例 few-shot + `T+1` 核销分档偏移反哺）
- **适用范围**：`apps/web`、`services/quant-api`、`services/quant-worker`、`packages/api-contract`、`sql/schema.sql`

---

## 1. 背景与代码审计实证问题清单

经过对全仓数据采集、存储路由、选股引擎、AI/LLM 调用链及竞价链路的代码级深度审计，确认当前 A 股主系统存在三大系统性断层，必须在统一架构下彻底收口：

### 1.1 数据流自洽性与反哺断层

1. **情绪周期与温度存在 4 套互不自洽的口径与数据源**：
   - `app/domains/screener/snapshot_service.py` 写库 `market_pulse_daily`（剔除 ST，但 `promotion_rate` 误算为当日连板数/当日涨停数）；
   - `app/domains/overview/service.py` 在线模式绕过 `market_pulse_daily` 直调 `indexdaily` + 未去 ST 的 `limit_pool_history` 另算一套温度；
   - `app/domains/review/panoramic/service.py` 直调 MeoZ `emoindic_daily` 真实字段（`s2/s6/u5/u12/d3/fp108/l17/l2up_rate`）计算 6 阶段但不落盘；
   - `app/connectors/sync_meoz_daily.py` 尝试解析 `emoindic_daily` 时使用了不匹配的字段名（`limit_up_cnt`/`zt_count` 等），导致全量回退硬编码默认值并覆写 `market_pulse_daily`。
2. **主采集链路漏采炸板股 (`type="ub"`)**：`snapshot_service.py`、`live_intraday_service.py` 与 `radar_service.py` 仅拉取 `type=["u","d"]`，未拉取 `ub`（`panoramic/service.py` 单独直调了 `ub`），导致 `limit_pool_history` 炸板样本系统性偏少，连带失真炸板率、断板策略及安全空间判断；且部分榜单未统一剔除 ST 股。
3. **虚假常量、Mock 混染与死表依赖**：
   - `app/domains/intel/boards_service.py` 读取 `screener_daily_snapshot` 时给全市场每只股硬编码 `"vol_mult": 1.6`；
   - `app/connectors/sync_meoz_daily.py` 写入 `daily_quotes` 时硬编码均线/量比/换手；
   - `app/domains/intel/baseline_seed.py` 在盘中或表空时往真库插入打上当天真实日期的 5 只静态演示股假记录，且后续真实 `INSERT OR REPLACE` 不会清理；
   - `app/domains/echelon/real_ladder.py` 资金流向桑基图按固定 `55%/30%/15%` 硬拆成交额；
   - `theme_rotation_daily`、`theme_intraday_bars`、`sector_anomalies` 仅由静态种子写入，无实盘 Worker 刷新，`theme_radar_service.py` 未命中时用当日单日涨幅公式伪造 5 日累计涨幅。
4. **4 套选股/评级引擎互不联通，旁路高价值数据几乎零反哺**：
   - `screener/scan_service.py`、7 策略赛马 `strategy_arena`、`research_pool_service.py`、`trading_agent/funnel_engine.py` 各自独立打分，同一只股可能一边被 `funnel_engine` 判 `AVOID`，一边被研究池给 `S 级`；
   - 板块助攻全用粗粒度 `stock_directory.industry` 统计，未接入 `theme_members_cache`/`themedaily_jx` 真实概念与资金流；
   - `seat_analytics_service.py` 的游资 30 日胜率、`verify_seat_authenticity()` 的套壳席位识别、`kol_scorecards` 的 KOL 战绩、`compute_safety_space()` 的精准异动红线、`agent_episodic_memories` 的错题记忆及 `user_risk_book` 的实盘记录均未有效反哺选股；
   - 盘后龙虎榜同步（`intel/sync_service.py` -> `intel_sources.py`）未对齐 `panoramic/dragon_tiger.py` 的 121 位游资词典解析、`lhb_seat_aliases` 与 `verify_seat_authenticity()`；`hotmoney_resonance` 回测在无龙虎榜历史日用 `amt * 0.14` 伪造净买额。
5. **存储与多副本一致隐患**：
   - `DualLayerStorageClient` 将 `hybrid` 静默路由到 DuckDB，导致 `strategy/verification_service.py` (`_ensure_arena_ready`) 对 PG 表 `strategy_versions` 与 DuckDB 表 `strategy_daily_picks` 做跨库 `NOT EXISTS` 关联查询出错；
   - `ENABLE_EMBEDDED_SCHEDULERS` 默认配置存在与 `quant-worker` 争抢 DuckDB 写锁风险，且大量实时热缓存留在进程内 `dict` 而非 Redis；
   - `intel/boards_service.py` 统计 `intel_clip_mentions` 看多人数时未按 `user_id` 隔离，存在跨租户私有剪报信息泄漏。

### 1.2 AI 能力“套话化”与工程缺陷

1. **6 处纯规则模板挂 AI 名义**：研选池 `ai_grade`/`ai_summary`（`research_pool_service.py`）、WS 盘中哨兵推送（`ws/intraday_flash.py`）、作战室「多派观点会诊」静态 `persona_view`（`trading_agent/runtime.py`）、3 段 f-string 错题记忆（`ledger_memory_service.py`）等均为零 LLM 静态模板。
2. **真调 LLM 链路的四大套话根因**：
   - `agent_service.py` 中 `SYSTEM_TRADER_PROMPT` 仅 4 句话且 5 个场景共用；
   - `research/distill/artifacts/distilled_playbooks.yaml` 全仓 0 次引用，`copilot_personas.json` 核心心法与否决清单 0 次注入 Prompt；
   - 4 条链路采用“先拼确定性规则模板再丢给 LLM 润色”的反模式；`run_sentinel_brief` 甚至零行情上下文裸奔调 LLM；
   - 全部对话入口（右栏副驾驶与 `/agent` 作战室）虽然落库消息但均未读回历史对话，呈单轮失忆。
3. **待清扫的明确工程 Bug**：
   - **P0 崩溃**：`app/domains/review/panoramic/ai_track_factory.py` 在未设环境变量 `LLM_API_KEY` 时直接对 `None` 调用 `.get_secret_value()` 抛出 `AttributeError`，且绕过 `_resolve_llm_effective`；
   - **P1 假标与漏配额**：`trading_agent/funnel_engine.py` 丢弃 LLM 返回的 `brief_title`/`brief_summary` 且 JSON 解析失败时仍标注 `"大模型研判"`；`routes/deduction.py` 的 `/review/diffusion-ai-deepdive` 与 `/review/panoramic-tracks/generate` 未校验 `enforce_copilot_quota`；多处 `_resolve_llm_effective(settings)` 未传入 `db`；
   - **P2 美股副驾驶缺陷**：`domains/copilot/us_copilot_service.py` 漏传已算出的 `total_net_gex`/`recent_flow_30m`，`strategy-draft` 仅传 3 个 OCC 代码字符串而缺行权价/权利金/IV/Delta/OI，且 `_FORBIDDEN_WORDS` 用子串匹配 `"api"` 会误杀 `"capital"`/`"rapid"` 触发静默回退模板。

### 1.3 09:25 竞价选股断层

- **上游现成接口未接**：`meoz_manifest_cache.json` 已包含 `theme_auc_kp`（板块竞价）、`daily_auc_fd`（竞价封单）、`daily_auc_detail`、`auc_kp`/`auc_kp_down`（开盘啦竞价抢筹净额/核按钮）、`theme_lib_kp`/`theme_lib_detail_kp`（开盘啦题材）、`valuation`（流通市值/换手率）与 `themefundflow_jx`，生产端均未落地。
- **生产 DuckDB 缺历史表**：`pgc_ai_20d.duckdb` 缺少 `daily_auction`、`daily_valuation`、`theme_daily_flow` 等表，导致 `R08`（熊市 OOS 唯一正收益 `+1.48%`、夏普 `2.00`）、`R03`（2~4 板龙头温和竞价 `+1.24%`）、`R09`（断板低开防核反抽，带熊市熔断）与 Step-6c 双指数+题材资金流过滤均未接入生产；反而回测负期望的 `first_board_pullback` 仍占 `/screener` 默认页。

---

## 2. 决策一 · 单一事实源（Single Source of Truth）与 120 交易日数据底座

### 2.1 存储写入与隔离铁律

1. **单一写者与原子发布**：所有全市场 OLAP 行情、竞价、估值、题材与情绪数据均由独立进程 `services/quant-worker` 单写并经 `publish_duckdb_snapshot` 原子发布至只读 `pgc_ai_20d.duckdb`；API 副本保持 `DUCKDB_READ_ONLY=true`、`ENABLE_EMBEDDED_SCHEDULERS=false`。
2. **热缓存迁移 Redis**：移除 `_panoramic_cache`、`_radar_cache`、`_rolling_live_cache`、`_last_bundle_cache`、`_AUCTION_MAP_CACHE` 等多副本不共享进程内存字典，统一迁入 Redis（带 Single-Flight 锁与短 TTL）。
3. **禁止跨库混合 SQL**：OLTP（PostgreSQL，43+ 张业务/用户/交易表）与 OLAP（DuckDB，120 交易日市场快照与竞价宽表）严格分库查询、Python 内存归并；重构 `strategy/verification_service.py` 等跨库 SQL。
4. **清除伪造与 Mock 混染**：删除 `baseline_seed.py` 盘中写入当天日期演示股逻辑；删除 `boards_service.py` 假常量 `vol_mult=1.6`；删除 `hotmoney_resonance` 历史假净买额代理 `amt * 0.14`；修复 `intel_sources.py` 与 `panoramic/dragon_tiger.py` 统一走四层席位解析与 `verify_seat_authenticity()`；对 `intel_clip_mentions` 统计强制按 `user_id` 隔离。

### 2.2 Schema DDL 方案（120 交易日 DuckDB 扩展 + PostgreSQL Alembic `0008`）

> [!NOTE]
> `feat/kol-live-roster` 已占用 `0007_intel_follows.py`，本 ADR 的 PostgreSQL OLTP 迁移编号定为 `0008_unified_auction_and_calibration.py`（`down_revision = "0007_intel_follows"`）。 DuckDB `limit_pool_history` 保留现有列名 `is_break` 与 `first_time` 以向后兼容。

#### A. DuckDB OLAP（`120` 交易日滚动窗口，`pgc_ai_20d.duckdb`）

| 表名 | 数据源 | 核心字段与职责 |
| :--- | :--- | :--- |
| **`market_emotion_daily`** | `emoindic_daily` + 统一去 ST `limit_pool` + `indexdaily` | `trade_date DATE PRIMARY KEY`, `zt_cnt`, `dt_cnt`, `broken_cnt`, `seal_rate`, `promotion_rate`（昨日涨停今日晋级率）, `max_board`, `market_amount_yi`, `emotion_score`, `emotion_stage`（唯一权威 6 阶段：`ice/start/ferment/climax/diverge/ebb`）, `sh_above_ma10`, `sh_above_ma20`, `cy_above_ma10`, `cy_above_ma20`, `index_regime`（`BULL/NEUTRAL/BEAR`） |
| **`limit_pool_history`**（补全） | `limit_pool` (`u`/`d`/`ub`) | 强制合并炸板股 `type="ub"` 与统一去 ST 规则，保留既有 `is_break`、`first_time`、`open_times`、`fd_amount_yi` 列 |
| **`daily_valuation`** | MeoZ `valuation` | `(trade_date, symbol)` 主键，`circ_mv_yi`, `free_mv_yi`, `turnover_rate`, `turnover_rate_f`, `volume_ratio` |
| **`daily_auction`** | `daily_auc` + `auc_kp` + `auc_kp_down` | `(trade_date, symbol)` 主键，`m_price`, `auc_pct_chg`, `auc_amt`, `auc_vol`, `auc_vol_ratio`, `auc_to_pre_vol_pct`, `auc_to_pre_auc_vol_ratio`, `auc_turnover_rate`, `open_bid_pct`, `auc_net`, `auc_buy`, `auc_sell`, `kp_nuke_flag` |
| **`daily_auction_fd_frames`** | `daily_auc_fd`（09:20:05 与 09:25:15 双帧） | `(trade_date, symbol)` 主键，`ztwme_0920`（9:20 封单额）, `ztwme_0925`（9:25 封单额）, `seal_state`（`new_seal/add/stable/reduce/gone/none`）, `fd_ratio` |
| **`theme_kpl_members`** | `theme_lib_kp` + `theme_lib_detail_kp` | `(trade_date, theme_code, symbol)` 按日快照（防历史题材漂移，**仅当日盘中未落盘时允许实时兜底**） |
| **`theme_daily_flow`** | `themedaily_jx` + `themefundflow_jx` | `(trade_date, theme_code)` 主键，`theme_name`, `pct_chg`, `mf_net_yi`, `above_ma10`, `zt_cnt`, `cum_5d_pct`（真实 5 日计算，禁止单日公式伪造） |
| **`theme_auction_daily`** | `theme_auc_kp` + 板块强度 v3 截面聚合 | `(trade_date, theme_code)` 主键，`theme_name`, `stock_count`, `strong_cnt`, `strong_ratio`, `auc_net`, `auc_buy`, `auc_sell`, `bs_ratio`, `out_ratio`, `avg_vr`, `avg_chg`, `sector_score`（10~20）, `is_emerging_small BOOLEAN`, `is_fake_strong BOOLEAN` |

#### B. PostgreSQL OLTP（Alembic `0008_unified_auction_and_calibration.py`，`down_revision = "0007_intel_follows"`，同步更新 `sql/schema.sql` 与 `OLTP_TABLES`）

| 表名 | 核心职责与关键字段 |
| :--- | :--- |
| **`auction_candidates_daily`** | 每日 09:25 多策略汇合候选主表：`candidate_id` (PK)、`trade_date`、`symbol`、`name`、`strategy_tags_json`（命中 `auction_hunter` / `r08` / `r03` / `r09` 列表）、`hunter_score`（0~100）、`hunter_grade`（`S/A/B`）、`sector_name`、`sector_score`、`peer_rank`、`seal_state`、`chg_risk_flag`、`gate_passed BOOLEAN`、`veto_reasons_json`、`dual_ai_prob`、`dual_ai_raw`、`pro_score`、`k3_risk`、`dual_veto BOOLEAN`、`verdict_tier`（`CORE_MEAT`/`HIGH_RISK`/`LOCKED_LIMIT`）、`is_frozen BOOLEAN`（09:25:15 锁定标志） |
| **`auction_ai_score_traces`** | `dual_score` 全链路回溯审计：`trace_id` (PK)、`trade_date`、`symbol`、`briefs_json`（8 维无未来函数画像）、`market_ctx_json`、`fewshot_ids_json`、`pro_samples_json`、`k3_samples_json`、`pro_median`、`k3_median`、`band_adjust`、`ai_raw`、`ai_prob`、`model_routing_json`、`created_at` |
| **`auction_ai_outcomes`** | 15:35 自动核销与相似案例库：`outcome_id` (PK)、`trade_date`、`symbol`、`entry_strategy`、`ai_prob`、`hunter_score`、`sector_score`、`t0_o2c_pct`、`t1_open_pct`、`t1_high_pct`、`t1_close_pct`、`is_t0_zt BOOLEAN`、`is_big_meat BOOLEAN`（`T+1 >= 5%` 或封板）、`feature_vector_json`（零未来函数相似度检索）；索引 `(trade_date DESC, is_big_meat)` |
| **`auction_calibration_bands`** | 分档偏移校准与动态因子修正：`calib_id` (PK)、`as_of_date`、`band_key`（如 `50_60`/`60_70`）、`sample_count`、`empirical_win_rate`、`band_adjust`（`sample_count >= 20` 生效，遵循只降不猛升防过拟合）、`dynamic_factor_weights_json`（替代原静态 B3 因子硬编码） |

---

## 3. 决策二 · 三层解耦反哺与统一选股风控裁决底座

彻底废除 `scan_service`、`strategy_arena`、`research_pool_service`、`funnel_engine` 各自为政的打分逻辑，抽象统一服务 **`UnifiedSelectionEngine`**（位于 `services/quant-api/app/engines/unified_selection/`），全站选股雷达、竞价板块、研究池评级、作战室候选全部调用同一裁决引擎，前端仅作视图切分与字段裁剪。

```mermaid
flowchart TD
    DATA["单一事实源: 统一情绪 / 双指数 / 120日宽表 / 真实题材资金流 / 真假游资"] --> L1
    L1["Layer 1 · 硬风控闸门 (一票否决 / 仓位封顶)\n1.统一情绪周期(退潮空仓/抬高门槛)\n2.双指数 MA10/MA20 牛熊开关\n3.compute_safety_space 精准 10D/30D 异动红线\n4.套壳席位 / 拉萨接盘 / 重大利空催化"] -->|"通过或标记降级"| L2
    L2["Layer 2 · 可回测客观加减分 (严格零未来函数)\n1.开盘啦/276概念真实主线趋势与资金流共振\n2.真游资席位 30 日胜率加权\n3.策略形态与竞价量价得分"] --> L3
    L3["Layer 3 · 实盘叠加与个性化层 (不污染历史回测)\n1.盘前/盘中实时情报催化加权\n2.KOL 共振警示 & 个人错题本/实盘账本\n3.作为叠加警示与 AI 研判上下文"]
```

- **Layer 1（硬风控闸门）**：一票否决或强制仓位封顶。任何策略与 AI 不可突破 Layer 1（如 `DANGER` 级 10D/30D 异动红线、熊市/退潮期强否决、龙虎榜套壳/纯拉萨接盘、退市/重大利空公告）。
- **Layer 2（可回测客观分）**：所有因子在 DuckDB 120 日宽表中具备历史日快照，保证历史回测与盘中实盘逻辑 100% 一致，真正实现题材资金流（Step-6c `V3/V10`）与真游资胜率对选股的正向反哺。
- **Layer 3（实盘叠加/个性化层）**：不写入可回测基础分，避免引入未来函数与噪声污染；实时新闻催化、KOL 战绩共识与用户 `user_risk_book` / `agent_episodic_memories` 作为实盘排序参考徽标和 AI `dual_score` 上下文输入。

---

## 4. 决策三 · 09:25 竞价选股体系（融合优化版 `auction_hunter` + 板块强度 v3 + `R08/R03/R09` + `dual_score`）

### 4.1 端到端时序全景

```mermaid
flowchart LR
    T0["09:15-09:20\n试盘可撤单提示防骗炮"] --> T1["09:20:05\nWorker 首帧抓取 daily_auc_fd"]
    T1 --> T2["09:20-09:25\n每15s实时预览(标注试盘未定格)"]
    T2 --> T3["09:25:15\n定格全量快照落盘\n板块强度v3 + Layer-1四战法出票"]
    T3 --> T4["09:25:20-09:25:45\ndual_score 对 Top 15 并发打分\n(pro/k3 双通道 x 3采样中位数)"]
    T4 --> T5["09:26:00 前\nWS 推送定格战报与核心候选"]
    T5 --> T6["15:35 盘后\nT+0(O2C)/T+1 核销\n更新案例库与校准偏移反哺次日"]
```

### 4.2 顶层定调：开盘啦板块强度 v3（优化版）

- **唯一题材口径**：采用开盘啦题材（`theme_lib_kp` / `theme_lib_detail_kp` / `theme_auc_kp`），不用申万行业。严格遵守**防漂移铁律**：历史回测与复跑仅读 `theme_kpl_members` 当日历史落盘快照；仅当**当天实盘**盘中尚未回填时，合并开盘啦实时题材兜底。
- **6 因子截面百分位加权**：逐题材累加成分股 `n`、`chg`、`vr`、净额 `net`（`auc_kp` 正源优先）、`buy`、`sell`、强势票数 `s5`（`chg >= 5%` 主板 / 20cm 按 `>= 10%` 归一化）、`pos`/`neg`（`net > 0` / `< 0` 票数），计算截面百分位 `pct(val)`：
  $$\text{pct\_score} = 0.30\,\text{pct}(\text{net}) + 0.20\,\text{pct}(\text{bs}) + 0.15\,\text{pct}(\text{s5\_ratio}) + 0.15\,\text{pct}(\text{s5}) + 0.10\,\text{pct}(\text{avg\_vr}) + 0.10\,\text{pct}(\text{avg\_chg})$$
  $$\text{sector\_score} = \max(10, \min(20, \text{round}(\text{pct\_score} \times 20)))$$
- **硬门槛、双向广度与两项优化**：
  1. **硬门槛与防虚强**：无强势票（`s5 == 0`）→ `10` 分；真弱（`net < 0` 且 `out_ratio >= 45%`）→ `10` 分；豁免（`net < 0` 但 `out_ratio < 45%` 仅大票拖累）→ 正常排名；虚强（`net >= 0` 但 `out_ratio > 55%` 大票撑门面）→ 封顶 `14` 分；无 `net` 时 `out_ratio = 0.5`。
  2. **小样本分层优化**：`n < 5` 剔除；`5 <= n < 15` 设「新锐小题材」直通通道（需满足 `s5 >= 2` 且 `s5_ratio >= 25%` 且 `net > 0` 且 `out_ratio < 45%`），上限 `18` 分，不误杀发酵首日细分题材。
  3. **个股身位折算**：单只股票获取所属最强题材分时，叠加题材内竞价涨幅排名 `_peer_rank` 身位系数——前 3 名或前 10% 拿 `100%` 板块分，第 4~8 名打 `0.85` 折，更后排封顶 `12` 分，彻底杜绝边缘杂毛白嫖主线满分。
- **伴随预警条**：联动 `auc_kp_down`（竞价核按钮榜）与高开 `>= +6%` 过度一致陷阱提示，定调当日早盘风险温度。

### 4.3 Layer-1 竞价四战法出票矩阵（共享 Layer-1 硬风控与板块强度 v3）

1. **`auction_hunter`（竞价猎手优化版）**：
   - **总分与分级**：`total_score = min(price_score + volume_score + seal_score + sector_score, 100)`，分级维持 `S >= 95 / A >= 70 / B`；`auc_net > -500万` 门禁（当有效净额样本 `< 10` 只判定为半就绪时自动回退全池防误杀）；**不加 `net_bonus`**（沿用实证结论防稀释 S 级胜率）。
   - **板幅归一化与一字板分流**：按 10cm（主板）与 20cm（创/科，2x 阈值）归一化；**竞价已封死涨停的一字板独立分流至「🔒 竞价封单风向标」**，看板块高度而不占可买候选名额。
   - **甜区化 `price_score`（0~30 分，同频 279 天 G2 实证）**：可买池改倒 U 型甜区，主板 `+2.0%~+5.5%` 满分 `30`、`+5.5%~+8.0%` 给 `22` 分、`> +8.0%` 降档至 `15` 分并打 `chg_risk` 追高警示（创业板 `> 16%`）、`0%~+2.0%` 给 `14` 分、`< 0%` 给 `0` 分（20cm 按 `2x` 映射），不再让高位兑现陷阱在第一层挤占甜区票。
   - **复合流动性 `volume_score`（0~30 分）**：要求流动性底线 `auc_amt >= 1500万` 且 `circ_mv_yi >= 25亿`；由竞价量比 `vr` 与占昨全天量比 `auc_to_pre_vol_pct` 复合打分，防止冷门小盘单日虚假高量比刷分。
   - **双帧封单状态机 `seal_score`（0~30 分）**：比对 `09:20:05`（`ztwme_0920`）与 `09:25:15`（`ztwme_0925`）：`new_seal = 30`、`add (r >= 1.1) = 25`、`stable (0.9 <= r < 1.1) = 20`、`reduce (r <= 0.9) = 10`、`gone = 0`、`none = 20`；增设有效封单量级校验，并将 **`gone`（撤封消失）同步写入 `k3` 强风险特征**。
2. **`r08_weak_to_strong`（默认首选 · 主线分歧弱转强）**：279 天实证中熊市 OOS 唯一正收益战法（OOS `+1.48%`、夏普 `2.00`）——昨日炸板或红盘大烂板/两日前涨停昨日放量收阳站上 MA5 + 主线题材或行业涨停 `>= 2` + `circ_mv >= 30亿` + 10 日涨幅 `< 75%` + 非退潮 + 竞价 `+1.0%~+4.5%` + `auc_to_pre_vol_pct >= 4.0%` + `auc_to_pre_auc_vol_ratio >= 1.5` + `auc_amt >= 3000万`。
3. **`r03_leader_relay`（2~4 板主线龙头温和接力）**：昨日 2~4 连板 + 龙头辨识度/板块助攻 + 10 日未触及异动红线 + 非退潮/高潮 + 竞价 `+1.0%~+4.5%` 温和放量确认。
4. **`r09_anti_nuke`（断板低开防核反抽 · 带熊市熔断）**：昨日真断板炸板 + `circ_mv >= 30亿` + 竞价 `-6.5%~-1.8%` 且 `auc_amt >= 2000万`、`auc_to_pre_vol_pct >= 1.5%`；**强制绑定大盘牛熊/情绪周期硬熔断**（熊市体制或退潮期自动熔断停用）。

### 4.4 Layer-2 统一双通道 AI 评分器（`dual_score`）与核销闭环

对 Layer-1 四个子战法汇合去重后的 **Top 15 候选**执行异步并发双通道评估（`CHUNK=4`、并发 `<= 12`，约 15~25 秒完成）：

1. **8 维无未来函数个股画像 `_score_brief`（严格读取 T-1 及以前 + 当日 09:25 竞价）**：
   - `[身份]` 7 条博弈生态位（情绪标杆 `>=3板` / 主线核心 `2板` / 龙头候选 `首板` / 趋势中军 / 超跌反弹 / 独立逻辑）；
   - `[排名]` 同开盘啦题材内竞价涨幅排名 `_peer_rank`；
   - `[阶段]` 启动 / 发酵 / 加速 / 高位博弈 / 退潮；
   - `[辨识度]` 近 20 日涨停次数 + 最大连板高度；
   - `[题材共振]` 题材昨涨停数 + 今日板块强度 v3；
   - `[昨日质量与位置]` 早封/封单比/缩量/烂板/首封晚 + 5 日/20 日累计涨幅；
   - `[真假游资与席位]` **（新增）** 近 3 日龙虎榜真游资 30 日胜率 vs 套壳/拉萨接盘警示；
   - `[异动安全距离]` **（新增）** `compute_safety_space()` 精确 10D/30D 异动余量。
2. **市场上下文 `ctx` + 零未来函数相似案例 few-shot**：
   - `ctx` 注入统一 T-1 情绪周期与温度、昨日复盘基调、**仅当天实盘 09:00–09:30 窗口注入盘前新闻**（历史重跑严禁注入，防未来信息污染）、以及昨日 `T+1` 校准账本摘要；
   - 相似案例库检索 `trade_date < 上一交易日` 的最相似 3 笔已核销硬事实（**上线冷启动**：通过 `quant-worker` 120 交易日历史宽表回放 Layer-1 候选并结算 `T+0/T+1`，上线首日即拥有 ~1,000 笔真实零未来函数案例库）。
3. **配置化异构双通道 + 3 采样取中位数**：
   - **`pro` 通道（做多视角，`temp=0.15`）**：按 6 步思维链（身份 → 位置 → 节点分歧/一致 → 量价 → 辨识度 → 相似案例），结合 279 天核心博弈观（竞价分歧=好事、高开 `>9%`/高位 3 板+一致加速=兑现风险、甜区 2~6% 最佳），输出 `P(T日涨停 OR T+1大肉 >= 5%)`（`0~100`）；
   - **`k3` 通道（冷血风控，`temp=0.2`）**：联合判别今日勉强封板但次日低开兑现风险，识别对手盘四类硬伤（身份/位置/节点/个股）及 `seal_state=gone`、套壳席位、异动红线硬特征，输出 `k3_risk`（`0~100`）+ 一句拦截理由 + `veto`；
   - **模型路由与降噪**：支持在 `platform_settings.llm_config` 独立配置 `pro_model` 与 `risk_model`（未配异构时自动复用全局主模型 + 独立系统 Prompt 与温度）。实盘每通道 **3 次采样取中位数**（`veto` 任一采样命中即拦截，风控保守）；历史回测默认 1 采样经济模式。单通道失败降级单边，双挂或无密钥时回退纯确定性量化统计模型并显式标注「量化规则视图」。
4. **合成公式、三态决断与 15:35 核销闭环**：
   - `ai_raw = 0.5 * pro_median + 0.5 * (100 - k3_median)`；若 `veto=True`，`ai_raw = min(ai_raw, 15)`；叠加动态校准偏移得到 `ai_prob = clamp(ai_raw + band_adjust, 0, 100)`；
   - **三态决断**：**🏆 核心候选**（常态 `ai_prob >= 55`，退潮期随 Layer-1 自动抬升至 `>= 68`）、**⚠️ 高风险提示**（`pro < 15` 且 `k3 >= 75`，警示不误删）、**🔒 涨停一字风向标**（买不进，独立风向标区/置底）；
   - **15:35 自动核销与校准**：每日 15:35 结算 `T+0(O2C)` 与 `T+1` 核销入 `auction_ai_outcomes`，累计样本 `>= 20` 自动重算 `band_adjust`（只降不猛升）与动态统计因子修正表（替代静态 B3 硬编码），全部写入 `auction_ai_score_traces` 供回溯。

### 4.5 前端落点与策略赛马优胜劣汰

- **页面落点**：`/screener` 新增一级「**竞价选股**」板块（上方为开盘啦板块强度 v3 + 核按钮/过度一致预警，下方为 4 战法切换矩阵与 `dual_score` 三态决断卡片，支持直接查看 8 维画像、风控红线与反方理由）；首页 `/` 左栏「竞价」Tab 复用同一份打分结果，支持一键入作战池/设盯盘预警。
- **策略赛马收口**：4 竞价战法正式纳入策略赛马，盘后自动结算 `T+0(O2C)` / `T+1` / `T+3` 并参与参数进化；将实证负期望的 `first_board_pullback` 取消默认首页地位、退居观察位并显式标注历史回测负收益警示；盘前/早盘默认首选切换为 `R08 主线弱转强`。

---

## 5. 决策四 · AI 能力边界重塑、双轨合一与去套话重构

### 5.1 明确“真 AI”与“纯量化”边界（全面摘掉伪 AI 帽子）

| 类别 | 归属 | 涉及能力与处理方式 |
| :--- | :---: | :--- |
| **回归纯量化 + 硬风控透明展示（零 LLM）** | 确定性引擎 | ① 研选池个股评级（`research_pool_service`）；② WS 盘中哨兵秒级推送；③ 09:25 批量出票第一层打分与硬风控闸门；④ 任何接口在未配 `LLM_API_KEY` 时的降级结果——前端一律明示「**量化规则视图**」，绝不冒充大模型结论 |
| **聚焦真 LLM 的 4 项高价值能力** | 真实大模型调用 | ① **非结构化剪报与新闻催化事件抽取**（`clip_parser` + 盘前/盘中催化分类）；② **个股深度研判 & 09:25 竞价 Top 候选 `dual_score` 双视角推演**；③ **盘后真行情错题归因**（结合当天真实涨跌幅/炸板/板块退潮由推理模型生成复盘教训卡）；④ **策略进化归因与过拟合审查**（结合消融结果做参数归因审查，替代纯文字润色） |

### 5.2 根治“套话”的三项硬性规范

1. **砍掉静态 5 流派角色扮演，统一「硬核双视角结构化范式」**：废除静态 `persona_view` 话术卡片；强制把 `distilled_playbooks.yaml` 的 279 天核心铁闸（G1~G5 与异动/竞价规律）与全量行情/近 5 日 K 线/筹码/MACD/竞价/真假龙虎榜/开盘啦题材资金流/精准异动安全距离注入 Prompt；所有深度研判必须输出 **① 明确立场（做 / 观望 / 回避）② 量化锚定触发价位 ③ 失效证伪条件 ④ 反方唱空/风险理由**。
2. **禁止“先拼模板再润色”**：废除 `daily-review`、`diffusion-ai-deepdive`、`strategy-evolution`、`intel_funnel` 将确定性模板文案喂给 LLM 做同义改写的做法，全部改为**结构化事实包 → LLM 直接推理输出结构化 JSON + 研判要点**。
3. **补全裸奔上下文**：修复 `run_sentinel_brief` 零行情上下文调用；修复 `kol/review_service.py` 仅传 6 个标量字段问题。

### 5.3 双轨 AI 底座合一与 Known Bugs 清扫

- **看盘右栏副驾驶与 `/agent` 作战室合一**：将 `services/agent_service.py`（`/api/v1/agents/*`）全面收口至 `domains/trading_agent` 统一参谋底座，强制经过 Layer-1 硬风控闸门并共享决策账本与情景记忆；
- **补齐多轮对话记忆与全量工具**：修复 `runtime.py` 与 `agent_service.py` 只写库不读取历史消息的单轮失忆问题（读取同 `session_id` 最近 N 轮有效对话）；在 `tool_registry.py` 补全 `get_auction_snapshot`（对接 `daily_auc`/`daily_auc_fd`/`theme_auc_kp`）、`get_stock_full_dossier` 补齐 MACD/筹码/近 5 日量价/真实题材资金流/真假游资席位与精准异动空间。
- **已知工程 Bug 一并清扫**：
  1. 修复 `panoramic/ai_track_factory.py` 无环境变量时 `None.get_secret_value()` 崩溃，改为统一走 `_resolve_llm_effective(settings, db)`；
  2. 为 `routes/deduction.py` 的 `/review/diffusion-ai-deepdive` 与 `/review/panoramic-tracks/generate` 补齐 `enforce_copilot_quota` 配额校验；
  3. 全仓 `_resolve_llm_effective(settings, db)` 统一显式传入 `db`，保障后台修改密钥后多副本/Worker 热生效；
  4. 修复 `trading_agent/funnel_engine.py` 保留 LLM 真实产出并在解析失败时诚实降级引擎标签；
  5. 修复 `domains/copilot/us_copilot_service.py`：传入已算出的 `total_net_gex`/`recent_flow_30m`，为 `strategy-draft` 补齐行权价/权利金/买卖价差/IV/Delta/OI 明细，并将 `_FORBIDDEN_WORDS` 从子串匹配改为词边界正则匹配（避免 `"api"` 误杀 `"capital"`/`"rapid"`）。

---

## 6. 三期串联实施路线图与验收门禁

| 阶段 | 核心交付范围 | 关键验收门禁 |
| :--- | :--- | :--- |
| **Phase 1 · 数据底座与风控评分收口** | `quant-worker` 120 交易日宽表采集（统一 `emoindic_daily`、补 `ub` 炸板、`valuation`、`daily_auction`、`theme_daily_flow`、`theme_kpl_members`）；清除 `baseline_seed`/假量比/假净买额；修复 PG+DuckDB 跨库 SQL 与 Redis 迁移；修复盘后龙虎榜真假游资识别与剪报租户隔离；落地 `UnifiedSelectionEngine`（Layer 1/2/3）收口 4 套选股/评级入口；Alembic `0008` 建表 | 4 套情绪口径彻底合一；同股在研究池/选股器/作战室风控评级零冲突；无 PG/DuckDB 跨库 JOIN；`ruff` & `pytest` 全绿 |
| **Phase 2 · 09:25 竞价体系与验真闭环** | 接入 `theme_auc_kp`/`daily_auc_fd`/`auc_kp`/`auc_kp_down`；Worker `09:20:05`+`09:25:15` 双帧抓取、板块强度 v3（含小样本分层与身位折算）、4 竞价战法出票与 WS 推送；上线 `dual_score`（8 维画像 + 120 日冷启动案例库 + 异构双通道 3 采样中位数 + 15:35 T+0/T+1 核销校准）；`/screener` 竞价主板块与 `/` 左栏联动；4 竞价战法入策略赛马，降级并警示 `first_board_pullback` | 历史回放零未来函数；`09:25:15` 至推送全链路 `< 45s`；前后端 `typecheck/lint/test/build` 与 `pytest` 全绿 |
| **Phase 3 · AI 底座合一与去套话重构** | 右栏副驾驶与 `/agent` 作战室合一；补齐多轮记忆与竞价/筹码/题材/游资工具；注入 `distilled_playbooks.yaml` 硬核双视角结构化 Prompt；摘除 6 处伪 AI 标签；升级盘后真错题归因与策略归因审查；清扫 `ai_track_factory`、配额校验、`funnel_engine` 与 `us_copilot_service` 已知 Bug | 离线 Golden Eval 覆盖异动/退潮/一致陷阱/双视角输出/无 Key 降级全绿；Prompt 变更产出 Before/After 实测对比；全仓无泄漏与术语红线达标 |
