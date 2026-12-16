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
if ! "${compose[@]}" exec -T redis redis-cli -e PING >/dev/null; then
  echo "无法连接 Redis 清理旧会话，未停止服务或恢复数据。" >&2
  exit 1
fi
"${compose[@]}" stop quant-worker-us quant-worker quant-api
if ! gzip -dc "$dump" | "${compose[@]}" exec -T postgres sh -ec \
  'exec psql -X -q -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -v VERBOSITY=terse --single-transaction -f -'
then
  echo "恢复失败，请检查数据库和备份。接口与采集服务保持停止。" >&2
  exit 1
fi
# Old dumps may predate refresh_tokens or the token_version column added in 0003.
if ! "${compose[@]}" exec -T postgres sh -ec \
  'exec psql -X -q -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v ON_ERROR_STOP=1 -v VERBOSITY=terse -f -' <<'SQL'
BEGIN;
SELECT to_regclass('public.refresh_tokens') IS NOT NULL AS has_refresh,
       to_regclass('public.platform_settings') IS NOT NULL AS has_settings,
       EXISTS (SELECT 1 FROM pg_attribute WHERE attrelid = to_regclass('public.users')
               AND attname = 'token_version' AND NOT attisdropped) AS has_version
\gset
\if :has_refresh
UPDATE refresh_tokens SET revoked_at = COALESCE(revoked_at, NOW()) WHERE revoked_at IS NULL;
\endif
\if :has_version
UPDATE users SET token_version = COALESCE(token_version, 1) + 1;
\endif
\if :has_settings
INSERT INTO platform_settings (setting_key, value_json, updated_at)
VALUES ('session_not_before', floor(extract(epoch from NOW()))::bigint::text, NOW())
ON CONFLICT (setting_key) DO UPDATE
SET value_json = EXCLUDED.value_json, updated_at = EXCLUDED.updated_at, updated_by = NULL;
\endif
COMMIT;
SQL
then
  echo "旧会话撤销失败。接口和采集服务保持停止，请勿启动。" >&2
  exit 1
fi

# The pgc:auth:* sweep also removes any cached pgc:auth:session_not_before.
# Deny known session IDs for their remaining lease, leaving queues and quotes intact.
if ! "${compose[@]}" exec -T redis redis-cli -e EVAL '
for _, pattern in ipairs({"pgc:auth:*", "pgc:user:auth:*", "pgc:session:ver:*", "pgc:entitlement:*"}) do
  local cursor = "0"
  repeat
    local page = redis.call("SCAN", cursor, "MATCH", pattern, "COUNT", 500)
    cursor = page[1]
    for _, key in ipairs(page[2]) do
      local sid = string.match(key, "^pgc:session:ver:(.+)$")
      if sid then
        local ttl = redis.call("TTL", key)
        if ttl > 0 then
          redis.call("SET", "pgc:revoked_sid:" .. sid, cjson.encode({revoked=true}), "EX", ttl, "NX")
        end
      end
      redis.call("UNLINK", key)
    end
  until cursor == "0"
end
return "OK"
' 0; then
  echo "旧登录缓存清理失败。接口和采集服务保持停止，请勿启动。" >&2
  exit 1
fi
echo "PostgreSQL 已恢复，已撤销所有旧会话并清理登录缓存，所有用户须重新登录。"
echo "接口和采集仍已停止，请核对加密密钥、缓存和数据，按原配置重新启动。"
echo "此脚本不覆盖行情快照，启用美股时请加 --profile us。"
