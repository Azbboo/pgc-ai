# `services/quant-worker` · PGC-AI 独立后台调度与行情采集服务

本服务将原本挂载在 `quant-api` 进程 `lifespan` 内的常驻写库线程抽离为独立进程，避免多副本 API 重复触发 MeoZ / 大模型任务与文件写锁冲突。

## 模块划分

- `worker/main.py`：统一入口，支持 `--once` 单次运行（适合 CronJob/CI 冒烟）与常驻守护循环（响应 `SIGINT`/`SIGTERM` 优雅退出）
- `worker/market_ingestor.py`：全市场目录与 10 日实盘快照 `O(1)` 中心化采集
- `worker/intel_scheduler.py`：游资龙虎榜、人气拥挤度与催化快讯定时同步
- `worker/strategy_scheduler.py`：盘后 6 策略验真与 AI 自进化批处理
- `worker/rule_evaluator.py`：中心化盯盘规则评估（Phase 3 接入 Redis Pub/Sub 扇出）

## 运行方式

```bash
# 单次执行一轮采集与检查
pnpm worker:once

# 配合无状态 API 副本部署时，在 quant-api 环境变量设置：
# ENABLE_EMBEDDED_SCHEDULERS=false
```
