"""Server URL resolution and headless browser execution harness."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from functools import lru_cache
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

import httpx

E2E_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_NODE_BIN = "node"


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
    resolved_api = (api_url or os.getenv("PGC_E2E_BROWSER_API_URL") or get_api_url()).rstrip("/")
    return _capture(node_bin, script_path, resolved_web, resolved_api, scenario)


@lru_cache(maxsize=8)
def _capture(
    node_bin: str, script_path: Path, resolved_web: str, resolved_api: str, scenario: str
) -> dict[str, Any]:
    """The feature assertions share one successful trace per browser scenario in this pytest run."""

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
            env={
                k: v
                for k, v in os.environ.items()
                if k in {"HOME", "LANG", "LC_ALL", "TMPDIR", "PATH", "PGC_E2E_CHROME_BIN", "PGC_E2E_TMP_ROOT"}
            },
            timeout=120,
            check=False,
        )
        payload: dict[str, Any] = {}
        if json_out.is_file():
            payload = json.loads(json_out.read_text(encoding="utf-8"))
        if proc.returncode != 0:
            raise AssertionError(
                f"Browser scenario '{scenario}' failed (rc={proc.returncode}). "
                "Run the scenario in isolation for details."
            )
        return payload
