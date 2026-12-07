#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../../.." && pwd)"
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
API_PORT="${PGC_E2E_API_PORT:-18001}"
WEB_PORT="${PGC_E2E_WEB_PORT:-13001}"
API_URL=""
WEB_URL=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --check-only)
      MODE="check-only"
      shift
      ;;
    --in-process)
      MODE="in-process"
      shift
      ;;
    --live)
      MODE="live"
      shift
      ;;
    --tier)
      if [[ $# -lt 2 || -z "${2:-}" || "${2:-}" == --* ]]; then
        echo "Error: --tier requires an argument (1|2|3|4|all)" >&2
        exit 2
      fi
      TIER="$2"
      shift 2
      ;;
    --api-port)
      if [[ $# -lt 2 || -z "${2:-}" || "${2:-}" == --* ]]; then
        echo "Error: --api-port requires a port argument" >&2
        exit 2
      fi
      API_PORT="$2"
      shift 2
      ;;
    --web-port)
      if [[ $# -lt 2 || -z "${2:-}" || "${2:-}" == --* ]]; then
        echo "Error: --web-port requires a port argument" >&2
        exit 2
      fi
      WEB_PORT="$2"
      shift 2
      ;;
    --api-url)
      if [[ $# -lt 2 || -z "${2:-}" || "${2:-}" == --* ]]; then
        echo "Error: --api-url requires a URL argument" >&2
        exit 2
      fi
      API_URL="${2%/}"
      shift 2
      ;;
    --web-url)
      if [[ $# -lt 2 || -z "${2:-}" || "${2:-}" == --* ]]; then
        echo "Error: --web-url requires a URL argument" >&2
        exit 2
      fi
      WEB_URL="${2%/}"
      shift 2
      ;;
    -h|--help)
      cat <<'EOF'
Usage: tests/e2e/adr003/run_e2e.sh [--check-only | --in-process | --live] [--tier 1|2|3|4|all] [--api-port PORT] [--web-port PORT] [--api-url URL] [--web-url URL]

Modes:
  --check-only   Default. Runs ruff, fixture JSON validation, Node syntax checks,
                 Chrome binary check, pytest --collect-only, and ADR-003 helpers.audit_suite.
  --in-process   Runs non-browser ADR-003 pytest suite in-process via TestClient.
  --live         Starts isolated ephemeral quant-api (:18001) & apps/web (:13001)
                 unless --api-url/--web-url are provided, runs full pytest + headless
                 Chrome CDP suite, and cleans up.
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
if [[ "$MODE" == "in-process" ]]; then
  if [[ "$TIER" == "all" ]]; then
    PYTEST_MARKER_ARGS=(-m "not browser")
  else
    PYTEST_MARKER_ARGS=(-m "tier${TIER} and not browser")
  fi
elif [[ "$TIER" != "all" ]]; then
  PYTEST_MARKER_ARGS=(-m "tier${TIER}")
fi

if [[ "$MODE" == "check-only" ]]; then
  echo "[adr003 check-only] 1/6 Ruff lint on tests/e2e/adr003..."
  "$RUFF_BIN" check "$SCRIPT_DIR"

  echo "[adr003 check-only] 2/6 Validating JSON fixtures..."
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

  echo "[adr003 check-only] 3/6 Node 24 syntax check on browser/*.mjs..."
  node --check \
    "$SCRIPT_DIR/browser/cdp_client.mjs" \
    "$SCRIPT_DIR/browser/checks.mjs" \
    "$SCRIPT_DIR/browser/run_adr003_browser.mjs"

  echo "[adr003 check-only] 4/6 Checking Chrome binary..."
  if [[ ! -x "$CHROME_BIN" ]]; then
    echo "Error: Chrome binary missing or not executable: $CHROME_BIN" >&2
    exit 1
  fi

  echo "[adr003 check-only] 5/6 Pytest collection check (tier=$TIER)..."
  (
    cd "$REPO_ROOT"
    "$PYTEST_BIN" -c "$SCRIPT_DIR/pytest.ini" "$SCRIPT_DIR" "${PYTEST_MARKER_ARGS[@]}" --collect-only -q
  )

  echo "[adr003 check-only] 6/6 Running ADR-003 helpers.audit_suite..."
  (
    cd "$SCRIPT_DIR"
    PYTHONPATH="$SCRIPT_DIR:$QUANT_API_DIR:$REPO_ROOT/services/quant-worker" \
      "$PYTHON_BIN" -m helpers.audit_suite
  )

  echo "[adr003 check-only] ALL CHECKS PASSED."
  exit 0
fi

if [[ "$MODE" == "in-process" ]]; then
  echo "[adr003 in-process] Running pytest suite (tier=$TIER, non-browser)..."
  cd "$REPO_ROOT"
  "$PYTEST_BIN" -c "$SCRIPT_DIR/pytest.ini" "$SCRIPT_DIR" "${PYTEST_MARKER_ARGS[@]}" -v
  exit 0
fi

# --- LIVE MODE ---
TMP_BASE="${PGC_E2E_TMP_ROOT:-$HOME/.gemini/antigravity/scratch/teamwork_tmp}"
mkdir -p "$TMP_BASE"
E2E_LIVE_DIR="$(mktemp -d "$TMP_BASE/pgc_adr003_live_XXXXXX")"
export PGC_E2E_TMP_ROOT="$E2E_LIVE_DIR"

API_PID=""
WEB_PID=""

assert_port_free() {
  local port="$1"
  local service_name="$2"
  local pids=""
  if command -v lsof >/dev/null 2>&1; then
    pids="$(lsof -nP -iTCP:"$port" -sTCP:LISTEN -t 2>/dev/null | tr '\n' ' ' | sed 's/[[:space:]]*$//' || true)"
  fi
  if [[ -n "$pids" ]]; then
    echo "Error: Port ${port} required for ${service_name} is already in use (PIDs: ${pids})." >&2
    lsof -nP -iTCP:"$port" -sTCP:LISTEN 2>/dev/null >&2 || true
    exit 1
  fi
  if "$PYTHON_BIN" -c "import socket, sys; s = socket.socket(); s.settimeout(0.5); rc = s.connect_ex(('127.0.0.1', int(sys.argv[1]))); s.close(); sys.exit(0 if rc == 0 else 1)" "$port" 2>/dev/null; then
    echo "Error: 127.0.0.1:${port} required for ${service_name} is already accepting connections." >&2
    exit 1
  fi
}

terminate_pid_tree() {
  local root_pid="$1"
  local child_pids=""
  local pid=""
  local alive=0
  if [[ -z "$root_pid" ]]; then
    return 0
  fi
  if command -v pgrep >/dev/null 2>&1; then
    child_pids="$(pgrep -P "$root_pid" 2>/dev/null | tr '\n' ' ' || true)"
  fi
  if command -v pkill >/dev/null 2>&1; then
    pkill -TERM -P "$root_pid" 2>/dev/null || true
  fi
  kill -TERM -- "-$root_pid" 2>/dev/null || true
  kill -TERM "$root_pid" 2>/dev/null || true

  for _ in $(seq 1 25); do
    alive=0
    if kill -0 "$root_pid" 2>/dev/null || kill -0 -- "-$root_pid" 2>/dev/null; then
      alive=1
    else
      for pid in $child_pids; do
        if kill -0 "$pid" 2>/dev/null; then
          alive=1
          break
        fi
      done
    fi
    if [[ "$alive" -eq 0 ]]; then
      break
    fi
    sleep 0.2
  done

  if command -v pkill >/dev/null 2>&1; then
    pkill -KILL -P "$root_pid" 2>/dev/null || true
  fi
  for pid in $child_pids; do
    kill -KILL "$pid" 2>/dev/null || true
  done
  kill -KILL -- "-$root_pid" 2>/dev/null || true
  kill -KILL "$root_pid" 2>/dev/null || true
  wait "$root_pid" 2>/dev/null || true
}

cleanup() {
  local exit_code=$?
  trap - EXIT INT TERM
  terminate_pid_tree "$WEB_PID"
  terminate_pid_tree "$API_PID"
  rm -rf "$E2E_LIVE_DIR" 2>/dev/null || true
  exit "$exit_code"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM

EPHEMERAL_RAND="$("$PYTHON_BIN" -c 'import uuid; print(uuid.uuid4().hex[:10])')"
export PGC_E2E_ADMIN_USERNAME="${PGC_E2E_ADMIN_USERNAME:-adr003_admin_${EPHEMERAL_RAND}}"
export PGC_E2E_ADMIN_PASSWORD="${PGC_E2E_ADMIN_PASSWORD:-Adm!${EPHEMERAL_RAND}xy}"

if [[ -z "$API_URL" ]]; then
  assert_port_free "$API_PORT" "quant-api"
  API_URL="http://127.0.0.1:${API_PORT}"
  mkdir -p "$E2E_LIVE_DIR/home"
  echo "[adr003 live] Spawning isolated quant-api on $API_URL..."
  set -m
  (
    cd "$QUANT_API_DIR"
    export HOME="$E2E_LIVE_DIR/home"
    export DUCKDB_PATH="$E2E_LIVE_DIR/pgc_a_adr003.duckdb"
    export US_DUCKDB_PATH="$E2E_LIVE_DIR/pgc_us_adr003.duckdb"
    export US_PARQUET_DIR="$E2E_LIVE_DIR/us_parquet"
    export ENABLE_EMBEDDED_SCHEDULERS="false"
    export AUTO_SEED_FALLBACK="true"
    export PGC_ENV="development"
    export MEOZ_API_KEY=""
    export MASSIVE_API_KEY=""
    export LLM_API_KEY=""
    export REDIS_URL="${PGC_E2E_REDIS_URL:-}"
    export DATABASE_URL="${PGC_E2E_DATABASE_URL:-}"
    export ADMIN_BOOTSTRAP_USERNAME="$PGC_E2E_ADMIN_USERNAME"
    export ADMIN_BOOTSTRAP_PASSWORD="$PGC_E2E_ADMIN_PASSWORD"
    export CORS_ORIGINS="http://127.0.0.1:${WEB_PORT},http://localhost:${WEB_PORT},http://127.0.0.1:3000,http://localhost:3000"
    exec "$UVICORN_BIN" app.main:app --host 127.0.0.1 --port "$API_PORT" \
      >"$E2E_LIVE_DIR/quant_api.log" 2>&1
  ) </dev/null &
  API_PID=$!
  set +m

  for _ in $(seq 1 60); do
    if ! kill -0 "$API_PID" 2>/dev/null; then
      echo "Error: Spawned quant-api (PID $API_PID) exited unexpectedly before becoming healthy." >&2
      [[ -f "$E2E_LIVE_DIR/quant_api.log" ]] && cat "$E2E_LIVE_DIR/quant_api.log" >&2 || true
      exit 1
    fi
    if curl -fsS "${API_URL}/api/v1/health" 2>/dev/null | grep -Eq '"status"[[:space:]]*:[[:space:]]*"ok"'; then
      break
    fi
    sleep 0.5
  done

  if ! kill -0 "$API_PID" 2>/dev/null; then
    echo "Error: Spawned quant-api (PID $API_PID) is not running after readiness wait." >&2
    [[ -f "$E2E_LIVE_DIR/quant_api.log" ]] && cat "$E2E_LIVE_DIR/quant_api.log" >&2 || true
    exit 1
  fi
fi

echo "[adr003 live] Verifying backend health at ${API_URL}/api/v1/health..."
if ! HEALTH_PAYLOAD="$(curl -fsS "${API_URL}/api/v1/health")"; then
  echo "Error: Failed to connect to ${API_URL}/api/v1/health." >&2
  [[ -n "$API_PID" && -f "$E2E_LIVE_DIR/quant_api.log" ]] && cat "$E2E_LIVE_DIR/quant_api.log" >&2 || true
  exit 1
fi
if ! echo "$HEALTH_PAYLOAD" | grep -Eq '"status"[[:space:]]*:[[:space:]]*"ok"'; then
  echo "Error: ${API_URL}/api/v1/health did not return status=ok: $HEALTH_PAYLOAD" >&2
  [[ -n "$API_PID" && -f "$E2E_LIVE_DIR/quant_api.log" ]] && cat "$E2E_LIVE_DIR/quant_api.log" >&2 || true
  exit 1
fi

if [[ -z "$WEB_URL" && -n "${PGC_E2E_WEB_URL:-}" ]]; then
  WEB_URL="${PGC_E2E_WEB_URL%/}"
fi

if [[ -z "$WEB_URL" ]]; then
  assert_port_free "$WEB_PORT" "apps/web"
  WEB_URL="http://127.0.0.1:${WEB_PORT}"
  WS_ORIGIN="${API_URL/http:\/\//ws://}"
  WS_ORIGIN="${WS_ORIGIN/https:\/\//wss://}"
  echo "[adr003 live] Spawning isolated apps/web on $WEB_URL -> API $API_URL..."
  set -m
  (
    cd "$WEB_DIR"
    export NEXT_PUBLIC_API_BASE_URL="${API_URL}/api/v1"
    export NEXT_PUBLIC_WS_BASE_URL="${WS_ORIGIN}/ws/v1"
    exec pnpm exec next dev --hostname 127.0.0.1 --port "$WEB_PORT" \
      >"$E2E_LIVE_DIR/next_web.log" 2>&1
  ) </dev/null &
  WEB_PID=$!
  set +m

  for _ in $(seq 1 90); do
    if ! kill -0 "$WEB_PID" 2>/dev/null; then
      echo "Error: Spawned apps/web (PID $WEB_PID) exited unexpectedly before becoming ready." >&2
      [[ -f "$E2E_LIVE_DIR/next_web.log" ]] && cat "$E2E_LIVE_DIR/next_web.log" >&2 || true
      exit 1
    fi
    if curl -fsS "$WEB_URL" 2>/dev/null | grep -q "PGC-AI"; then
      break
    fi
    sleep 1
  done

  if ! kill -0 "$WEB_PID" 2>/dev/null; then
    echo "Error: Spawned apps/web (PID $WEB_PID) is not running after readiness wait." >&2
    [[ -f "$E2E_LIVE_DIR/next_web.log" ]] && cat "$E2E_LIVE_DIR/next_web.log" >&2 || true
    exit 1
  fi
fi

echo "[adr003 live] Verifying frontend title at $WEB_URL..."
if ! WEB_HTML="$(curl -fsS "$WEB_URL")"; then
  echo "Error: Failed to connect to $WEB_URL." >&2
  [[ -n "$WEB_PID" && -f "$E2E_LIVE_DIR/next_web.log" ]] && cat "$E2E_LIVE_DIR/next_web.log" >&2 || true
  exit 1
fi
if ! echo "$WEB_HTML" | grep -q "PGC-AI"; then
  echo "Error: Frontend at $WEB_URL does not contain 'PGC-AI' in HTML title." >&2
  [[ -n "$WEB_PID" && -f "$E2E_LIVE_DIR/next_web.log" ]] && cat "$E2E_LIVE_DIR/next_web.log" >&2 || true
  exit 1
fi

export PGC_E2E_LIVE=1
export PGC_E2E_API_URL="$API_URL"
export PGC_E2E_WEB_URL="$WEB_URL"

echo "[adr003 live] Running pytest suite (tier=$TIER)..."
(
  cd "$REPO_ROOT"
  "$PYTEST_BIN" -c "$SCRIPT_DIR/pytest.ini" "$SCRIPT_DIR" "${PYTEST_MARKER_ARGS[@]}" -v
)

if [[ "$TIER" == "4" || "$TIER" == "all" ]]; then
  echo "[adr003 live] Running headless Chrome CDP browser suite..."
  node "$SCRIPT_DIR/browser/run_adr003_browser.mjs" \
    --web-url "$WEB_URL" \
    --api-url "$API_URL" \
    --scenario ALL \
    --json-out "$E2E_LIVE_DIR/browser_adr003_report.json"
fi

echo "[adr003 live] ALL ADR-003 E2E TESTS PASSED."
