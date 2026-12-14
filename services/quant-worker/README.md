# PGC-AI 独立后台调度与行情采集

常驻写入在独立 Worker 中运行。多副本 API 部署关闭内嵌调度，A 股与美股行情进程使用各自的分析库和发布路径。启用写入前先验证测试库、成员权限和行情来源，禁止用生产库做验收。

## 任务与开关

| 模块 | 入口与行为 |
|---|---|
| [main.py](worker/main.py) | 常驻模式处理命令和周期轮询，收到退出信号后关闭调度器。调用 `--once` 运行一轮已启用的任务 |
| [market_ingestor.py](worker/market_ingestor.py)、[intel_scheduler.py](worker/intel_scheduler.py)、[strategy_scheduler.py](worker/strategy_scheduler.py) | 分别负责市场目录和快照、情报同步、盘后策略验证。行情窗口默认 10 天 |
| [rule_evaluator.py](worker/rule_evaluator.py) | `WORKER_ENABLE_RULE_EVALUATOR` 控制盯盘规则，核对本轮有效标的和快照时效 |
| [research_queue.py](worker/research_queue.py) | `WORKER_ENABLE_RESEARCH_QUEUE` 控制授权研究和管理评测。常驻时分紧急与常规两路，紧急路每约 15 秒清理到期任务，常规路空闲时尝试评测。没有任务时分别等待 3 秒和 5 秒 |
| [research_checks.py](worker/research_checks.py) | `WORKER_ENABLE_RESEARCH_CHECKS` 控制个人收盘核验、披露提醒和市场变化检查。核验仅处理有效成员明确开启的跟踪，缺有效收盘价时保留历史，不调用模型 |
| [thesis_notices.py](worker/thesis_notices.py) | 在跟踪期内按披露时间补查新消息，记录检查进度，提示成员复核判断及失效条件 |
| [discovery_checks.py](worker/discovery_checks.py)、[sector_follow.py](worker/sector_follow.py) | 交易日上海时间 15:05 后核对同日最终批次，要求同步在一小时内且有已核验标的。归档板块和策略，按成员关注及待观察决定生成静默更新。关注板块比较两次有效收盘 |

三个开关默认均开启，彼此独立。常驻进程在行情轮询时检查收盘跟踪，披露与市场变化检查间隔至少 300 秒。`--once` 也遵守这些开关，研究队列只执行一次尝试。显式 `--research-once` 则直接清理队列并尝试一项授权研究，无研究可执行时尝试一项评测，随后退出。此入口独立于常驻开关，不启动其他采集，也不会清空整个队列。存在授权任务时可能产生费用。

## 运行与复验

从仓库根目录运行。以下各行是独立入口。启动前核对服务与后台使用相同的存储、研究授权及日历配置。

```sh
pnpm worker:dev
pnpm worker:once
(cd services/quant-api && PYTHONPATH=.:../quant-worker uv run python -m worker.main --research-once)
(cd services/quant-api && PYTHONPATH=.:../quant-worker uv run pytest -q ../quant-worker/tests)
```

仅检查收盘跟踪时，可在已有独立测试库保存笔记、开启跟踪并停止占用该库的写入进程，再运行以下命令。此模式会写入核验记录。

```sh
(cd services/quant-worker && ../quant-api/.venv/bin/python -m worker.research_checks --local-db /tmp/research-checks.duckdb)
```

核对返回的 `as_of` 和 `updated`。同一跟踪版本和同一收盘证据重复运行不应重复新增。每轮默认 100 条，优先处理持仓、到期及短线任务，同优先级按成员轮换。

## 日历与存储

- [沪深交易日历](../quant-api/app/engines/cn_schedule.py)中的 2027 年休市日为暂定值，待交易所公告复核。进程环境变量 `CN_MARKET_HOLIDAYS_OVERRIDE` 是按四位年份映射到该年完整非空休市日列表的 JSON 对象。日期采用同年 `YYYY-MM-DD`，逐年整表替换，周末始终休市，未覆盖的年份不外推。调整后同步重启 API 和 Worker，复核跨年和节前节后排期。
- 事务库从 `0011_dual_engine_track` 顺序升级至 [0036_simulation_receipts](../quant-api/migrations/versions/0036_simulation_receipts.py)。0012–0016 为成交、会员接续、档案、跟踪及分享。0017–0021 为计划、提醒、发现与工作区、板块复核及策略实验。0022–0026 为判断历史、资料库、任务、跨币种账本和跨市场观察。0027–0030 为授权、质量、成员周期及研究评测。0031–0036 为计划修订号、盘后授权、记忆标识、已读回执、提醒决定与模拟入场去重。
- PostgreSQL 16 和 Redis 7 的[隔离集成测试](../quant-api/tests/test_pg16_redis7_integration.py)已通过 9 项。额度回执通过 Redis 7 的 `PEXPIRETIME` 记录原窗口到期时间，释放时只回冲匹配窗口。升级前验证备份，异常时先停写和任务领取，保留未结算回执。优先恢复兼容应用，降级会删表或列。按[迁移与回退说明](../../docs/product/16-开发路线图.md)先在独立副本演练恢复。
