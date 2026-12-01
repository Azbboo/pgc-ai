# PGC-AI · 实时看盘、题材异动监控与股票 AI 副驾驶平台

PGC-AI 面向 A 股主线趋势与超短连板交易者，提供「实盘看盘三栏工作台、全市场 5,600+ A 股秒搜与多周期 K 线、题材异动雷达、6 策略赛马与自进化复盘、游资龙虎榜与情绪周期推演」一体化终端。

> 已完成**商业化多用户架构演进（Phase 0 → Phase 4）**全阶段重构，详细架构决策见 [docs/adr/001-commercial-architecture.md](docs/adr/001-commercial-architecture.md)。

## 仓库结构

- `apps/web`：Next.js 15 App Router（持久化 44px 顶栏多路由 `/`、`/screener`、`/theme`、`/echelon`、`/review`）+ React 19 + TanStack Query + 切片化 Zustand 前端工作台
- `packages/api-contract`：由 FastAPI 代码自动导出的 OpenAPI 3.1 权威契约与 TypeScript 类型定义
- `services/quant-api`：Python 3.11+ + FastAPI + Pydantic v2 垂直领域量化与业务接口服务（支持 PostgreSQL + Alembic OLTP、Redis 缓存/Single-Flight/限流/PubSub 与 DuckDB 只读 OLAP 双层架构）
- `services/quant-worker`：独立后台行情采集、情报同步、策略验真与规则评估 Worker（通过 Redis Pub/Sub 扇出至无状态 API 副本）
- `research/`：与线上服务彻底隔离的离线因子解剖、消融实验与回测流水线
- `sql/schema.sql`：DuckDB 只读 OLAP 及本地开发基线 DDL；商业化 PostgreSQL OLTP 迁移位于 `services/quant-api/migrations/`（Alembic 管理）
- `docs/`：现行架构索引、ADR 决策记录与历史归档（`docs/archive/`）

## 环境要求

- **Node.js**：`24.x`（参见 `.nvmrc`）与 `pnpm@11.7.0`
- **Python**：`>= 3.11` 与 `uv`

## 本地开发

1. 复制环境变量模板并按需填写密钥（**严禁将 `.env` 提交至 Git**）：

```bash
cp .env.example services/quant-api/.env
```

2. 启动后端接口服务（默认端口 `8000`）：

```bash
pnpm dev:api
```

3. 启动前端开发服务器（默认端口 `3000`）：

```bash
pnpm dev:web
```

4. 使用 Docker Compose 启动完整容器栈：

```bash
docker compose up --build
```

## 安全与权限模型（Phase 0 ~ Phase 3 生效）

- **HttpOnly Cookie + 轮换 Refresh Token**：登录/注册下发 `HttpOnly` Cookie（`pgc_access_token` / `pgc_refresh_token`），支持 `POST /api/v1/auth/refresh` 令牌轮换与 `POST /api/v1/auth/logout` 撤销吊销；前端 `localStorage` 与 WebSocket URL 均不暴露 JWT。
- **访客只读隔离与平台 AI 配额**：未登录访客仅可浏览公开行情、榜单与复盘视图，禁止写入或读取任何共享演示账号数据；AI 诊股/哨兵/复盘按访客 IP 与登录用户小时配额限流（超限返回 `429` + `Retry-After`）。
- **平台管理 RBAC**：全市场同步、策略进化/采纳/回滚、系统重置与平台大模型配置接口强制 `admin` 角色鉴权（通过环境变量 `ADMIN_BOOTSTRAP_USERNAME` / `ADMIN_BOOTSTRAP_PASSWORD` 初始化管理员）。
- **生产密钥强校验**：当 `PGC_ENV=production` 或 `staging` 时，服务启动前强制校验 `JWT_SECRET_KEY` 为非默认值且长度 `>= 32`。
- **行情真实性红线**：WebSocket 通过 Redis Pub/Sub 扇出真实快照与盯盘触发事件，严禁盘中伪造正弦波动或用假价格触发盯盘规则。

## 质量校验命令

```bash
# 后端代码检查与测试
pnpm test:api

# 前端类型检查、Lint、测试与生产构建
pnpm typecheck
pnpm lint
pnpm test:web
pnpm build
```
