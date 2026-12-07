#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
QUANT_API_DIR="$REPO_ROOT/services/quant-api"
WEB_DIR="$REPO_ROOT/apps/web"

PYTHON_BIN="$QUANT_API_DIR/.venv/bin/python"
PYTEST_BIN="$QUANT_API_DIR/.venv/bin/pytest"
RUFF_BIN="$QUANT_API_DIR/.venv/bin/ruff"
UVICORN_BIN="$QUANT_API_DIR/.venv/bin/uvicorn"

if [[ -d "/Users/azboo/.nvm/versions/node/v24.15.0/bin" ]]; then
  export PATH="/Users/azboo/.nvm/versions/node/v24.15.0/bin:$PATH"
fi

CHROME_BIN="${PGC_E2E_CHROME_BIN:-/Applications/Google Chrome.app/Contents/MacOS/Google Chrome}"

MODE="check-only"
TIER="all"
API_URL=""
WEB_URL=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --check-only)
      MODE="check-only"
      shift
      ;;
    --live)
      MODE="live"
      shift
      ;;
    --tier)
      TIER="${2:-}"
      if [[ -z "$TIER" ]]; then
        echo "Error: --tier requires an argument (1|2|3|4|all)" >&2
        exit 2
      fi
      shift 2
      ;;
    --api-url)
      API_URL="${2:-}"
      shift 2
      ;;
    --web-url)
      WEB_URL="${2:-}"
      shift 2
      ;;
    -h|--help)
      cat <<'EOF'
Usage: tests/e2e/run_e2e.sh [--check-only | --live] [--tier 1|2|3|4|all] [--api-url URL] [--web-url URL]

Modes:
  --check-only   Default. Runs ruff, fixture JSON validation, Node syntax checks,
                 Chrome binary check, pytest --collect-only, and helpers.audit_suite.
  --live         Starts isolated ephemeral quant-api (:18000) & apps/web (:13000)
                 unless --api-url/--web-url are provided, verifies /api/v1/health &
                 PGC-AI <title>, runs pytest + headless Chrome CDP suite, and cleans up.
EOF
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 2
      ;;
  esac
done

case "$TIER" in
  1|2|3|4|all) ;;
  *)
    echo "Invalid --tier '$TIER'. Must be 1, 2, 3, 4, or all." >&2
    exit 2
    ;;
esac

PYTEST_MARKER_ARGS=()
if [[ "$TIER" != "all" ]]; then
  PYTEST_MARKER_ARGS=(-m "tier${TIER}")
fi

if [[ "$MODE" == "check-only" ]]; then
  echo "[e2e check-only] 1/6 Ruff lint on tests/e2e..."
  "$RUFF_BIN" check \
    "$SCRIPT_DIR/conftest.py" \
    "$SCRIPT_DIR/helpers" \
    "$SCRIPT_DIR/tier1" \
    "$SCRIPT_DIR/tier2" \
    "$SCRIPT_DIR/tier3" \
    "$SCRIPT_DIR/tier4"

  echo "[e2e check-only] 2/6 Validating JSON fixtures..."
  shopt -s nullglob
  fixtures=("$SCRIPT_DIR/fixtures"/*.json)
  if [[ ${#fixtures[@]} -eq 0 ]]; then
    echo "Error: No JSON fixtures found under $SCRIPT_DIR/fixtures/" >&2
    exit 1
  fi
  for f in "${fixtures[@]}"; do
    "$PYTHON_BIN" -m json.tool "$f" >/dev/null
  done
  shopt -u nullglob

  echo "[e2e check-only] 3/6 Node 24 syntax check on tests/e2e/browser/*.mjs..."
  for js_file in "$SCRIPT_DIR/browser/"*.mjs; do
    node --check "$js_file"
  done

  echo "[e2e check-only] 4/6 Checking Chrome binary..."
  if [[ ! -x "$CHROME_BIN" ]]; then
    echo "Error: Chrome binary missing or not executable: $CHROME_BIN" >&2
    exit 1
  fi

  echo "[e2e check-only] 5/6 Pytest collection check (tier=$TIER)..."
  (
    cd "$REPO_ROOT"
    "$PYTEST_BIN" -c "$SCRIPT_DIR/pytest.ini" \
      "$SCRIPT_DIR/tier1" "$SCRIPT_DIR/tier2" "$SCRIPT_DIR/tier3" "$SCRIPT_DIR/tier4" \
      "${PYTEST_MARKER_ARGS[@]}" --collect-only -q
  )

  echo "[e2e check-only] 6/6 Running helpers.audit_suite..."
  (
    cd "$SCRIPT_DIR"
    PYTHONPATH="$SCRIPT_DIR:$QUANT_API_DIR:$REPO_ROOT/services/quant-worker" \
      "$PYTHON_BIN" -m helpers.audit_suite
  )

  echo "[e2e check-only] ALL CHECKS PASSED."
  exit 0
fi

# --- LIVE MODE ---
TMP_BASE="${PGC_E2E_TMP_ROOT:-$HOME/.gemini/antigravity/scratch/teamwork_tmp}"
mkdir -p "$TMP_BASE"
E2E_LIVE_DIR="$(mktemp -d "$TMP_BASE/pgc_e2e_live_XXXXXX")"
export PGC_E2E_TMP_ROOT="$E2E_LIVE_DIR"

API_PID=""
WEB_PID=""
E2E_WEB_DIST_DIR=""
E2E_WEB_TSCONFIG=""

port_is_listening() {
  local port="$1"
  "$PYTHON_BIN" -c "
import socket, sys
s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
s.settimeout(0.5)
rc = s.connect_ex(('127.0.0.1', int(sys.argv[1])))
s.close()
sys.exit(0 if rc == 0 else 1)
" "$port"
}

terminate_pid() {
  local pid="$1"
  if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
    pkill -TERM -P "$pid" 2>/dev/null || true
    kill -TERM "$pid" 2>/dev/null || true
    for _ in $(seq 1 20); do
      if ! kill -0 "$pid" 2>/dev/null; then
        break
      fi
      sleep 0.1
    done
    if kill -0 "$pid" 2>/dev/null; then
      pkill -KILL -P "$pid" 2>/dev/null || true
      kill -KILL "$pid" 2>/dev/null || true
    fi
    wait "$pid" 2>/dev/null || true
  fi
}

cleanup() {
  local exit_code=$?
  terminate_pid "$WEB_PID"
  terminate_pid "$API_PID"
  if [[ -n "$E2E_WEB_DIST_DIR" && -d "$WEB_DIR/$E2E_WEB_DIST_DIR" ]]; then
    rm -rf "$WEB_DIR/$E2E_WEB_DIST_DIR" 2>/dev/null || true
  fi
  if [[ -n "$E2E_WEB_TSCONFIG" && -f "$WEB_DIR/$E2E_WEB_TSCONFIG" ]]; then
    rm -f "$WEB_DIR/$E2E_WEB_TSCONFIG" 2>/dev/null || true
  fi
  rm -rf "$E2E_LIVE_DIR" 2>/dev/null || true
  exit "$exit_code"
}
trap cleanup EXIT INT TERM

export PGC_E2E_ADMIN_USERNAME="${PGC_E2E_ADMIN_USERNAME:-pgc_e2e_admin}"
export PGC_E2E_ADMIN_PASSWORD="${PGC_E2E_ADMIN_PASSWORD:-PgcE2eAdmin!2026}"

LIVE_MASSIVE_KEY=""
LIVE_LLM_KEY=""
if [[ "${PGC_E2E_KEEP_KEYS:-0}" == "1" ]]; then
  LIVE_MASSIVE_KEY="${MASSIVE_API_KEY:-}"
  LIVE_LLM_KEY="${LLM_API_KEY:-}"
fi

if [[ -z "$API_URL" ]]; then
  API_PORT=18000
  if port_is_listening "$API_PORT"; then
    echo "Error: 127.0.0.1:${API_PORT} is already listening before E2E startup. Stop the stale E2E process or pass --api-url." >&2
    exit 1
  fi
  API_URL="http://127.0.0.1:${API_PORT}"
  mkdir -p "$E2E_LIVE_DIR/isolated_home"
  echo "[e2e live] Spawning isolated quant-api on $API_URL..."
  (
    cd "$QUANT_API_DIR"
    HOME="$E2E_LIVE_DIR/isolated_home" \
    DUCKDB_PATH="$E2E_LIVE_DIR/pgc_a_e2e.duckdb" \
    US_DUCKDB_PATH="$E2E_LIVE_DIR/pgc_us_e2e.duckdb" \
    US_PARQUET_DIR="$E2E_LIVE_DIR/us_parquet" \
    ENABLE_EMBEDDED_SCHEDULERS="false" \
    PGC_ENV="development" \
    MEOZ_API_KEY="" \
    MASSIVE_API_KEY="$LIVE_MASSIVE_KEY" \
    LLM_API_KEY="$LIVE_LLM_KEY" \
    LLM_QUOTA_PER_HOUR_GUEST="${PGC_E2E_GUEST_QUOTA:-100}" \
    REDIS_URL="${PGC_E2E_REDIS_URL:-}" \
    DATABASE_URL="${PGC_E2E_DATABASE_URL:-}" \
    ADMIN_BOOTSTRAP_USERNAME="$PGC_E2E_ADMIN_USERNAME" \
    ADMIN_BOOTSTRAP_PASSWORD="$PGC_E2E_ADMIN_PASSWORD" \
    CORS_ORIGINS="http://127.0.0.1:13000,http://localhost:13000,http://127.0.0.1:3000,http://localhost:3000" \
    exec "$UVICORN_BIN" app.main:app --host 127.0.0.1 --port "$API_PORT" \
      >"$E2E_LIVE_DIR/quant_api.log" 2>&1
  ) &
  API_PID=$!

  API_READY=false
  for _ in $(seq 1 60); do
    if ! kill -0 "$API_PID" 2>/dev/null; then
      echo "Error: quant-api process exited prematurely during startup. Log:" >&2
      cat "$E2E_LIVE_DIR/quant_api.log" >&2 || true
      exit 1
    fi
    if curl -fsS "${API_URL}/api/v1/health" 2>/dev/null | grep -q '"status":"ok"'; then
      API_READY=true
      break
    fi
    sleep 0.5
  done
  if [[ "$API_READY" != "true" ]]; then
    echo "Error: quant-api did not become healthy in time. Log:" >&2
    cat "$E2E_LIVE_DIR/quant_api.log" >&2 || true
    exit 1
  fi
fi

echo "[e2e live] Verifying backend health at ${API_URL}/api/v1/health..."
HEALTH_PAYLOAD="$(curl -fsS "${API_URL}/api/v1/health")"
if ! echo "$HEALTH_PAYLOAD" | grep -q '"status":"ok"'; then
  echo "Error: ${API_URL}/api/v1/health did not return status=ok: $HEALTH_PAYLOAD" >&2
  exit 1
fi

NEED_WEB=true
if [[ -z "$WEB_URL" && -n "${PGC_E2E_WEB_URL:-}" ]]; then
  WEB_URL="$PGC_E2E_WEB_URL"
fi

if [[ "$NEED_WEB" == "true" ]]; then
  if [[ -z "$WEB_URL" ]]; then
    WEB_PORT=13000
    if port_is_listening "$WEB_PORT"; then
      echo "Error: 127.0.0.1:${WEB_PORT} is already listening before E2E startup. Stop the stale E2E process or pass --web-url." >&2
      exit 1
    fi
    WEB_URL="http://127.0.0.1:${WEB_PORT}"
    WS_ORIGIN="${API_URL/http:\/\//ws://}"
    WS_ORIGIN="${WS_ORIGIN/https:\/\//wss://}"
    E2E_WEB_DIST_DIR=".next-e2e"
    E2E_WEB_TSCONFIG=".tsconfig.e2e.json"
    rm -rf "$WEB_DIR/$E2E_WEB_DIST_DIR"
    cp "$WEB_DIR/tsconfig.json" "$WEB_DIR/$E2E_WEB_TSCONFIG"
    echo "[e2e live] Spawning isolated apps/web on $WEB_URL -> API $API_URL..."
    (
      cd "$WEB_DIR"
      NEXT_PUBLIC_API_BASE_URL="${API_URL}/api/v1" \
      NEXT_PUBLIC_WS_BASE_URL="${WS_ORIGIN}/ws/v1" \
      NEXT_DIST_DIR="$E2E_WEB_DIST_DIR" \
      NEXT_TSCONFIG_PATH="$E2E_WEB_TSCONFIG" \
      exec "$WEB_DIR/node_modules/.bin/next" dev --hostname 127.0.0.1 --port "$WEB_PORT" \
        >"$E2E_LIVE_DIR/next_web.log" 2>&1
    ) &
    WEB_PID=$!

    WEB_READY=false
    for _ in $(seq 1 90); do
      if ! kill -0 "$WEB_PID" 2>/dev/null; then
        echo "Error: apps/web process exited prematurely during startup. Log:" >&2
        cat "$E2E_LIVE_DIR/next_web.log" >&2 || true
        exit 1
      fi
      if curl -fsS "$WEB_URL" 2>/dev/null | grep -q "PGC-AI"; then
        WEB_READY=true
        break
      fi
      sleep 1
    done
    if [[ "$WEB_READY" != "true" ]]; then
      echo "Error: apps/web did not become ready in time. Log:" >&2
      cat "$E2E_LIVE_DIR/next_web.log" >&2 || true
      exit 1
    fi
  fi

  echo "[e2e live] Verifying frontend title at $WEB_URL..."
  WEB_HTML="$(curl -fsS "$WEB_URL")"
  if ! echo "$WEB_HTML" | grep -q "PGC-AI"; then
    echo "Error: Frontend at $WEB_URL does not contain 'PGC-AI' in HTML title." >&2
    exit 1
  fi
fi

export PGC_E2E_LIVE=1
export PGC_E2E_API_URL="$API_URL"
if [[ -n "$WEB_URL" ]]; then
  export PGC_E2E_WEB_URL="$WEB_URL"
fi

echo "[e2e live] Running pytest suite (tier=$TIER)..."
(
  cd "$REPO_ROOT"
  "$PYTEST_BIN" -c "$SCRIPT_DIR/pytest.ini" \
    "$SCRIPT_DIR/tier1" "$SCRIPT_DIR/tier2" "$SCRIPT_DIR/tier3" "$SCRIPT_DIR/tier4" \
    "${PYTEST_MARKER_ARGS[@]}" -v
)

if [[ "$TIER" == "3" || "$TIER" == "4" || "$TIER" == "all" ]] && [[ -n "$WEB_URL" ]]; then
  echo "[e2e live] Running headless Chrome CDP browser suite..."
  node "$SCRIPT_DIR/browser/run_browser_e2e.mjs" \
    --web-url "$WEB_URL" \
    --api-url "$API_URL" \
    --scenario ALL \
    --json-out "$E2E_LIVE_DIR/browser_e2e_report.json"
fi

echo "[e2e live] ALL E2E TESTS PASSED."
