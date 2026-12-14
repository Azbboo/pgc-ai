"""Run tier 1–4 with Chrome and one disposable production build."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from contextlib import ExitStack
from pathlib import Path
from urllib.parse import urlsplit
from urllib.request import urlopen

from isolated import api_server, isolate, origin, unused_port, workstation

SUITE = Path(__file__).resolve().parents[1]


def run(options: argparse.Namespace, root: Path) -> int:
    """Chrome uses a real listener. Fixture-dependent API tests own separate stores."""
    external_api = options.api_url.rstrip("/")
    external_web = options.web_url.rstrip("/")
    web_port = urlsplit(external_web).port or unused_port()
    api_port = urlsplit(external_api).port or unused_port()
    while api_port == web_port and not external_api:
        api_port = unused_port()
    web = external_web or origin(web_port)
    api = external_api or origin(api_port)
    binaries = {k: os.environ[k] for k in ("PGC_E2E_NODE_BIN", "PGC_E2E_CHROME_BIN") if k in os.environ}
    if external_api:
        for k in ("PGC_E2E_ADMIN_USERNAME", "PGC_E2E_ADMIN_PASSWORD"):
            if k in os.environ:
                binaries[k] = os.environ[k]
    isolate(root, web_port, guest=True)
    with ExitStack() as services:
        if not external_web:
            services.enter_context(workstation(root, api_port, web_port, api_url=api))
        if not external_api:
            services.enter_context(api_server(api_port))
        with urlopen(api + "/api/v1/health", timeout=15) as response:
            if json.load(response).get("status") != "ok":
                raise RuntimeError("API health check failed")
        with urlopen(web, timeout=15) as response:
            if b"PGC-AI" not in response.read():
                raise RuntimeError("Web health check failed")
        env = {k: os.environ[k] for k in ("HOME", "PATH", "TMPDIR", "LANG", "LC_ALL") if k in os.environ}
        env.update(binaries)
        env.update(
            PGC_E2E_LIVE="1", PGC_E2E_TMP_ROOT=str(root), PGC_E2E_WEB_URL=web, PGC_E2E_BROWSER_API_URL=api
        )
        if external_api:
            env["PGC_E2E_API_URL"] = api
        args = [sys.executable, "-m", "pytest", "-q", "-rsf", "--tb=short", f"--basetemp={root / 'pytest'}"]
        if options.tier != "all":
            args.extend(["-m", f"tier{options.tier}"])
        return subprocess.run(args, cwd=SUITE, env=env, check=False).returncode


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tier", choices=("1", "2", "3", "4", "all"), default="all")
    parser.add_argument("--api-url", default="")
    parser.add_argument("--web-url", default="")
    options = parser.parse_args()
    cwd = Path.cwd()
    with tempfile.TemporaryDirectory(prefix="pgc-e2e-", dir=os.environ.get("PGC_E2E_TMP_ROOT")) as tmp:
        try:
            return run(options, Path(tmp).resolve())
        finally:
            os.chdir(cwd)


if __name__ == "__main__":
    sys.exit(main())
