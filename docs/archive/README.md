# 历史文档与原型归档

> **注意**：本目录中的 `01` ~ `07` 文件均为项目初期（v1/v2 原型阶段）的设计草案与初始提示词，已与现行 v7.0 代码及商业化目标架构存在显著漂移（例如早期的 `SeatId`、已下线的 `/stocks/pool` 与 `/overview/snapshot` 接口、`TradingViewSuperchart.tsx` 组件名等）。
>
> - 现行开发约束请以根目录 [AGENTS.md](../../AGENTS.md) 与 [docs/adr/001-commercial-architecture.md](../adr/001-commercial-architecture.md) 为准。
> - 当前接口契约从 FastAPI 导出，见[契约包](../../packages/api-contract/README.md)。

## 离线交互原型

[prototype/](prototype/) 收录[研究工作台](prototype/index.html)与[强弱回放](prototype/replay/README.md)的历史样例。两者使用本地样本演练，不连接成员账户或实时行情。导出方式见[验收记录](../product/17-功能验收标准.md)。现行范围以[产品总纲](../product/00-产品总纲与战略定位.md)和[决策表](../product/18-全部需求决策追踪表.md)为准。
