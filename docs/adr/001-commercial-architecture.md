# ADR-001 · PGC-AI 面向公网商业化多用户的目标架构决策

- **状态**：已批准（2026-12-01）
- **适用范围**：`apps/web`、`services/quant-api`、未来 `services/quant-worker`、`packages/api-contract`、`research/`

## 背景

PGC-AI 经 v1→v7 连续迭代已完成看盘工作台、题材雷达、6 策略赛马与自进化、龙虎榜与游资复盘完整业务闭环，但当前形态仍带有单人本机原型特征（嵌入式单文件 DuckDB + `RLock`、API 进程内 3 个后台线程、部分写接口免鉴权/缺 RBAC、23 处同步实例化 `MeoZAdapter`、前端单页零代码分割、在线代码与 652MB 离线研究混放）。为面向公网多用户商业化运营，确立如下目标架构。

## 架构决策

1. **存储与并发读写分层**：
   - **PostgreSQL + Alembic** 承接多用户 OLTP 事务数据（用户、自选、盯盘规则、仓位账本、研选池、剪报、策略版本与提案）；
   - **Redis** 承接实时行情热缓存、Single-Flight 分布式锁、限流配额与 WebSocket Pub/Sub 扇出；
   - **DuckDB / Parquet** 退回只读分析层，专职全市场快照、历史 K 线与量化回测；
   - 后台采集与定时进化任务剥离为独立无状态/单活 **`services/quant-worker`**。
2. **安全、多租户与大模型托管**：
   - 访客仅允许只读公开行情与复盘榜单，彻底移除 `user-demo-trader` 匿名写入与读泄露；
   - 系统维护、全市场刷新、策略进化与回滚、平台大模型配置严格校验 `admin` RBAC；
   - 大模型由平台统一托管并按用户配额限流；Phase 3 将令牌升级为 HttpOnly Cookie + Refresh Token。
3. **行情真实性与防击穿**：
   - 彻底禁止盘中 WebSocket 正弦波假行情及假告警触发；
   - `quant-worker` 负责 `O(1)` 中心化行情与异动采集，长尾个股历史 K 线采用 Redis Single-Flight 合并回源。
4. **应用架构与契约单点事实源**：
   - 后端演进为按业务领域垂直分包（`domains/`），路由层零裸 SQL，强制 Pydantic 强类型响应并导出 OpenAPI 自动生成 `packages/api-contract` 前端类型；
   - 前端采用 Next.js App Router 共享持久化 Layout + 五大视图真 URL 路由 + `next/dynamic` 懒加载 + TanStack Query + 拆分 Zustand Store。
5. **顶层目录与数据资产隔离**：
   - 离线量化研究迁至顶层独立 `research/`（自带依赖声明与 `.gitignore` 的 `artifacts/`），原始手工样本参数化输入并走对象存储/版本化；
   - 历史 v1/v2 草稿归档至 `docs/archive/`，补齐 `.dockerignore`、锁文件构建、ESLint/Vitest 与 GitHub Actions CI。

## 分阶段路线图

- **Phase 0（当前执行）**：Git 基线、Docker 与 `.dockerignore` 修复、P0 安全/RBAC/假行情止血、清理死组件与僵尸路由、文档归档与 CI 基建。
- **Phase 1**：顶层 `research/`、`packages/api-contract/` 与 `services/quant-worker/` 目录边界重整。
- **Phase 2**：后端垂直领域重构、消除路由 98 处裸 SQL、拆分巨石服务与 OpenAPI 契约自动生成。
- **Phase 3**：PostgreSQL + Alembic + Redis + 只读 DuckDB/Parquet + `quant-worker` 迁移与 HttpOnly Cookie 认证。
- **Phase 4**：前端 App Router 路由化、TanStack Query、Zustand 切片与巨型组件拆分。
