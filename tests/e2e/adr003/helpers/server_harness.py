"""Server URL resolution and headless Chrome CDP runner harness for ADR-003 E2E."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

import httpx

ADR003_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ADR003_ROOT.parents[2]
DEFAULT_NODE_BIN = "/Users/azboo/.nvm/versions/node/v24.15.0/bin/node"


def get_api_url() -> str:
    """Return target E2E API base URL (isolated default 127.0.0.1:18001)."""
    return os.environ.get("PGC_E2E_API_URL", "http://127.0.0.1:18001").rstrip("/")


def get_web_url() -> str:
    """Return target E2E Web base URL (isolated default 127.0.0.1:13001)."""
    return os.environ.get("PGC_E2E_WEB_URL", "http://127.0.0.1:13001").rstrip("/")


def get_ws_intraday_url(api_url: str | None = None, token: str | None = None) -> str:
    """Build WebSocket URL for /ws/v1/intraday-flash from API base URL."""
    base = (api_url or get_api_url()).rstrip("/").removesuffix("/api/v1")
    parsed = urlparse(base)
    ws_scheme = "wss" if parsed.scheme == "https" else "ws"
    url = f"{ws_scheme}://{parsed.netloc}/ws/v1/intraday-flash"
    if token:
        url = f"{url}?token={quote(token)}"
    return url


def is_live_browser_enabled() -> bool:
    """Return True only when PGC_E2E_LIVE=1 and PGC_E2E_WEB_URL is reachable."""
    if os.environ.get("PGC_E2E_LIVE") != "1":
        return False
    web_url = os.environ.get("PGC_E2E_WEB_URL", "").strip()
    if not web_url:
        return False
    try:
        resp = httpx.get(web_url, timeout=2.5, follow_redirects=True)
        return resp.status_code < 500
    except (httpx.HTTPError, OSError, ValueError):
        return False


def run_adr003_browser_scenario(
    scenario: str,
    web_url: str | None = None,
    api_url: str | None = None,
) -> dict[str, Any]:
    """Execute a headless Chrome CDP scenario via tests/e2e/adr003/browser/run_adr003_browser.mjs."""
    node_bin = os.environ.get("PGC_E2E_NODE_BIN", DEFAULT_NODE_BIN)
    script_path = ADR003_ROOT / "browser" / "run_adr003_browser.mjs"
    if not script_path.is_file():
        raise FileNotFoundError(f"Browser runner script not found: {script_path}")

    resolved_web = (web_url or get_web_url()).rstrip("/")
    resolved_api = (api_url or get_api_url()).rstrip("/")

    scratch_base = os.environ.get(
        "PGC_E2E_TMP_ROOT",
        str(Path.home() / ".gemini" / "antigravity" / "scratch" / "teamwork_tmp"),
    )
    Path(scratch_base).mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="pgc_adr003_browser_", dir=scratch_base) as tmpdir:
        json_out = Path(tmpdir) / f"{scenario}.json"
        cmd = [
            node_bin,
            str(script_path),
            "--web-url",
            resolved_web,
            "--api-url",
            resolved_api,
            "--scenario",
            scenario,
            "--json-out",
            str(json_out),
        ]
        proc = subprocess.run(
            cmd,
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=150,
            check=False,
        )
        payload: dict[str, Any] = {}
        if json_out.is_file():
            payload = json.loads(json_out.read_text(encoding="utf-8"))
        if proc.returncode != 0:
            raise AssertionError(
                f"ADR-003 browser scenario '{scenario}' failed (rc={proc.returncode}).\n"
                f"STDOUT: {proc.stdout}\nSTDERR: {proc.stderr}\nJSON: {payload}"
            )
        return payload
