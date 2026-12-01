# `@pgc-ai/api-contract`

前后端共享接口契约包（Single Source of Truth）：

- `openapi.json`：由 `services/quant-api/scripts/export_openapi.py` 直接从 FastAPI 应用导出的权威 OpenAPI 3.1 规范。
- `src/index.ts`：自动同步导出的端点清单与契约元信息（Phase 2 补齐全部响应 Pydantic 模型后将接入 `openapi-typescript` 全量生成类型）。

## 常用命令

```bash
# 重新导出 OpenAPI 契约与端点清单
pnpm contract:export

# CI 零漂移校验（若后端接口变更但未重新导出则报错）
pnpm contract:check
```
