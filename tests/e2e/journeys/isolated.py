"""Short-lived loopback services for the Q152 acceptance runner. No project .env or browser profile."""

from __future__ import annotations

import os
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[3]
API = ROOT / "services" / "quant-api"
WEB = ROOT / "apps" / "web"
HOST = "127.0.0.1"


def unused_port() -> int:
    with socket.socket() as sock:
        sock.bind((HOST, 0))
        return sock.getsockname()[1]


def origin(port: int) -> str:
    return f"http://{HOST}:{port}"


def isolate(root: Path, web_port: int, *, guest: bool = False) -> str:
    """Run in this script's own Python process only. Never import service modules before here."""
    sys.path[:0] = [str(API), str(API.parent / "quant-worker")]
    keep = {"PATH", "LANG", "TMPDIR", "LC_ALL", "PLAYWRIGHT_BROWSERS_PATH"}
    for k in set(os.environ).difference(keep):
        os.environ.pop(k)
    admin = secrets.token_urlsafe(24)
    os.environ.update(
        HOME=str(root),
        PGC_ENV="development",
        PGC_DEFAULT_REGISTRATION_MODE="open",
        PGC_ALLOW_GUEST_WORKSPACE=("true" if guest else "false"),
        DUCKDB_PATH=str(root / "cn.duckdb"),
        US_DUCKDB_PATH=str(root / "us.duckdb"),
        US_PARQUET_DIR=str(root / "parquet"),
        AUTO_SEED_FALLBACK="false",
        ENABLE_EMBEDDED_SCHEDULERS="false",
        ADMIN_BOOTSTRAP_USERNAME="journey_admin",
        ADMIN_BOOTSTRAP_PASSWORD=admin,
        JWT_SECRET_KEY=secrets.token_urlsafe(48),
        CORS_ORIGINS=origin(web_port),
        LOGIN_RATE_LIMIT_ATTEMPTS="50",
    )
    from app.config import Settings, get_settings
    from market_sample import seed

    Settings.model_config["env_file"] = None
    get_settings.cache_clear()
    os.chdir(root)
    seed(root)
    return admin


@contextmanager
def api_server(port: int):
    import uvicorn
    from app.main import app
    from app.storage.duckdb_client import get_db

    cfg = uvicorn.Config(
        app, host=HOST, port=port, log_level="error", access_log=False, timeout_graceful_shutdown=3
    )
    server = uvicorn.Server(cfg)
    thread = threading.Thread(target=server.run, name="journey-api", daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 90
        while not server.started:
            if time.monotonic() > deadline or not thread.is_alive():
                raise RuntimeError("Isolated API failed to start")
            time.sleep(0.05)
        yield get_db()
    finally:
        server.should_exit = True
        thread.join(timeout=12)
        if thread.is_alive():
            raise RuntimeError("Test server did not close")


@contextmanager
def workstation(root: Path, api_port: int, web_port: int, *, api_url: str = ""):
    # Keep the existing development build and its generated files untouched.
    dest = root / "apps" / "web"
    dest.mkdir(parents=True)
    for item in [
        "package.json",
        "tailwind.config.ts",
        "next-env.d.ts",
        "postcss.config.mjs",
        "next.config.ts",
        "tsconfig.json",
        ".eslintrc.json",
    ]:
        shutil.copyfile(WEB / item, dest / item)
    for item in ("public", "src"):
        shutil.copytree(WEB / item, dest / item)
    (dest / "node_modules").symlink_to(WEB / "node_modules", target_is_directory=True)
    (root / "packages").symlink_to(ROOT / "packages", target_is_directory=True)
    env = {k: os.environ[k] for k in ["PATH", "HOME", "LANG", "TMPDIR"] if k in os.environ}
    api_url = api_url or origin(api_port)
    env.update(
        NEXT_TELEMETRY_DISABLED="1",
        NEXT_PUBLIC_API_BASE_URL=api_url + "/api/v1",
        NEXT_PUBLIC_WS_BASE_URL=api_url.replace("http", "ws", 1) + "/ws/v1",
    )
    args = ["node", "node_modules/next/dist/bin/next"]
    subprocess.run([*args, "build"], cwd=dest, env=env, check=True, timeout=300)
    with subprocess.Popen([*args, "start", "-H", HOST, "-p", str(web_port)], cwd=dest, env=env) as proc:
        try:
            deadline = time.monotonic() + 60
            while proc.poll() is None and time.monotonic() < deadline:
                try:
                    with urlopen(origin(web_port) + "/login", timeout=2) as response:
                        if response.status == 200:
                            break
                except OSError:
                    time.sleep(0.1)
            else:
                raise RuntimeError("Isolated browser build failed to start")
            yield
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
