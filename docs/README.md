# PGC-AI 文档索引

本目录维护 PGC-AI 的现行架构与运维文档（单点事实源）：

- [adr/001-commercial-architecture.md](adr/001-commercial-architecture.md)：商业化多用户目标架构与 Phase 0→4 演进决策记录
- [adr/002-us-market-options-architecture.md](adr/002-us-market-options-architecture.md)：多市场演进与美股期权工作台目标架构决策（一期美股期权 → 二期美股正股）
- [adr/003-user-admin-membership-architecture.md](adr/003-user-admin-membership-architecture.md)：用户运营管理后台（`/admin`）、个人中心（`/account`）、审计日志与会员权益体系目标架构决策
- [adr/004-intel-research-agent-architecture.md](adr/004-intel-research-agent-architecture.md)：信息收集、选股研判 Agent 与全站联动目标架构决策（与 ADR-005 融合落地：三层信息源、混合漏斗、「情报作战室」工作台与全站五大模块联动）
- [adr/005-trading-agent-architecture.md](adr/005-trading-agent-architecture.md)：专业交易 Agent、全时段数据联动与回补自进化目标架构决策（与 ADR-004 融合落地：5 大蒸馏流派与 `ARB_01~05` 硬风控闸门、原生 ReAct 会诊、行动提案审批、T+1/T+3 决策账本与防漂移情景记忆）
- [adr/006-unified-data-auction-ai-architecture.md](adr/006-unified-data-auction-ai-architecture.md)：单一事实源、09:25 竞价选股矩阵（`auction_hunter` + 板块强度 v3 + `R08/R03/R09` + `dual_score`）与去套话 AI 统一架构决策（待审阅 Schema DDL 后分三期实施）
- [archive/](archive/README.md)：早期 v1/v2 阶段历史设计稿与初始脚手架提示词归档（仅供考古参考，**不作为现行开发依据**）
