# PGC-AI 离线量化研究区 (`research/`)

本目录承载与线上服务 (`services/quant-api`) 彻底解耦的离线因子解剖、消融实验、组合验证与压力测试脚本。

## 目录划分

- `pipelines/`：核心数据构建与 Step 1 ~ Step 6c 回测流水线（通过 `paths.py` 统一管理路径）
- `probes/`：外部行情数据源协议探针（`probe_meoz.py`、`probe_themes.py`）
- `datasets/`：人工或对象存储同步的原始样本输入（如 `pool_entries_YYYY-MM-DD.xlsx`，大文件不入 Git）
- `artifacts/`：本地回测数据库（`research_market.duckdb`）与实验输出 JSON/CSV（不入 Git）

## 运行方式

```bash
# 拉取全市场研究缓存（支持 --input-file 或 PGC_RESEARCH_INPUT_XLSX，不再硬编码文件名）
uv run --project research python research/pipelines/fetch_market_cache.py \
  --input-file research/datasets/pool_entries_2026-11-30.xlsx

# 也可直接复用后端 Python 环境运行 Step 1~6c
cd services/quant-api && uv run python ../../research/pipelines/print_step1_tables.py
```

## 环境变量

- `PGC_RESEARCH_INPUT_XLSX`：默认原始入池 Excel 路径（未传 `--input-file` 时生效）
- `PGC_RESEARCH_ARTIFACTS_DIR`：研究产物与 `research_market.duckdb` 输出目录（默认 `research/artifacts`）
- `PGC_RESEARCH_DATASETS_DIR`：原始样本目录（默认 `research/datasets`）
