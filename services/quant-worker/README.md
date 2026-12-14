# `services/quant-worker` · PGC-AI 独立后台调度与行情采集服务

本服务将原本挂载在 `quant-api` 进程 `lifespan` 内的常驻写库线程抽离为独立进程，避免多副本 API 重复触发 MeoZ / 大模型任务与文件写锁冲突。

## 模块划分

- `worker/main.py`：统一入口，支持 `--once` 单次运行（适合 CronJob/CI 冒烟）与常驻守护循环（响应 `SIGINT`/`SIGTERM` 优雅退出）
- `worker/market_ingestor.py`：全市场目录与 10 日实盘快照 `O(1)` 中心化采集
- `worker/intel_scheduler.py`：游资龙虎榜、人气拥挤度与催化快讯定时同步
- `worker/strategy_scheduler.py`：盘后 6 策略验真与 AI 自进化批处理
- `worker/rule_evaluator.py`：中心化盯盘规则评估（Phase 3 接入 Redis Pub/Sub 扇出）
- `worker/research_checks.py` 只核对成员已开启的个人研究跟踪，每个交易日写入一次带日期的收盘证据。没有有效收盘价时保留上次证据，不调用模型。

## 运行方式

```bash
# 单次执行一轮采集与检查
pnpm worker:once

# 配合无状态 API 副本部署时，在 quant-api 环境变量设置：
# ENABLE_EMBEDDED_SCHEDULERS=false
```

## 单独验收研究跟踪

常驻服务和 `--once` 通过 `WORKER_ENABLE_RULE_EVALUATOR` 控制研究核验。本版部署 PostgreSQL 时先执行至 `0016_research_sharing`。任务只读取已收盘的最新交易日快照，对比前收盘并检查研究截止日期。停用跟踪后保留核验历史，会员停用期间不更新。每轮默认 100 条。优先核验有效手工持仓、已到期、七日内到期和短线任务，同优先级按用户轮换，补齐缺价后可重试。

本地验收使用独立测试库。先在测试工作台保存笔记并开启跟踪，关闭占用该测试库的服务，再从仓库根目录执行以下命令。将示例路径替换为已有测试库的路径。这条命令只启动研究核验，不运行行情采集和其他调度。

```bash
cd services/quant-worker
../quant-api/.venv/bin/python -m worker.research_checks --local-db /tmp/research-checks.duckdb
```

返回值 `as_of` 为数据日期，`updated` 为写入任务数。同一数据日期再次运行，已成功核验的任务不会重复更新。重新启动测试工作台，刷新研究档案，核对日期、价格与状态。纯自动验收可在相同目录运行 `../quant-api/.venv/bin/python -m pytest -q tests/test_research_checks.py`，测试会自行创建隔离库和临时邀请用户。
