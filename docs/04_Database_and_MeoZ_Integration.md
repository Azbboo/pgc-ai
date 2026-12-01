# 04 · DuckDB 数据库设计与猫爪数据 (MeoZ) 安全接入规范

## 1. 猫爪数据 (`meoz`) 官方接口接入规范

### 1.1 服务端点与环境配置
在 `services/quant-api/.env`（不入库）中配置：
```ini
# 严禁硬编码真实密钥，仅在部署机环境变量注入
MEOZ_API_KEY=your_local_meoz_api_key_here
MEOZ_INTRADAY_PRIMARY=https://sz.meoz.cn:6688/api
MEOZ_INTRADAY_FALLBACK=https://sh.meoz.cn:6688/api
MEOZ_HISTORY_ENDPOINT=https://hist.meoz.cn:6688/api
MEOZ_MANIFEST_URL=https://meoz.cn/api/docs/manifest
DUCKDB_PATH=./data/pgc_ai_20d.duckdb
```

### 1.2 调用协议铁律
1. **先同步契约再发请求**：后端定时任务每小时携带本地 `ETag` 请求 `https://meoz.cn/api/docs/manifest`，校验 SHA256 更新本地 OpenAPI 接口目录；所有 `apiname`、`fields`、`params` 严格对齐契约定义。
2. **日内 vs 历史物理隔离**：
   - 历史日线回补（如初始化滚动 20 个交易日 `daily`、历史涨跌停池）固定路由至 `https://hist.meoz.cn:6688/api`（若账号开通 VIP 历史则按配置路由 `https://hist-vip.meoz.cn:6688/api`），**历史查询失败时严禁回退至日内节点**。
   - 当日集合竞价、盘中统计与当日龙虎榜路由至深圳/上海日内双节点，同一同步任务传入相同 `task_id` 锁定首选节点；仅当发生连接错误或网络超时时切换另一日内节点。
3. **请求载荷纯净原则**：
   - 发往接口的请求 JSON 结构仅允许包含业务三要素：
     ```json
     {
       "apiname": "daily",
       "fields": "symbol,name,tradedate,open,high,low,close,preclose,pct_chg,amount,vol",
       "params": { "tradedate": "20261127" }
     }
     ```
   - **绝对禁止在请求 JSON 中夹带 `api_key`、`token` 或节点选择字段**；密钥仅由服务端 `meoz_adapter.py` 在 HTTP 认证层或调用官方 `scripts/meoz.py` 时通过环境变量注入。
4. **分钟与分笔扩展边界**：
   - 当日分时均价黄线（VWAP）与板块分钟级涨速脉冲数据，由配套的猫头鹰数据（`meoz-market`）订阅通道写入 `intraday_vwap_bars` 与 `sector_anomalies` 表；若本地未启用实时流，支持从 `sync_meoz_daily.py` 导入盘后快照 JSON。

## 2. 异常处理与限流退避矩阵

| 状态码 / 异常类型 | 后端标准处置策略 |
| :--- | :--- |
| `400 Bad Request` | 记录脱敏后的参数名，对照最新 Manifest Schema 校验字段拼写，最多修正重试 1 次 |
| `401 Unauthorized` | 立即熔断后续批次请求，向管理端返回「MEOZ_API_KEY 未配置或已失效」，严禁重试 |
| `403 Forbidden` | 标记该 `operation_id` 当前账号套餐未授权，降级使用本地已缓存数据并在前端状态栏温和提示 |
| `429 Too Many Requests` | 严格读取响应头 `Retry-After`（单次等待上限 `30s`），最多有限重试 2 次 |
| `5xx Server Error` | 按 `1s -> 3s -> 7s` 指数退避重试最多 3 次 |
| 连接超时 (`ConnectTimeout`) | 日内接口自动切换深/沪另一节点重试 1 次；历史接口直接保留上次有效 DuckDB 快照 |

## 3. DuckDB 完整表结构定义
完整可执行 SQL 脚本见同目录 `../sql/schema.sql`，包含 7 张核心表：`market_pulse_daily`、`daily_quotes`、`intraday_vwap_bars`、`sector_anomalies`、`theme_rotation_daily`、`stock_selection_pool`、`user_risk_book`。
