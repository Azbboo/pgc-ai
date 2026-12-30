# PGC-AI · A 股实时看盘、题材异动与股票 AI 副驾驶终端

PGC-AI（`v7.0.0`）面向 A 股主线趋势、盘前竞价与盘后复盘交易者，提供集 **「实盘三栏锁屏看盘、09:25 竞价 V6 矩阵、精兵 6 策略引擎、提前发现主线、盘后 3+1 关注池与大模型联合裁决、原生多协议 AI 副驾驶」** 于一体的多用户商业化投研工作台。

- **接口契约基线**：OpenAPI 3.1 `v7.0.0`（`309` 个路径端点 / `366` 个操作、`617` 个数据模型），权威定义见 [packages/api-contract/openapi.json](packages/api-contract/openapi.json)
- **数据模型基线**：PostgreSQL 16 OLTP（Alembic 单头 [0038_daily_focus_ai_verdicts](services/quant-api/migrations/versions/0038_daily_focus_ai_verdicts.py)，`85` 张表）+ DuckDB 单写者只读快照 OLAP + Redis 7 热缓存与实时广播
- **架构决策索引**：详见 [docs/README.md](docs/README.md)（含 [ADR-001](docs/adr/001-commercial-architecture.md) 至 [ADR-007](docs/adr/007-dual-engine-sector-and-trend-selection.md)）

---

## 核心亮点与能力矩阵

| 能力域 | 现行基线能力 |
| --- | --- |
| **09:25 竞价层 V6 稳健温和红开版** | 默认启用独立旁路 `v6`（`auction-v6.0`），严守零未来函数与 2A 零 DDL 精准 09:25 除权结算；内置 20cm `1.25x` 弹性校准、硬核 DNA 与绝对身位板块归因、`TAIL_AMBUSH` 尾段暴拉警示及独立只读观察区。 |
| **精兵 6 套封板策略阵容** | **4 主战**（`first_board` 首板精选、`r08_weak_to_strong` 主线分歧弱转强、`trend_core_dip_v2` 趋势核心低吸、`consumer_dividend_rotation` 消费红利轮动）+ **2 观察**（`vol_breakout` 放量突破、`inst_vcp_breakout` 机构 VCP 突破）；11 套历史策略零 DDL 软退役。底层配备 250 日因果复权底座、板幅归一化、动态退出、因果截面打分与二维「情绪 × 风格」状态机。 |
| **盘后 3+1 分层关注池与大模型联合裁决** | `17:30 CST` 因果冻结批次发布，内置双链事实绑定校验器（防幻觉与越界引用）、龙虎榜四层席位归因，以及五大阵营（真机构、北向通道、高可信游资、量化·假机构、拉萨散户）复盘简报。 |
| **提前发现主线与个股** | 基于 MeoZ 细粒度 `KPLLIB:` 因果成分池、资金流物理守卫、18 赛道跨市场 ETF 与海外领涨龙头对标，以及盘中温和脉冲扫描，前置捕捉主线启动与潜伏标的。 |
| **K 线专业分析与 AI 副驾驶** | 基于 `lightweight-charts@^4.2.1` 提供单调零重绘因果缠论主副图标注、动态 32 档筹码分布（VPVR）、神奇九转（TD9）与区间测距；内置确定性 8 项交易前风控体检卡、2x 分享海报导出与 Context Pin 钉选；原生支持 OpenAI / Anthropic / Gemini 三协议多模型档案池与 Advisor V2 流式参谋。 |
| **瑞士精密仪视觉与动效底座** | 提供 7 套精选视觉皮肤（旗舰精雕暗房 `midnight`、工业控台 `console`、冰川悬浮 `daylight`，另含 `oled`、`amber`、`paper`、`celadon`），集成 `motion` 精密弹簧滑轨、核心主数字 `@number-flow/react` 机械滚轮与单一顶部时间轨导航。 |

---

## 信息架构与页面路由

前端工作台（`apps/web/src/app`）已收口为 **19 个规范活页 + 6 个旧路径 307 重定向壳**（美股前端页面已退役）：

- **6 大 A 股核心前台工作台**：
  - `/`：实时看盘三栏锁屏工作台（全市场秒搜、多周期 K 线、因果缠论/VPVR/TD9、8 项风控体检卡与副驾驶）
  - `/theme`：板块主线与题材异动雷达（`KPLLIB:` 成分池、18 赛道跨市场对标与盘中脉冲）
  - `/screener`：09:25 竞价 V6 矩阵与精兵 6 策略选股工作台
  - `/agent`：AI 情报作战室（多源情报漏斗、提案审批与流式参谋）
  - `/review`：盘后全景复盘（3+1 关注池、大模型联合裁决、龙虎榜四层归因与五大阵营简报）
  - `/trade`：交易计划、模拟/实盘记录与持仓账本
- **7 个 URL 驱动管理台（`admin` RBAC）**：`/admin`、`/admin/users`、`/admin/data`、`/admin/strategy`、`/admin/ai`、`/admin/content`、`/admin/ops`
- **6 个公共与账户页面**：`/login`、`/register`、`/account`、`/about`、`/privacy`、`/terms`
- **6 个旧路径 307 重定向壳**：`/atlas`、`/echelon`、`/intel`、`/plan`、`/replay`、`/research`

---

## 架构与存储分层

系统采用「无状态 API + 单写者后台 Worker + 三层数据存储」分层架构，默认容器栈由 **5 个核心服务**组成（`postgres`、`redis`、`quant-api`、`quant-worker`、`web`；`quant-worker-us` 默认不启用，仅保留在可选归档配置中）：

```text
                       ┌─────────────────────────────┐
                       │    apps/web (Next.js 15)    │
                       │  19 规范活页 · WS/REST 客户端 │
                       └──────────────┬──────────────┘
                                      │ HTTP / WebSocket
                       ┌──────────────▼──────────────┐
                       │   quant-api (FastAPI, RO)   │
                       │  OpenAPI v7.0.0 · 无状态接口  │
                       └──┬───────────┬───────────┬──┘
                          │           │           │
         ┌────────────────▼──┐  ┌─────▼─────┐  ┌──▼───────────────────┐
         │  PostgreSQL 16    │  │  Redis 7  │  │ DuckDB (只读快照)     │
         │  OLTP · Alembic   │  │ 热缓存/v2  │  │ pgc_ai_20d.duckdb    │
         │  0038 · 85 张表   │  │ 锁/PubSub │  └──────────▲───────────┘
         └────────────────▲──┘  └─────▲─────┘             │ 原子发布快照
                          │           │        ┌──────────┴───────────┐
                          └───────────┴────────┤ quant-worker (单写者) │
                                               │ 行情采集/竞价/策略/复盘 │
                                               └──────────────────────┘
```

- **PostgreSQL 16（OLTP）**：承载多用户账户与会话、RBAC 与审计、策略版本与演化提案、3+1 关注池与 AI 裁决、交易计划/持仓账本等在线事务数据；启动时通过 Alembic 自动升至最新单头 `0038_daily_focus_ai_verdicts`。
- **DuckDB（单写者 OLAP）**：由 `quant-worker` 独占写入工作库（`pgc_worker_20d.duckdb`）并周期性原子发布只读副本（`pgc_ai_20d.duckdb`）供 `quant-api` 查询，避免多进程文件锁争用；基线 DDL 见 [sql/schema.sql](sql/schema.sql)。
- **Redis 7（热缓存、分布式锁与广播）**：承接实时行情热缓存、`v2` 分版竞价定格缓存（`pgc:auction:frozen_matrix:v2:*`）、Single-Flight 防击穿、任务租约、登录与 AI 配额限流，以及 WebSocket 实时事件扇出。

---

## 技术栈与 Monorepo 目录

### 技术栈

- **前端（`apps/web`）**：Next.js 15 App Router、React 19、TypeScript Strict、Tailwind CSS 3.4、Zustand 5、TanStack Query 5、`lightweight-charts@^4.2.1`、`chart.js@^4.4.1`、`d3@^7.9.0`、`motion@^14.14.0`、`@number-flow/react`、Radix UI
- **后端（`services/quant-api` & `services/quant-worker`）**：Python 3.11+、FastAPI、Pydantic v2、SQLAlchemy 2 + Psycopg 3 + Alembic、DuckDB、Redis、Argon2 + PyJWT、Httpx
- **运行环境要求**：Node.js `24.x`（参见 [.nvmrc](.nvmrc)）、`pnpm@11.7.0`、Python `>= 3.11` 与 `uv`

### 仓库结构

- `apps/web`：Next.js 15 前端工作台（19 个规范活页、7 套视觉皮肤、专业 K 线与 AI 副驾驶交互层）
- `services/quant-api`：FastAPI 垂直领域量化与业务接口服务、策略引擎、竞价 V6 引擎、盘后复盘与多协议 AI 编排层；PostgreSQL 迁移位于 `services/quant-api/migrations/`
- `services/quant-worker`：独立后台行情同步、情报抓取、竞价/盘后批次冻结、策略验真与告警规则评估 Worker
- `packages/api-contract`：由 FastAPI 自动导出的 OpenAPI 3.1 契约（[openapi.json](packages/api-contract/openapi.json)）与 TypeScript 类型定义
- `research/`：与线上服务隔离的离线因子研究、消融实验与回测脚本
- `deploy/`：单机公网 Docker Compose + Caddy 自动 HTTPS 生产部署编排与备份/恢复脚本
- `sql/schema.sql`：DuckDB OLAP 及本地开发基线 DDL
- `docs/`：现行架构索引（[docs/README.md](docs/README.md)）、ADR 决策记录（`docs/adr/`）、产品规范（`docs/product/`）与历史归档（`docs/archive/`）

---

## 本地快速启动与开发门禁命令

### 1. 环境准备

复制环境变量模板并按需填写行情与大模型密钥（**严禁将 `.env` 提交至 Git**）：

```bash
cp .env.example services/quant-api/.env
```

环境变量完整说明见 [.env.example](.env.example)。

### 2. 本地开发启动

```bash
# 启动后端接口服务（默认端口 8000）
pnpm dev:api

# 启动独立后台 Worker（可选，单次运行可用 pnpm worker:once）
pnpm worker:dev

# 启动前端开发服务器（默认端口 3000）
pnpm dev:web
```

### 3. Docker Compose 启动默认 5 容器栈

基于 [docker-compose.yml](docker-compose.yml) 启动 `postgres`、`redis`、`quant-api`、`quant-worker`、`web` 完整本地容器栈：

```bash
# 默认端口：API_PORT=8000，WEB_PORT=3000
docker compose up --build

# 如本机 3000 端口被占用，可直接指定 WEB_PORT=3100（CORS_ORIGINS 已原生放行 3000 与 3100）
WEB_PORT=3100 API_PORT=8000 docker compose up --build
```

### 4. 开发质量门禁命令

```bash
# 后端代码检查与测试（Ruff + Pytest）
pnpm test:api

# 后台 Worker 检查与测试
pnpm test:worker

# 校验 OpenAPI 3.1 契约同步（改动接口后可执行 pnpm contract:export）
pnpm contract:check

# 前端类型检查、Lint、单元测试与生产构建
pnpm typecheck
pnpm lint
pnpm test:web
pnpm build
```

---

## 单机云主机公网部署与运维（`deploy/`）

1. **配置主机与密钥**：在装有 Docker Compose v2 的 Linux 主机上，将域名解析到公网地址，仅开放 TCP `80`/`443` 与 UDP `443`。首次部署时在仓库根目录执行 `install -m 600 deploy/.env.prod.example deploy/.env.prod`（模板见 [deploy/.env.prod.example](deploy/.env.prod.example)），填写域名、首个管理员和行情/模型密钥；使用 `openssl rand -hex 32` 分别生成数据库密码、Redis 密码、`JWT_SECRET_KEY` 与 `PGC_CONFIG_ENC_KEY`（请妥善离线备份 `PGC_CONFIG_ENC_KEY`）。
2. **启动并验收**：基于 [deploy/docker-compose.prod.yml](deploy/docker-compose.prod.yml) 执行：
   ```bash
   docker compose -f deploy/docker-compose.prod.yml --env-file deploy/.env.prod up -d --build
   ```
   确认 `https://<你的域名>/api/v1/health` 返回正常且 `/docs` 返回 `404`。首次登录并改密后清空 `ADMIN_BOOTSTRAP_*` 环境变量并重启。生产环境默认仅邀请注册并关闭游客工作台。
3. **备份与恢复**：执行 [deploy/scripts/backup.sh](deploy/scripts/backup.sh) 并按 `deploy/scripts/backup.sh --print-cron` 输出配置定时任务（默认每日主机时间 `03:15` 备份至 `/var/backups/pgc-ai`，保留 14 天，支持 `BACKUP_DIR` 与 `KEEP_DAYS` 覆盖，建议同步异地加密副本）。恢复时在维护窗口运行 [deploy/scripts/restore.sh](deploy/scripts/restore.sh)（需显式传入 `--confirm-restore`），脚本会先校验同名 `.sha256`，再停写恢复 PostgreSQL 并保留 DuckDB 快照。
4. **告警配置**：管理员可通过 `PUT /api/v1/admin/ops/alerts` 配置钉钉、飞书或通用 HTTPS Webhook，并调用 `POST /api/v1/admin/ops/alerts/test` 验证送达后启用。

---

## 工程与数据真实性红线

- **零未来函数与因果时间可见性**：竞价 V6 矩阵、精兵 6 策略回测/打分、250 日复权、因果缠论与 `17:30 CST` 盘后关注池冻结均严格按交易日/时点截断历史事实，严禁引入未来价格、未来归属或事后重绘。
- **行情真实性与防伪造**：WebSocket 仅通过 Redis Pub/Sub 扇出真实快照与告警事件；严禁在盘中实时通道伪造价格波动、假异动大单或以假价格触发盯盘规则；生产环境与已配置实盘数据源时拒绝合成演示数据回退（`AUTO_SEED_FALLBACK=false`）。
- **密钥零泄露与多租户 RBAC**：
  - 所有数据源、大模型与签名密钥仅从服务端环境变量、受保护配置或加密库读取，严禁进入前端构建产物、Git 提交、异常堆栈或外部日志。
  - 认证采用 `HttpOnly` Cookie（`pgc_access_token` / `pgc_refresh_token`）+ 令牌轮换与主动吊销机制，`localStorage` 与 WebSocket URL 均不暴露 JWT；`PGC_ENV=production|staging` 启动前强制校验 `JWT_SECRET_KEY` 为非默认值且长度 `>= 32`。
  - 未登录访客与登录用户严格数据隔离，禁止回落写入共享演示账号；全市场同步、策略生命周期管理、AI 平台配置与运维接口强制 `admin` 角色鉴权，AI 调用按用户/访客配额限流。
- **金融数值安全与交互规范**：所有涨跌幅、量比、盈亏比、回撤、均线与打分计算均强制防除零与空数组兜底，杜绝 `NaN` / `undefined` / `Infinity`；全站价格与指标统一使用 `JetBrains Mono` 与 `tabular-nums` 等宽对齐，默认红涨绿跌并支持在设置中切换绿涨红跌。
