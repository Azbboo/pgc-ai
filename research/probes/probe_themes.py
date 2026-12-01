"""Probe MeoZ theme/concept endpoints to check schemas, history coverage, and latency."""

from __future__ import annotations

import sys
import time
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SERVICE_ROOT = REPO_ROOT / "services" / "quant-api"
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))

from app.config import get_settings
from app.connectors.meoz_adapter import MeoZAdapter, MeoZError


def main() -> None:
    cfg = get_settings()
    ad = MeoZAdapter(settings=cfg)
    try:
        tests = [
            ("theme_concept", {}),
            ("theme_industry", {}),
            ("themedaily_jx_1d", {"tradedate": "20260715"}),
            ("themedaily_jx_2511", {"tradedate": "20251110"}),
            ("themedaily_jx_range", {"startdate": "20260701", "enddate": "20260715"}),
            ("thememembers_jx_1d", {"tradedate": "20260715"}),
            ("thememembers_jx_all", {}),
            ("theme_daily_1d", {"tradedate": "20260715"}),
            ("theme_members_sample", {"theme_code": "885728"}),
            ("theme_reason_1d", {"tradedate": "20260715"}),
        ]
        for label, params in tests:
            api = label.rsplit("_", 1)[0] if label.endswith(("_1d", "_2511", "_range", "_all", "_sample")) else label
            t0 = time.time()
            try:
                rows = ad.query(api, params=params, task_id=f"pt-{label}")
                keys = sorted(rows[0].keys()) if rows else []
                print(f"[OK] {label:24s} ({api:18s}) rows={len(rows):6d} in {time.time()-t0:.2f}s | keys={keys[:12]}")
                if rows:
                    print("     sample:", {k: rows[0][k] for k in list(rows[0].keys())[:8]})
            except MeoZError as exc:
                print(f"[ERR] {label:24s} ({api:18s}) -> {exc}")
    finally:
        ad.close()


if __name__ == "__main__":
    main()
