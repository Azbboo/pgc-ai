# 07 · 喂给其他 AI 编程模型的分阶段执行指令手册 (Copy-Paste Prompts)

使用方法：将本压缩包解压到空白项目根目录（确保 `AGENTS.md`、`docs/`、`sql/` 在根目录），然后打开 Claude Code / Cursor Composer / Windsurf / Codex，按顺序复制以下 6 段指令逐阶段执行。

## Stage 1 Prompt · 初始化 Monorepo 骨架、DuckDB 与猫爪数据安全连接器
> 请先完整阅读根目录下的 `AGENTS.md`、`docs/02_System_Architecture.md`、`docs/04_Database_and_MeoZ_Integration.md` 与 `sql/schema.sql`。
> 现在执行 **Phase 1**：
> 1. 创建标准前后端分离目录结构 `apps/web`（Next.js 15 + TypeScript Strict + Tailwind CSS 3.4 + Zustand 5）与 `services/quant-api`（Python 3.11 + FastAPI + DuckDB + Pydantic v2），并生成 `.env.example` 与 `docker-compose.yml`。
> 2. 在 `services/quant-api/app/storage/` 中封装 DuckDB 初始化模块，自动执行 `sql/schema.sql` 建表。
> 3. 在 `services/quant-api/app/connectors/meoz_adapter.py` 中实现猫爪数据安全客户端：严格从环境变量 `MEOZ_API_KEY` 读取密钥，区分日内双节点（`sz.meoz.cn:6688/api`、`sh.meoz.cn:6688/api`）与历史节点（`hist.meoz.cn:6688/api`），严禁在请求 JSON 体中写入 API Key 或选线字段，并实现 `400/401/403/429/5xx` 退避与脱敏错误处理。
> 4. 编写种子数据初始化脚本与 `/api/v1/health`、`/api/v1/overview/rolling20d` 接口，运行测试确认零报错。

## Stage 2 Prompt · 实现四大核心量化引擎与 OpenAPI 全部后端路由
> 请阅读 `docs/03_Quant_Domain_and_Factor_Spec.md` 与 `docs/05_OpenAPI_REST_Contract.yaml`。
> 现在执行 **Phase 2**：
> 1. 在 `services/quant-api/app/engines/` 下实现四个量化引擎：
>    - `funnel_screener.py`（1.5~3.0x 温和放量初筛 + 主线涨停 >=3 家保护 + 同身位龙一去重）；
>    - `pullback_validator.py`（回踩低吸四维核验灯 + 黄金击球带区间 + 10日/30日严重异动偏离红线百分比）；
>    - `sector_anomaly_engine.py`（盘中异动 `IGNITE 早盘点火` / `BLEED 抽血跳水` / `LAGGARD 午后补涨` 定性）；
>    - `driver_attribution.py`（基本面 vs 连板身位 vs 字辈/生肖谐音/热梗玄学三维归因，注意严禁将 `688/300` 交易所代码前缀算作玄学）。
> 2. 按 `docs/05_OpenAPI_REST_Contract.yaml` 完整实现全部 FastAPI 路由，并为所有除数添加零值保护，编写 `pytest` 接口契约测试并确保全部通过。

## Stage 3 Prompt · 构建前端双主题外壳、五席位导航轨与 `01 总览` 全景首页
> 请阅读 `docs/01_PRD_Product_Requirements.md` 与 `docs/06_UI_UX_Design_System.md`。
> 现在执行 **Phase 3**：
> 1. 配置 `globals.css` 中的 `midnight` 与 `daylight` 双金融主题令牌，强制所有数字列使用 `JetBrains Mono` 与 `tabular-nums`，遵循 A 股红涨绿跌配色。
> 2. 实现 `useTerminalStore.ts`（Zustand + localStorage 安全持久化）、左侧 `64px` 五维导航轨（`01 总览` · `02 题材` · `03 选股` · `04 梯队` · `05 推演`，严禁单开回踩或玄学侧栏页）以及顶部 `48px` 全局状态栏（含 20 日截面下拉选择、`‹/›` 按钮、`▶ 回放` 定时器及 `/` 搜股模态框、`淘汰对比池` 审计模态框）。
> 3. 完整实现默认落地的 `01 总览`（`MarketOverviewHome.tsx`）：动态周期作战铁律横幅、四大 KPI 卡、近 20 日情绪温度×涨跌停正负柱复合图（点击柱体同步 `dayIdx`）、主线跷跷板/盘中异动流双 Tab 面板、连板阶梯速览与严选焦点池（回拨历史截面时自动计算展示后验至最新收盘涨跌幅）。

## Stage 4 Prompt · 开发 `02 题材`（板块异动雷达、分时跷跷板、前后排解剖与 20 日轮动矩阵）
> 请对照 `docs/01_PRD_Product_Requirements.md` 中 `AC-02` 规范，执行 **Phase 4**：
> 1. 实现 `ThemeAnomalyRadar.tsx`：绘制 `09:25—15:00` 四大阵营分时异动强度与抽血跷跷板叠加曲线，直观呈现硬科技爆拉触发前期玄学高标跳水的反向剪刀差；右侧实现支持 `全部 / 先手点火 / 抽血跳水 / 午后补涨` 过滤的盘中异动电报流。
> 2. 实现六大题材内部身位解剖台：点击任一题材卡片，分三栏展示「板块体征与个股回踩联动铁律」、「① 早盘先手点火真核（回踩敢买）」与「② 午后被动后排陷阱（高潮忌追）」，点击任一核心直接联动打开 `03 选股` 双联图。
> 3. 实现 `ThemeRotationHeatmap.tsx`：渲染 `20 个交易日 × 6 大题材` 色阶轮动热力矩阵，悬停展示轮动批注，点击任意热力格同步切换全站 `dayIdx` 截面。

## Stage 5 Prompt · 开发 `03 选股`（流式漏斗、回踩透镜、TradingView 日K+分时VWAP同屏与赔率测算器）
> 请对照 `AGENTS.md` 红线与 `AC-03` 规范，执行 **Phase 5**：
> 1. 顶部左侧实现单行只读数据流面包屑管线（`全A 5,360 ➔ 温和放量初筛 305 ➔ 主线保护 28 ➔ 同身位去重 7 只核心`，严禁做成四个假 Tab 方框）+ `为什么淘汰后排？` 审计弹窗触发器；右侧实现策略透镜切换胶囊（`全部严选` / `🎯 回踩击球池` / `🔥 主升领涨核` / `👁 玄学与破位参照`）。
> 2. 左侧 8 列实现 `TradingViewSuperchart.tsx` + `IntradayVWAPChart.tsx` 同屏联动：支持 `MA5/10/20/BOLL`、琥珀金温和放量柱、金色回踩击球带、筹码峰切换、历史回放右侧后验灰幕，以及点击 K 线图直接设置低吸触发价 `trig` 与止损价 `stop`；右侧分时副图绘制价格蓝线与均价黄线（VWAP）。
> 3. 右侧 4 列实现一体化检视栏：所属板块异动共振条、回踩低吸四维核验灯、10日/30日异动红线占用尺、`OddsPositionSizer.tsx`（实时对比击球带低吸盈亏比建议仓位 vs 明日+5%追高负期望盈亏比）、三维上涨驱动归因条，以及对 `WATCH_META` 参照反例股的物理锁仓拦截。

## Stage 6 Prompt · 开发 `04 梯队` + `05 推演` 闭环并执行全量验收
> 请对照 `AC-04` 与 `AC-05` 规范，执行 **Phase 6**：
> 1. 实现 `04 梯队`：「今日连板谱系（含驱动色标）」与「近 5 日晋级与掉队演化表」双视图切换，底部集成 D3.js 三级资金虹吸桑基流与板块面积热力图（Treemap）。
> 2. 实现 `05 推演`：① 15 分钟四步标准复盘向导 SOP（支持一键同步五格条件单槽并复制《明日盘前作战卡》到剪贴板，兼容 `execCommand('copy')` 降级）；② `09:25` 集合竞价三因子速判仪与三大剧本（A/B/C）联动；③ 交易行为纠偏账本（含 A 类核心低吸 vs B 类追后排累计收益率剪刀差双曲线图、新增与单条删除）；④ 下单前防追杂毛三问门禁与五格条件单槽。
> 3. 运行 `pnpm typecheck`、`pnpm build` 与全路由无死链/无空态巡检，确保键盘快捷键 `1-5`、`←/→`、`/`、`S`、`ESC` 全部工作正常。
