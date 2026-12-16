#!/usr/bin/env bash
set -euo pipefail
umask 077

if [[ $# != 2 || $2 != --confirm-restore || $1 != *.sql.gz || ! -f $1 || ! -r $1 ]]; then
  echo "用法：$0 <备份.pg.sql.gz> --confirm-restore（将覆盖当前 PostgreSQL 数据）" >&2
  exit 2
fi
dump=$(cd "$(dirname -- "$1")" && pwd)/$(basename -- "$1")
cd "$(dirname "$0")/../.."
COMPOSE_FILE=${COMPOSE_FILE:-deploy/docker-compose.prod.yml}
ENV_FILE=${ENV_FILE:-deploy/.env.prod}
compose=(docker compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE" --profile us)

# Verify the selected file, never a path supplied by the checksum manifest.
if [[ -e "$dump.sha256" ]]; then
  expected=$(awk 'NR == 1 {print tolower($1)}' "$dump.sha256")
  actual=$(sha256sum < "$dump")
  if [[ ! $expected =~ ^[0-9a-fA-F]{64}$ || $expected != "${actual%% *}" ]]; then
    echo "备份校验失败，未停止服务或恢复数据。" >&2
    exit 1
  fi
else
  echo "未找到同名 .sha256，仅检查压缩文件完整性。" >&2
fi
gzip -t "$dump"

# Including the optional profile also stops a running US writer without starting it.
"${compose[@]}" exec -T postgres sh -ec 'pg_isready -U "$POSTGRES_USER" -d "$POSTGRES_DB"'
"${compose[@]}" stop quant-worker-us quant-worker quant-api
if ! gzip -dc "$dump" | "${compose[@]}" exec -T postgres sh -ec \
  'exec psql -X -q -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -v VERBOSITY=terse --single-transaction -f -'
then
  echo "恢复失败，请检查数据库和备份。接口与采集服务保持停止。" >&2
  exit 1
fi
echo "PostgreSQL 已恢复。接口和采集仍已停止，请核对加密密钥、缓存和数据，按原配置重新启动。"
echo "此脚本不覆盖行情快照，启用美股时请加 --profile us。"
