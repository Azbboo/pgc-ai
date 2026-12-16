#!/usr/bin/env bash
set -euo pipefail
umask 077

root=$(cd "$(dirname "$0")/../.." && pwd)
cd "$root"
BACKUP_DIR=${BACKUP_DIR:-/var/backups/pgc-ai}
KEEP_DAYS=${KEEP_DAYS:-14}
COMPOSE_FILE=${COMPOSE_FILE:-deploy/docker-compose.prod.yml}
ENV_FILE=${ENV_FILE:-deploy/.env.prod}

if [[ ! $KEEP_DAYS =~ ^[1-9][0-9]{0,5}$ ]]; then
  echo "KEEP_DAYS 必须为正整数（最多六位）。" >&2
  exit 2
fi
if [[ $# == 1 && $1 == --print-cron ]]; then
  printf '15 3 * * * cd %q && BACKUP_DIR=%q KEEP_DAYS=%q COMPOSE_FILE=%q ENV_FILE=%q ./deploy/scripts/backup.sh\n' \
    "$root" "$BACKUP_DIR" "$KEEP_DAYS" "$COMPOSE_FILE" "$ENV_FILE"
  exit 0
elif (( $# )); then
  echo "用法：$0 [--print-cron]" >&2
  exit 2
fi

compose=(docker compose -f "$COMPOSE_FILE" --env-file "$ENV_FILE")
mkdir -p "$BACKUP_DIR"
stage=$(mktemp -d "$BACKUP_DIR/.pgc-backup.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT
stamp=$(date -u +%Y%m%dT%H%M%SZ)
dump="pgc-ai-$stamp.pg.sql.gz"
snapshot="pgc-ai-$stamp.duckdb"

"${compose[@]}" exec -T postgres sh -ec \
  'exec pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean --if-exists --no-owner --no-privileges' \
  | gzip -c > "$stage/$dump"
gzip -t "$stage/$dump"

publish_backup() {
  (cd "$stage" && sha256sum "$1" > "$1.sha256")
  mv "$stage/$1.sha256" "$stage/$1" "$BACKUP_DIR/"
}

publish_backup "$dump"
# Read the atomically published file in the shared volume, never the live writer or its WAL.
"${compose[@]}" exec -T quant-api sh -ec \
  'test ! -f /app/data/pgc_ai_20d.duckdb || cat /app/data/pgc_ai_20d.duckdb' > "$stage/$snapshot"
if [[ -s "$stage/$snapshot" ]]; then
  publish_backup "$snapshot"
fi

find "$BACKUP_DIR" -maxdepth 1 -type f -mmin "+$((KEEP_DAYS * 1440))" \
  \( -name 'pgc-ai-????????T??????Z.pg.sql.gz' -o -name 'pgc-ai-????????T??????Z.pg.sql.gz.sha256' \
     -o -name 'pgc-ai-????????T??????Z.duckdb' -o -name 'pgc-ai-????????T??????Z.duckdb.sha256' \) \
  -delete
printf '已完成备份 %s/%s\n' "$BACKUP_DIR" "$dump"
