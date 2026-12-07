"""Server URL resolution and headless browser execution harness."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

import httpx

E2E_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_NODE_BIN = "/Users/azboo/.nvm/versions/node/v24.15.0/bin/node"


def get_api_url() -> str:
    """Return target E2E API base URL (isolated default 127.0.0.1:18000)."""
    return os.environ.get("PGC_E2E_API_URL", "http://127.0.0.1:18000").rstrip("/")


def get_web_url() -> str:
    """Return target E2E Web base URL (isolated default 127.0.0.1:13000)."""
    return os.environ.get("PGC_E2E_WEB_URL", "http://127.0.0.1:13000").rstrip("/")


def get_ws_us_options_url(api_url: str | None = None, token: str | None = None) -> str:
    """Build WebSocket URL for /ws/us/options from API base URL."""
    base = (api_url or get_api_url()).rstrip("/").removesuffix("/api/v1")
    parsed = urlparse(base)
    ws_scheme = "wss" if parsed.scheme == "https" else "ws"
    url = f"{ws_scheme}://{parsed.netloc}/ws/us/options"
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


def run_browser_scenario(
    scenario: str,
    web_url: str | None = None,
    api_url: str | None = None,
) -> dict[str, Any]:
    """Execute a headless Chrome CDP scenario via tests/e2e/browser/run_browser_e2e.mjs."""
    node_bin = os.environ.get("PGC_E2E_NODE_BIN", DEFAULT_NODE_BIN)
    script_path = E2E_ROOT / "browser" / "run_browser_e2e.mjs"
    if not script_path.is_file():
        raise FileNotFoundError(f"Browser runner script not found: {script_path}")

    resolved_web = (web_url or get_web_url()).rstrip("/")
    resolved_api = (api_url or get_api_url()).rstrip("/")

    with tempfile.TemporaryDirectory(prefix="pgc_e2e_browser_") as tmpdir:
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
            cwd=str(E2E_ROOT.parents[1]),
            capture_output=True,
            text=True,
            timeout=120,
            check=False,
        )
        payload: dict[str, Any] = {}
        if json_out.is_file():
            payload = json.loads(json_out.read_text(encoding="utf-8"))
        if proc.returncode != 0:
            raise AssertionError(
                f"Browser scenario '{scenario}' failed (rc={proc.returncode}).\n"
                f"STDOUT: {proc.stdout}\nSTDERR: {proc.stderr}\nJSON: {payload}"
            )
        return payload
