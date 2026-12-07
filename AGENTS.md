# AGENTS.md · PGC-AI 全局 AI 编程助手行为准则（v4.1 多市场商业化工作台版）

欢迎参与 **PGC-AI（实时看盘、题材异动监控、美股期权与股票 AI 副驾驶工作台）** 的工程开发。你在编写任何前端、后端、数据库或量化脚本前，必须严格遵守本准则。

## 1. 技术栈锁定与演进边界（严禁擅自替换）
- **Monorepo 结构**：
  - `apps/web`：Next.js 15 App Router + React 19 + TypeScript Strict + Tailwind CSS 3.4 + Zustand 5（Phase 4 接入 TanStack Query 管理服务端缓存并按路由分包）。
  - `services/quant-api`：Python 3.11+ + FastAPI + Pydantic v2。
  - **商业化数据与多市场分层目标**（详见 `docs/adr/001-commercial-architecture.md` 与 `docs/adr/002-us-market-options-architecture.md`）：
    - 在线多用户 OLTP 事务层使用 **PostgreSQL + Alembic**（统一 `(market, asset_class, symbol)` 模型，支持 `symbol VARCHAR(32)` 容纳 21~23 位美股 OCC 期权合约码）；
    - 热行情缓存、期权链/GEX 快照、Single-Flight 分布式锁、限流与 WebSocket 扇出使用 **Redis**（按 `pgc:us:*` 命名空间与独立 Pub/Sub 频道隔离美股）；
    - 全市场快照/K 线/量化回测分析层保持 **DuckDB / Parquet 只读分析层**（美股历史库 `pgc_us_options.duckdb` 与 A 股 `pgc_ai_20d.duckdb` 物理分离，互不抢锁）；
    - 后台定时同步与策略进化批处理由独立 `services/quant-worker` 承接（美股采集通过独立进程 `quant-worker-us` 隔离运行），严禁在可水平扩展的 API 副本中新增常驻写库后台线程。
- **可视化引擎锁定**：主图个股分时/日/周/月 K 线（含美股标的 K 线与 GEX/Max Pain 水平标线）及 MACD 副图固定使用 `lightweight-charts@^4.2.1`（配高 DPI Canvas 筹码分布与价格提醒叠加层）；情绪周期、分时跷跷板、净值曲线与期权盈亏/Greeks 曲线使用 `chart.js@^4.4.1`；主力资金流向图、板块强弱热力图与 GEX 分布图使用 `d3@^7.9.0`。
- **禁止行为**：禁止把所有前后端逻辑堆砌在单个超大文件（新增或重构模块严格控制单一职责，建议单文件 `< 500` 行）；禁止在路由层编写裸 SQL；禁止在前端引入阻塞首屏的重型 3D 库；禁止使用原生 `alert()` / `confirm()` / `prompt()`（统一使用页内 Toast 与 Radix Dialog）。

## 2. 八条业务与交互红线（一票否决项）
1. **一屏锁定实盘分屏工作台与多市场切换**：默认主屏为「实盘看盘」三栏高密度锁屏工作台（顶部 `44px` 极简行情栏含「A股 | 美股」全局市场切换胶囊 + 左栏 + 中栏大主图 + 右栏副驾驶/雷达/沙盘/规则）；A 股与美股（`/us/options`、`/us/flow`、`/us/lab` 等）路由与指数条按市场彻底隔离；严禁将主界面做成冗长的纵向 PPT 汇报卡片。
2. **交易者自然术语规范（零研发技术词汇红线）**：
   - **A 股视图**：100% 纯股民中文术语，严禁出现 `VWAP`、`VBP`、`SOP`、`Rolling 20D`、`LIVE`、`IGNITE/BLEED/LAGGARD`、`Stage 3`、`SLOT`、`D3`、`Treemap`、`MeoZ` 等研发或英文缩写词。
   - **美股与期权视图（`/us/*`）**：采用「中文主界面 + 国际通用期权交易简称」（允许使用 `Call/Put`、`IV/IVR`、`Delta/Gamma/Theta/Vega`、`OI`、`GEX`、`0DTE`、`Max Pain`、`ITM/ATM/OTM` 等并配中文悬停释义）。
   - **全站统一禁止**：主界面严禁出现 `DuckDB`、`Redis`、`JWT`、`API`、`JSON`、`WebSocket`、`Polygon`、`Massive`、`OPRA`、`工程` 等研发与供应商技术词汇；技术与大模型设置统一隐藏在右上角头像菜单的「设置」弹窗内。
3. **A 股全市场秒搜与美股核心池看盘**：A 股支持 5,000+ 代码、简称及拼音首字母秒搜与多周期看盘；美股一期收敛于可配置核心精锐池（20~30 只高流动性标的，Admin RBAC 维护），支持 `0DTE`/周/月 T 型期权链、标的 K 线叠加 GEX/Max Pain 墙位、盈亏沙盘与模拟/记录账本，二期平滑扩展至全美股正股。
4. **玄学识别严禁硬靠交易所前缀**：`688`（科创板）、`300`（创业板）属于交易所板块规则，**严禁当作代码数字玄学**。玄学扫描仅针对字辈（东方/华/金）、生肖与拼音同音谐音（如 `yang` -> 羊/阳/洋）、麻将方位及网络抽象热梗。
5. **全站默认红涨绿跌（支持切换）与金融等宽数字**：全站（含美股默认态）统一遵循红涨（`#F23645`）绿跌（`#089981`）、琥珀金均价线/甜区（`#F59E0B`）、分时蓝线（`#38BDF8`）、警示紫（`#C084FC`），并在右上角「设置」弹窗支持用户切换「绿涨红跌」偏好。所有价格、涨跌幅、量比、IV、Greeks 与时间戳必须应用 `JetBrains Mono` 与 `tabular-nums`。
6. **密钥零泄露与多租户 RBAC 铁律**：`MEOZ_API_KEY`、`MASSIVE_API_KEY`、`LLM_API_KEY`、`JWT_SECRET_KEY` 仅从服务端环境变量、`~/.meoz/config.json` 或受保护服务端密钥库读取；**严禁出现在前端包、Git 提交、终端回显、异常堆栈或外部日志中**。所有用户写接口必须强鉴权且严禁回落写入共享演示账号；所有平台级同步/核心池维护/策略进化/全局配置接口必须经 `require_admin` 校验。
7. **防除零、行情真实性与无空态兜底**：所有盈亏比、回撤率、均线、MACD、净值以及期权 BSM 定价/IV/Greeks/GEX 计算（含 `T -> 0`、深度虚值、零成交量边界）必须防御分母为 `0` 或空数组，界面严禁出现 `NaN`、`undefined`、`Infinity` 或 `[object Object]`；**严禁在盘中实时通道伪造模拟价格波动、假异动大单或用假价格触发盯盘规则告警**（Massive 延迟套餐须明确标注延迟状态）。
8. **定时器与事件清理**：WebSocket 连接（含 `/ws/us/options`）、回放 `setInterval`、TradingView 图表实例与 `ResizeObserver` 必须在组件卸载或切换市场/视图时显式销毁清理。

## 3. 代码提交前自检命令
- 前端：`cd apps/web && pnpm typecheck && pnpm lint && pnpm test && pnpm build`
- 后端：`cd services/quant-api && uv run ruff check app/ tests/ && uv run pytest -q`
