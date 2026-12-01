# AGENTS.md · PGC-AI 全局 AI 编程助手行为准则（v4.0 商业化多用户工作台版）

欢迎参与 **PGC-AI（实时看盘、题材异动监控与股票 AI 副驾驶工作台）** 的工程开发。你在编写任何前端、后端、数据库或量化脚本前，必须严格遵守本准则。

## 1. 技术栈锁定与演进边界（严禁擅自替换）
- **Monorepo 结构**：
  - `apps/web`：Next.js 15 App Router + React 19 + TypeScript Strict + Tailwind CSS 3.4 + Zustand 5（Phase 4 接入 TanStack Query 管理服务端缓存并按路由分包）。
  - `services/quant-api`：Python 3.11+ + FastAPI + Pydantic v2。
  - **商业化数据与并发分层目标**（详见 `docs/adr/001-commercial-architecture.md`）：
    - 在线多用户 OLTP 事务层向 **PostgreSQL + Alembic** 演进；
    - 热行情缓存、Single-Flight 分布式锁、限流与 WebSocket 扇出向 **Redis** 演进；
    - 全市场快照/K 线/量化回测分析层保持 **DuckDB / Parquet 只读分析层**；
    - 后台定时同步与策略进化批处理向独立 `services/quant-worker` 抽离，严禁在可水平扩展的 API 副本中新增常驻写库后台线程。
- **可视化引擎锁定**：主图个股分时/日/周/月 K 线与 MACD 副图固定使用 `lightweight-charts@^4.2.1`（配高 DPI Canvas 筹码分布与价格提醒叠加层）；情绪周期、分时跷跷板与净值曲线使用 `chart.js@^4.4.1`；主力资金流向图与板块强弱热力图使用 `d3@^7.9.0`。
- **禁止行为**：禁止把所有前后端逻辑堆砌在单个超大文件（新增或重构模块严格控制单一职责，建议单文件 `< 500` 行）；禁止在路由层编写裸 SQL；禁止在前端引入阻塞首屏的重型 3D 库；禁止使用原生 `alert()` / `confirm()` / `prompt()`（统一使用页内 Toast 与 Radix Dialog）。

## 2. 八条业务与交互红线（一票否决项）
1. **一屏锁定实盘分屏工作台**：默认主屏为「实盘看盘」三栏高密度锁屏工作台（顶部 `44px` 极简行情栏 + 左「自选/强势/竞价」+ 中「大号个股分时/日周月 K 线主图」+ 右「AI 副驾驶 / 实时异动雷达 / 盯盘规则」），题材异动、连板梯队、盘后复盘收敛为顶部切换视图；严禁将主界面做成冗长的纵向 PPT 汇报卡片。
2. **100% 纯股民中文术语（零技术词汇红线）**：前端主界面严禁出现 `VWAP`、`VBP`、`SOP`、`Rolling 20D`、`LIVE`、`IGNITE/BLEED/LAGGARD`、`Stage 3`、`SLOT`、`D3`、`Treemap`、`MeoZ`、`DuckDB`、`JWT`、`API`、`JSON`、`工程` 等研发或英文缩写词。技术与大模型设置统一隐藏在右上角头像菜单的「设置」弹窗内。
3. **全市场 5,000+ A 股秒搜与多周期看盘**：支持任意 A 股代码、中文简称及拼音首字母秒搜，点击任意股票即刻切换中栏大主图，支持分时 / 日K / 周K / 月K、均线、量能、MACD、筹码分布及图上直接设提醒价。
4. **玄学识别严禁硬靠交易所前缀**：`688`（科创板）、`300`（创业板）属于交易所板块规则，**严禁当作代码数字玄学**。玄学扫描仅针对字辈（东方/华/金）、生肖与拼音同音谐音（如 `yang` -> 羊/阳/洋）、麻将方位及网络抽象热梗。
5. **A 股红涨绿跌与金融等宽数字**：严格遵循 A 股红涨（`#F23645`）绿跌（`#089981`）、琥珀金均价线/甜区（`#F59E0B`）、分时蓝线（`#38BDF8`）、警示紫（`#C084FC`）。所有价格、涨跌幅、量比、时间戳必须应用 `JetBrains Mono` 与 `tabular-nums`。
6. **密钥零泄露与多租户 RBAC 铁律**：`MEOZ_API_KEY`、`LLM_API_KEY`、`JWT_SECRET_KEY` 仅从服务端环境变量、`~/.meoz/config.json` 或受保护服务端密钥库读取；**严禁出现在前端包、Git 提交、终端回显、异常堆栈或外部日志中**。所有用户写接口必须强鉴权且严禁回落写入共享演示账号；所有平台级同步/策略进化/全局配置接口必须经 `require_admin` 校验。
7. **防除零、行情真实性与无空态兜底**：所有盈亏比、回撤率、均线、MACD 与净值计算必须防御分母为 `0` 或空数组，界面严禁出现 `NaN`、`undefined`、`Infinity` 或 `[object Object]`；**严禁在盘中实时通道伪造模拟价格波动或用假价格触发盯盘规则告警**。
8. **定时器与事件清理**：WebSocket 连接、回放 `setInterval`、TradingView 图表实例与 `ResizeObserver` 必须在组件卸载或视图切换时显式销毁清理。

## 3. 代码提交前自检命令
- 前端：`cd apps/web && pnpm typecheck && pnpm lint && pnpm test && pnpm build`
- 后端：`cd services/quant-api && uv run ruff check app/ tests/ && uv run pytest -q`
