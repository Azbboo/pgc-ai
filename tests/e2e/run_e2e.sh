#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/../.." && pwd)"
QUANT_API_DIR="$REPO_ROOT/services/quant-api"

PYTHON_BIN="$QUANT_API_DIR/.venv/bin/python"
PYTEST_BIN="$QUANT_API_DIR/.venv/bin/pytest"
RUFF_BIN="$QUANT_API_DIR/.venv/bin/ruff"
if [[ -d "$HOME/.nvm/versions/node/v24.15.0/bin" ]]; then
  export PATH="$HOME/.nvm/versions/node/v24.15.0/bin:$PATH"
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
  --live         Starts isolated ephemeral quant-api and apps/web on free ports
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
    "$SCRIPT_DIR/helpers" "$SCRIPT_DIR/journeys" \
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

# --live exercises real browser interactions against an isolated local service by default.
exec "$PYTHON_BIN" "$SCRIPT_DIR/journeys/run_tiers.py" --tier "$TIER" \
  --api-url "$API_URL" --web-url "$WEB_URL"
