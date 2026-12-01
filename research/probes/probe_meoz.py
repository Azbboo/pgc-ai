"""Probe MeoZ endpoints availability and schemas for pool research (zero secret output)."""

from __future__ import annotations

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SERVICE_ROOT = REPO_ROOT / "services" / "quant-api"
if str(SERVICE_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVICE_ROOT))

from app.config import get_settings
from app.connectors.meoz_adapter import MeoZAdapter, MeoZError


def main() -> None:
    cfg = get_settings()
    print("has_meoz_api_key:", cfg.has_meoz_api_key())
    if not cfg.has_meoz_api_key():
        print("NO KEY CONFIGURED")
        return

    ad = MeoZAdapter(settings=cfg)
    try:
        tests = [
            ("tradecal", {"startdate": "20251001", "enddate": "20261130"}, None),
            ("tradecal_recent", {"recentdays": 300}, None),
            ("stockbasic", {"list_status": "L"}, "code,symbol,name,industry,market,exchange"),
            ("daily_20251110", {"tradedate": "20251110"}, None),
            ("daily_20260715", {"tradedate": "20260715"}, None),
            ("daily_20261130", {"tradedate": "20261130"}, None),
            ("adj_factor_20261130", {"tradedate": "20261130"}, None),
            ("valuation_20260715", {"tradedate": "20260715"}, None),
            ("daily_auc_20260715", {"tradedate": "20260715"}, None),
            ("limit_pool_20260715", {"tradedate": "20260715"}, None),
            ("emoindic_daily_20260715", {"tradedate": "20260715"}, None),
            ("indexdaily_20260715", {"tradedate": "20260715", "symbols": "000001.SH,399006.SZ,000688.SH,399300.SZ"}, None),
            ("themedaily_jx_20260715", {"tradedate": "20260715"}, None),
            ("stk_factor_pro_20260715", {"tradedate": "20260715"}, None),
        ]
        for label, params, fields in tests:
            apiname = label.split("_202")[0].replace("_recent", "")
            try:
                rows = ad.query(apiname, params=params, fields=fields, task_id=f"probe-{label}")
                sample_keys = sorted(rows[0].keys()) if rows else []
                sample_row = rows[0] if rows else None
                print(f"[OK] {label:28s} rows={len(rows):5d} keys={sample_keys[:14]}")
                if label in ("tradecal", "tradecal_recent") and rows:
                    print("     first:", rows[0], "last:", rows[-1])
                elif sample_row and label.startswith(("daily_20260715", "valuation_", "daily_auc_", "limit_pool_", "emoindic_", "indexdaily_", "themedaily_", "adj_factor_")):
                    print("     sample:", {k: sample_row[k] for k in list(sample_row.keys())[:10]})
            except MeoZError as exc:
                print(f"[ERR] {label:28s} -> {exc}")
    finally:
        ad.close()


if __name__ == "__main__":
    main()
