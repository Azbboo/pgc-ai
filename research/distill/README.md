# PGC-AI 顶级短线选手公开数据蒸馏与验真区 (`research/distill/`)

本目录承载面向 PGC-AI 的 **12 组 A 股短线与题材顶级标杆公开语料蒸馏资产**，以及基于本地全市场真实行情（[research_market.duckdb](../artifacts/research_market.duckdb)，`2025-10-09 ~ 2026-11-30` 共 279 个交易日、144.7 万条非 ST 日线）的零未来函数、零炸板幸存者偏差回测验真脚本。

## 目录结构

- `sources/raw_corpus.jsonl`：12 组标杆（6 经典殿堂 + 6 新生态与平台代表）的公开语料原文摘录、核心语录与来源域名/可信度标注（严格限定全网公开可访问内容，不触碰登录/付费墙/验证码）
- `sources/traders_profiles.json`：12 组选手独立溯源档案（流派、代表席位、模式演进、失效风险、2026 量化生态适配度、同业冲突点）
- `artifacts/distilled_playbooks.yaml`：7 大战术原子矩阵 × 情绪周期 × 12 组选手共识/分歧仲裁规则包（内嵌近一年实测评级）
- `artifacts/copilot_personas.json`：5 大流派可插拔 AI 副驾驶卡片（纯股民中文、零研发黑话）+ 条件仲裁树 + `agent_service.py` 接入契约
- `verify_distilled_rules.py`：16 条规则（含基线反例 vs 升级过滤版）与 4 项宏观消融实验的实证回测引擎
- `artifacts/verification_report.json`：全样本 / IS（`2025-10 ~ 2026-08`）/ OOS（`2026-09 ~ 2026-11` 创业板 `-25.1%` 熊市压力期）完整验真报告

## 复现运行

```bash
# 运行 16 条规则 + 4 项宏观消融实验，刷新 artifacts/verification_report.json
cd services/quant-api && uv run python ../../research/distill/verify_distilled_rules.py
```

## 关联常青知识库

- Obsidian 常青战法手册：`/Users/azboo/Desktop/Person/AZ-AI-Vault/30-Knowledge/A股短线顶级选手战法蒸馏手册.md`
