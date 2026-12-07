# ADR-003 · PGC-AI 用户运营管理后台、审计日志与会员权益体系目标架构决策

- **状态**：已批准（2026-12-01）
- **前置依赖**：[ADR-001 · 商业化多用户目标架构](001-commercial-architecture.md)（Phase 0 → Phase 4 已完成）
- **协同演进**：[ADR-002 · 多市场演进与美股期权工作台](002-us-market-options-architecture.md)（共享 `admin` RBAC、美股核心池运维入口与会员权益功能开关）
- **适用范围**：`apps/web`、`services/quant-api`、`services/quant-worker`、`packages/api-contract`、`sql/schema.sql`

---

## 1. 背景与建设目标

PGC-AI 已具备基础多用户登录认证（Argon2 哈希、HttpOnly Cookie + Rotating Refresh Token、`trader` / `admin` 双角色与 Redis 小时级 LLM 配额），但面向「小圈子内测 → 公网商业化运营」阶段仍存在明显缺口：

1. **缺乏用户可视化运营台**：管理员无法查看用户实时在线/活跃情况（DAU/WAU/MAU）、设备登录明细、失败尝试或执行软禁用、踢下线、重置临时密码等生命周期管控；
2. **缺乏结构化审计与成本追踪**：缺少用户核心操作日志、管理员敏感变更 Diff 审计及按用户维度的 AI 副驾驶消耗监控；
3. **会员商业化底座缺失**：当前 LLM 限流为全局固定值，尚未建立分档会员套餐、动态权益矩阵、变更台账与兑换码/卡密自助激活机制；
4. **前后端职责存在错位**：当前右上角 `SettingsModal` 向普通用户暴露了「同步全市场股票」「刷新近 20 日行情」「全局大模型配置」等平台运维入口（普通用户触发 403 且违背终端零工程词红线），亟需将平台运维彻底收口至管理员后台。

本决策确立 **「独立管理员后台 `/admin` + 轻量用户个人中心 `/account` + 分层审计日志 + 数据驱动三档会员与卡密底座」** 的完整目标架构。

---

## 2. 八项核心架构与产品决策

### 决策 1：双端分离定位与平台运维彻底收口
- **独立管理员后台（`/admin`）**：
  - 仅对 `role == 'admin'` 用户在顶栏头像菜单中呈现「管理后台」入口；前端在 `/admin` 独立 Layout 中执行角色守卫（非管理员访问拦截跳回 `/`），后端所有 `/api/v1/admin/*` 接口强制挂载 `Depends(require_admin)`；
  - 采用独立侧边栏后台布局，不渲染交易行情指数条与实时盯盘 WebSocket，视觉延用站内暗色/磨砂设计语言与金融等宽数字，顶栏保留一键「返回看盘终端」。
- **轻量用户个人中心（`/account`）**：
  - 面向已登录普通交易者提供四栏自助能力：**「会员与兑换码」**、**「额度与用量」**、**「账号安全与登录设备」**（改密、编辑昵称/可选联系方式、查看活跃设备并单端踢下线）、**「站内通知」**；
  - 严禁出现 `DuckDB`、`Redis`、`JWT`、`API`、`JSON`、`WebSocket` 等研发技术词汇。
- **彻底收口现有 `SettingsModal`**：
  - 原 `SettingsModal` 内的「同步全市场 5000+ 股票」「刷新近 20 日行情」「全局 AI 大模型配置」全部迁入 `/admin/ops`；
  - 用户侧原设置弹窗收敛为纯粹的**看盘偏好设置**（红涨绿跌/绿涨红跌配色方案、光学暗房/极简磨砂视觉皮肤、快捷键引导等）。

---

### 决策 2：注册准入可控开关、账号软管控与毫秒级失效闭环
- **动态注册准入模式**：通过 `platform_settings` 配置 `registration_mode`，支持管理员在 `/admin/ops` 随时切换三种模式：
  - `open`：开放公开注册；
  - `invite_only`：需填写有效注册邀请码方可完成注册（适配小圈子内测与定向拉新）；
  - `closed`：关闭公开注册，仅允许管理员在 `/admin/users` 手动开户。
  - 前端 `/register` 读取公开只读接口 `GET /api/v1/auth/public-config`，动态呈现邀请码输入框或暂停注册提示。
- **用户表轻量扩展与角色边界**：
  - `users` 表新增可选 `email`、`phone`（非必填、暂不强制验证，便于后台检索与后续通知/找回密码）、`status`（`active` | `disabled`）、`disabled_reason`、`disabled_at`、`token_version`（整数，默认 `1`）、`must_change_password`（布尔，管理员重置临时密码后置为 `true`）、`last_active_at`、`admin_note`；
  - 角色现阶段保持 **`trader` / `admin` 两级**（`role` 字段保留 `VARCHAR(16)`，未来团队扩张可无痛新增 `operator` 运营角色）。
- **标准软管控与即时踢下线机制**：
  - 支持管理员手动开户、软禁用/解禁（记录原因）、强制注销全部或单台设备会话、重置一次性临时密码、修改角色/会员/临时配额与备注；**不提供物理硬删除**，确保审计日志与历史交易账本引用完整。
  - **毫秒级会话失效**：
    - 收紧 `access_token` 默认有效期（建议由 7 天调整为 `60` 分钟，前端继续依托 HttpOnly Refresh Token 静默续期），JWT Claims 增加 `ver`（`token_version`）与 `sid`（`session_id`）；
    - `get_optional_user` 校验账号 `status == 'active'`、`token.ver == user.token_version` 且 `sid` 未在 Redis 吊销黑名单中（通过 `pgc:user:auth:{user_id}` 短期缓存 + 变更时即时删除缓存，兼顾性能与即时性）；
    - 执行禁用账号、全端踢下线或重置密码时，同步递增 `token_version`、吊销 `refresh_tokens`、清理认证缓存，并经 Redis Pub/Sub `pgc:control:events` 广播 `force_logout`，触发活跃 WebSocket 连接立即断开。
- **登录防爆破基础防护**：在 `/api/v1/auth/login` 接入 Redis 滑动窗口限流（按 `IP + username` 计数，连续失败触发短时冷却并返回清晰提示）。

---

### 决策 3：全维度活跃度、实时在线态与设备会话追踪
- **实时在线与多周期活跃指标**：
  - 借助既有 `RedisRuntime`（含本地内存降级）维护在线集合 `pgc:presence:online`（有序集合 / 过期映射，记录 `user_id -> last_seen_ts`）；
  - 已登录用户的 WebSocket 心跳与普通 API 请求（按 `60s` 节流）刷新在线态，同时按 `5 分钟` 节流异步/轻量写回 `users.last_active_at`；
  - 统计口径统一为：**实时在线**（5 分钟内有活跃心跳或持有活跃 WS）、**DAU**（当日活跃）、**WAU**（近 7 日活跃）、**MAU**（近 30 日活跃）、**沉睡用户**（超 14/30 日未活跃）。
- **设备会话明细与按端踢下线**：
  - 扩展 `refresh_tokens` 承载会话元数据：`session_id`、`ip_address`、`user_agent`、`device_label`（如 `macOS · Chrome`）、`last_seen_at`、`revoke_reason`；
  - 轮换 Refresh Token 时沿用同一 `session_id` 并更新 `last_seen_at`，使用户与管理员能清晰区分每台登录设备，并支持按 `session_id` 单端精准踢下线（写入 `pgc:revoked_sid:{sid}`，TTL 覆盖剩余 Access Token 生命周期）。
- **登录历史流水（`login_events`）**：完整记录每次登录成功与失败（`SUCCESS`、`BAD_PASSWORD`、`ACCOUNT_DISABLED`、`RATE_LIMITED`、IP、设备摘要与时间），支撑异常登录排查。

---

### 决策 4：分层结构化操作与审计日志
建立统一 `audit_logs` 表与 `write_audit_log(...)` 服务封装，聚焦三类高价值事件，**严禁将高频行情/K 线 GET 轮询写入审计表**：

| 日志分类 (`category`) | 覆盖动作示例 (`action`) | 核心记录字段 |
| :--- | :--- | :--- |
| **`auth`**（认证与安全） | `register`、`login_success`、`login_failed`、`logout`、`password_change`、`session_revoked` | `actor_user_id`、`ip_address`、`device_label`、`outcome`、`detail_json` |
| **`user_action`**（用户核心写操作） | `ai_diagnose`、`ai_sentinel`、`ai_daily_review`、`ai_quota_exceeded`、`watchlist_add/remove`、`monitor_rule_create/toggle/delete`、`research_pool_update`、`clip_create`、`risk_book_save`、`us_strategy_save`、`code_redeem` | `actor_user_id`、`resource_type`、`resource_id`、`outcome`、`latency_ms`、`detail_json` |
| **`admin_action`**（管理员敏感审计） | `user_create`、`user_disable/enable`、`user_force_logout`、`user_reset_password`、`role_change`、`membership_grant/revoke`、`quota_override`、`plan_update`、`code_batch_create/void`、`announcement_publish`、`system_config_update`、`llm_config_update`、`market_sync_trigger`、`strategy_proposal_action`、`strategy_rollback` | `actor_user_id`、`target_user_id`、`resource_type`、`resource_id`、`before_json`、`after_json`（前后 Diff 摘要） |

- **严格脱敏铁律**：写入管道内置字段过滤器，强制剔除/掩码 `password`、`password_hash`、`api_key`、`token`、`cookie`、`secret` 等敏感字段；
- **检索、导出与留存**：支持按分类、动作、操作人/目标用户、结果状态、时间范围与关键字筛选及 CSV 导出；`user_action` 默认按 90~180 天可配置窗口归档/清理，`admin_action` 长期留存。

---

### 决策 5：会员制底座、三档权益矩阵与兑换码闭环
本期落地完整的会员商业化底座与兑换码自助激活（**暂不接入第三方在线支付网关**，通过预留订单字段确保后续零重构接入微信/支付宝/Stripe）：

1. **三档默认阶梯与数据驱动权益矩阵（`membership_plans`）**：
   - 所有限额与功能开关均持久化在数据库并支持管理员在 `/admin/membership` 在线微调，避免在业务代码中硬编码死配额：

   | 套餐编码 (`plan_code`) | 显示名称 | AI 副驾驶额度（小时 / 日） | 盯盘规则上限 | 自选股上限 | 研选池 / 剪报月配额 | 功能开关 (`features_json`) |
   | :--- | :--- | :---: | :---: | :---: | :---: | :--- |
   | **`free`** | 免费版 | 15 / 60 | 5 条 | 30 只 | 20 / 30 | A 股基础看盘、公开复盘 |
   | **`pro`** | 专业版 | 60 / 300 | 30 条 | 200 只 | 100 / 200 | 含高阶选股、美股期权基础工作台 |
   | **`vip`** | 旗舰版 | 200 / 1,200 | 100 条 | 500 只 | 500 / 1,000 | 全市场高阶功能、优先算力、美股全功能 |

   > 注：`admin` 角色默认免受普通套餐上限阻断；管理员可对任意单个用户写入 `user_quota_overrides`（如临时提升某用户 AI 额度或解锁测试功能，支持设置过期时间）。

2. **统一权益裁决引擎（`EntitlementService`）**：
   - 新增 `app/domains/membership/entitlement.py`，汇总「当前有效 `user_memberships`（到期自动回落 `free`）+ `membership_plans` + 未过期 `user_quota_overrides`」，以 `pgc:entitlement:{user_id}` 缓存于 Redis（变更即时失效）；
   - 替换现有 `domains/copilot/service.py` 中的硬编码 `llm_quota_per_hour_user`，统一改为小时 + 日双维度动态额度拦截；同时在 `watchlist`、`monitor`、`intel/clips` 及未来 `/api/v1/us/*` 路由接入统一配额与特性门禁。
3. **到期降级软限流兜底（绝不删数据）**：
   - 当用户会员到期回落至 `free` 且存量数据超限时（如已有 20 条盯盘规则或 80 只自选股），**绝不自动删除任何用户资产**；
   - 超限存量保留完整查看与手动删除能力，仅禁止新增；对于超额盯盘规则，评估引擎按创建时间仅激活前 `max_monitor_rules` 条有效规则，其余标记为「超额暂停」并提示续费或精简。
4. **兑换码/卡密与不可变变动台账**：
   - `redemption_codes` 统一管理两类码：`INVITE`（注册邀请码，支持设置最大核销次数与有效期）与 `MEMBERSHIP`（会员激活码：绑定 `plan_code` 与 `duration_days`，支持批次生成、列表筛选导出、作废与事务防并发重放）；
   - 会员在 `/account` 输入卡密自助核销：若当前为同级生效会员则顺延到期时间，若为升级则立即生效并记入 `membership_ledger`；
   - `membership_ledger` 追加记录所有授权、兑换、延期、降级、撤销流水，并预留 `order_id`、`payment_channel`、`amount_cents` 字段供未来支付回调无缝落账。

---

### 决策 6：`/admin` 七大子模块与扩展平台运维架构
为实现「一处后台统一治理」，`/admin` 规划七个清晰的侧边导航子模块：

1. **运营总览（`/admin`）**：实时在线人数、总用户/今日新增、DAU/WAU/MAU 趋势折线图（`chart.js`）、Free/Pro/VIP 会员占比、今日 AI 调用量与 429 限流告警、后台行情与 Worker 健康状态摘要。
2. **用户与会话管理（`/admin/users`）**：支持按用户名/昵称/邮箱、账号状态、会员等级、活跃状态（在线/7日活跃/沉睡）多维筛选；点击用户展开详情抽屉，一站式查看活跃设备并踢下线、近 30 条登录流水、会员授权/延期与临时配额覆盖、近期操作日志、重置临时密码、软禁用及管理员备注。
3. **会员套餐与卡密中心（`/admin/membership`）**：编辑 Free/Pro/VIP 权益矩阵与配额参数；查询会员变动台账；批量生成、查看核销记录与一键作废「注册邀请码」及「会员激活卡密」。
4. **操作与审计日志（`/admin/logs`）**：按 `auth` / `user_action` / `admin_action` 分类、动作、用户、结果状态与时间区间筛选；管理员审计条目支持展开 `Before / After` JSON Diff 对比；支持筛选结果导出 CSV。
5. **AI 用量与成本监控（`/admin/ai-usage`）**：按日统计调用总量、各副驾驶角色（诊股/哨兵/复盘/期权）占比、内置规则引擎 vs 外部大模型占比、429 限流趋势及用户消耗 Top 排行，快速定位异常高频消耗账号。
6. **系统公告与站内通知（`/admin/announcements`）**：支持新建、定时发布与下线两类通知——「顶栏维护/重要横幅」与「站内消息列表」；支持定向推送至全员或指定会员等级（如仅 Pro/VIP 或即将到期用户）；用户侧提供已读状态同步与会员临期提醒。
7. **平台数据、策略与系统运维（`/admin/ops`）**：
   - 收口原 `SettingsModal` 全部运维项：实盘行情源连接状态、全市场股票目录同步、近 20 日行情刷新、`sync_job_runs` 任务历史与数据表计数；
   - 全局大模型接入配置（Base URL / Model / API Key 仅服务端保存且绝不回显明文）；
   - 平台准入开关（`open` / `invite_only` / `closed`）；
   - **策略自进化治理入口**：复用现有 `/api/v1/strategy/evolution/*` 与 `/api/v1/strategy/versions/*/rollback` 管理员接口，在后台集中展示待审批提案、触发进化评估及执行采纳/影子/回滚；
   - **ADR-002 挂载预留**：预留「美股核心精锐池（`us_universe_symbols`）」管理 Tab，待 ADR-002 Phase U1 落地后直接挂载。

---

### 决策 7：OLTP 数据模型演进、双层存储兼容与 Redis 键规范
严格延续 ADR-001 双层存储架构：全部新增/扩展表均属于多用户 OLTP 事务层，需同步维护 **PostgreSQL Alembic 迁移**、**`sql/schema.sql`（本地 DuckDB 与离线 pytest 零配置兼容）** 以及 **`app/infra/oltp_store.py` 中的 `OLTP_TABLES` 与 `_OLTP_CONFLICT_KEYS`**。

#### 7.1 核心 OLTP 表结构清单

| 表名 | 变更类型 | 关键字段与索引摘要 |
| :--- | :---: | :--- |
| **`users`** | 扩展列 | 新增 `email VARCHAR(128)`、`phone VARCHAR(32)`、`status VARCHAR(16) DEFAULT 'active'`、`disabled_reason VARCHAR(256)`、`disabled_at TIMESTAMP`、`token_version INTEGER DEFAULT 1`、`must_change_password BOOLEAN DEFAULT FALSE`、`last_active_at TIMESTAMP`、`admin_note VARCHAR(512)`；建索引 `ix_users_status`、`ix_users_last_active_at` |
| **`refresh_tokens`** | 扩展列 | 新增 `session_id VARCHAR(36)`、`ip_address VARCHAR(64)`、`user_agent VARCHAR(256)`、`device_label VARCHAR(96)`、`last_seen_at TIMESTAMP`、`revoke_reason VARCHAR(64)`；建索引 `ix_refresh_tokens_session_id` |
| **`login_events`** | 新增 | `event_id` (PK)、`user_id`、`username`、`outcome`、`failure_reason`、`ip_address`、`device_label`、`user_agent`、`created_at`；索引 `(user_id, created_at)`、`(created_at)` |
| **`audit_logs`** | 新增 | `log_id` (PK)、`category` (`auth`/`user_action`/`admin_action`)、`action`、`actor_user_id`、`actor_username`、`target_user_id`、`resource_type`、`resource_id`、`outcome` (`SUCCESS`/`FAILED`/`DENIED`/`RATE_LIMITED`)、`ip_address`、`latency_ms`、`detail_json`、`before_json`、`after_json`、`created_at`；索引 `(category, created_at)`、`(actor_user_id, created_at)`、`(target_user_id, created_at)` |
| **`membership_plans`** | 新增 | `plan_code` (PK: `free`/`pro`/`vip`)、`name`、`tier_rank`、`description`、`quotas_json`、`features_json`、`enabled`、`updated_at` |
| **`user_memberships`** | 新增 | `user_id` (PK)、`plan_code`、`status` (`ACTIVE`/`EXPIRED`/`REVOKED`)、`starts_at`、`expires_at`（`NULL` 表示永久/免费默认）、`source` (`DEFAULT`/`ADMIN_GRANT`/`CODE_REDEEM`/`PAYMENT`)、`updated_at` |
| **`membership_ledger`** | 新增 | `ledger_id` (PK)、`user_id`、`action`、`from_plan`、`to_plan`、`delta_days`、`expires_after`、`source`、`ref_code_id`、`order_id`（支付预留）、`payment_channel`（支付预留）、`operator_user_id`、`note`、`created_at`；索引 `(user_id, created_at)` |
| **`redemption_codes`** | 新增 | `code_id` (PK)、`code_hash` (UNIQUE) / `code_prefix`（或可展示脱敏码 `code_display`）、`code_type` (`INVITE`/`MEMBERSHIP`)、`batch_no`、`plan_code`、`duration_days`、`max_uses`、`used_count`、`status` (`ACTIVE`/`USED`/`EXPIRED`/`VOID`)、`expires_at`、`created_by`、`note`、`created_at` |
| **`user_quota_overrides`** | 新增 | `override_id` (PK)、`user_id`、`quota_key`、`override_value_json`、`expires_at`、`reason`、`operator_user_id`、`created_at`；索引 `(user_id, quota_key)` |
| **`announcements`** | 新增 | `announcement_id` (PK)、`title`、`content`、`kind` (`BANNER`/`INBOX`)、`severity` (`INFO`/`WARN`/`IMPORTANT`)、`target_plans_json`（空数组表示全员）、`status` (`DRAFT`/`PUBLISHED`/`ARCHIVED`)、`starts_at`、`ends_at`、`created_by`、`created_at`、`updated_at` |
| **`announcement_reads`** | 新增 | `(user_id, announcement_id)` (复合 PK)、`read_at` |
| **`platform_settings`** | 新增 | `setting_key` (PK，如 `registration_mode`、`audit_retention_days`)、`value_json`、`updated_by`、`updated_at` |
| **`ai_usage_events`** | 新增 | `usage_id` (PK)、`user_id`、`agent_role`、`symbol`、`engine_mode`、`model_name`、`status` (`OK`/`RATE_LIMITED`/`ERROR`)、`latency_ms`、`created_at`；索引 `(created_at)`、`(user_id, created_at)` |

#### 7.2 Redis 键命名空间与降级约定
全部封装在 `app/infra/redis_client.py` 扩展方法中（`REDIS_URL` 未配置时自动降级为进程内线程安全结构）：

- `pgc:presence:online`：在线用户集合（score = Unix 时间戳，定期裁剪过期成员）；
- `pgc:user:auth:{user_id}`：用户 `status` + `token_version` + `role` 短缓存（TTL 60s，管控变更即时删除）；
- `pgc:revoked_sid:{session_id}`：单端踢下线吊销标记（TTL = `jwt_expire_minutes * 60`）；
- `pgc:entitlement:{user_id}`：合并后的生效会员与配额矩阵缓存（TTL 60s，会员/套餐/覆盖变更即时删除）；
- `pgc:quota:llm:hour:{user_id}` & `pgc:quota:llm:day:{user_id}`：小时/日双维度 AI 额度计数；
- `pgc:ratelimit:login:{ip}:{username}`：登录失败防爆破滑动窗口计数；
- `pgc:control:events`：Pub/Sub 控制频道，广播 `{"type": "force_logout", "user_id": "...", "session_id": "..."}` 供 WebSocket 网关即时断链。

---

### 决策 8：后端垂直分包、API 契约与单文件体量红线
严格遵循单文件 `< 500` 行与路由层零裸 SQL 约束：

- **后端垂直领域划分（`services/quant-api/app/domains/`）**：
  - `domains/audit/`：`logger.py`（脱敏审计写入与查询/导出）、`presence.py`（Redis 在线态与节流活跃时间维护）；
  - `domains/membership/`：`plans_service.py`（套餐与权益配置）、`entitlement.py`（统一配额与特性裁决）、`codes_service.py`（邀请码/卡密批量生成、事务核销与作废）；
  - `domains/announcements/`：`service.py`（公告发布、按会员等级定向查询与已读同步）；
  - `domains/admin/`：拆分为 `overview_service.py`、`users_service.py`、`ai_usage_service.py`、`ops_service.py`、`service.py`；
- **核心新增 API 路由组**（强 Pydantic 响应模型并同步导出 `packages/api-contract`）：
  - 公开/用户侧：
    - `GET /api/v1/auth/public-config`（注册模式等公开配置）
    - `GET /api/v1/account/profile`、`PATCH /api/v1/account/profile`、`POST /api/v1/account/password`
    - `GET /api/v1/account/sessions`、`DELETE /api/v1/account/sessions/{session_id}`
    - `GET /api/v1/account/membership`（含当前套餐、到期时间、今日/本小时额度与存量占用）、`POST /api/v1/account/redeem`
    - `GET /api/v1/announcements/active`、`POST /api/v1/announcements/{id}/read`
  - 管理员侧（全部强制 `require_admin`）：
    - `GET /api/v1/admin/overview`（在线/DAU/WAU/MAU/会员分布/AI 用量/系统健康）
    - `GET /api/v1/admin/users`、`POST /api/v1/admin/users`、`GET /api/v1/admin/users/{user_id}`、`PATCH /api/v1/admin/users/{user_id}`、`POST /api/v1/admin/users/{user_id}/status`、`POST /api/v1/admin/users/{user_id}/force-logout`、`DELETE /api/v1/admin/users/{user_id}/sessions/{session_id}`、`POST /api/v1/admin/users/{user_id}/reset-password`
    - `GET /api/v1/admin/plans`、`PUT /api/v1/admin/plans/{plan_code}`、`POST /api/v1/admin/users/{user_id}/membership`、`PUT /api/v1/admin/users/{user_id}/quota-overrides`、`GET /api/v1/admin/membership/ledger`
    - `GET /api/v1/admin/codes`、`POST /api/v1/admin/codes/batch`、`POST /api/v1/admin/codes/{code_id}/void`
    - `GET /api/v1/admin/logs`、`GET /api/v1/admin/logs/export`
    - `GET /api/v1/admin/ai-usage`
    - `GET /api/v1/admin/announcements`、`POST /api/v1/admin/announcements`、`PATCH /api/v1/admin/announcements/{id}`、`DELETE /api/v1/admin/announcements/{id}`
    - `GET /api/v1/admin/settings`、`PUT /api/v1/admin/settings`

---

## 3. 分阶段实施路线图

| 阶段 | 目标与核心交付物 | 关键验收门禁 |
| :--- | :--- | :--- |
| **Phase A1 · 安全会话底座、在线态与审计骨架** | Alembic 迁移与 `sql/schema.sql`、`OLTP_TABLES` 同步；`users`/`refresh_tokens` 扩展与 `login_events`/`audit_logs`/`platform_settings` 落表；`token_version`/`sid` 即时封禁踢下线 + WS `force_logout`；Redis 在线心跳与 `last_active_at` 节流落盘；登录防爆破与 `open`/`invite_only`/`closed` 注册开关；脱敏审计日志写入器接入认证与核心写接口 | 禁用/踢下线毫秒级生效（HTTP 401 + WS 断连）；登录失败流水与脱敏审计零密钥泄露；`alembic upgrade/downgrade` 幂等；`ruff` + `pytest` 全绿 |
| **Phase A2 · 会员权益底座、卡密闭环与用户个人中心 `/account`** | `membership_plans`（Free/Pro/VIP 种子）、`user_memberships`、`membership_ledger`、`redemption_codes`、`user_quota_overrides`；`EntitlementService` 接管 AI 副驾驶/自选/盯盘规则/剪报限额及到期软降级兜底；前端 `/account` 四栏上线（会员与兑换码、额度用量、登录设备踢下线与改密、站内通知）；原 `SettingsModal` 彻底收口为纯看盘偏好 | 卡密并发核销防重放测试通过；会员到期回落 Free 不删存量且暂停超额规则；普通用户端零 403 与零研发术语；`pnpm typecheck && lint && test && build` 全绿 |
| **Phase A3 · 管理员后台 `/admin` 核心运营台** | `/admin` 独立布局与 RBAC 守卫；运营总览（在线/DAU/WAU/MAU 趋势与会员占比）；用户列表与详情抽屉（开户/禁用/按设备踢下线/重置临时密码/授权会员/临时配额/备注）；会员套餐在线编辑与邀请码/卡密批量生成作废；分层操作与审计日志（支持 Diff 展开与 CSV 导出） | 非 admin 访问 `/admin` 与 `/api/v1/admin/*` 严密拦截；所有管理员写操作均产生含 Before/After 的 `admin_action` 审计记录；端到端联调通过 |
| **Phase A4 · 平台运维收口、AI 成本看板、公告与策略治理** | `/admin/ops` 收口行情同步、`sync_job_runs`、全局 LLM 配置、注册模式开关与美股精锐池挂载位；`/admin/ai-usage` 接入 `ai_usage_events` 聚合日趋势、用户消耗 Top 榜与 429 告警；`/admin/announcements` 公告发布与终端顶栏横幅/个人中心通知联动；策略自进化集中审批与回滚入口；全量安全与权限回归测试 | 顶栏横幅按会员等级定向显示与关闭已读闭环；原 `SettingsModal` 无残留运维按钮；前后端全套自检与权限回归门禁全绿 |
