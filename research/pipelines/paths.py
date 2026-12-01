"""Centralized path resolution for offline PGC-AI quantitative research pipelines.

Eliminates hardcoded Chinese/dated file paths and decouples research artifacts
from the online `services/quant-api` runtime directory.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

RESEARCH_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = RESEARCH_ROOT.parent
QUANT_API_ROOT = REPO_ROOT / "services" / "quant-api"

ARTIFACTS_DIR = Path(
    os.environ.get("PGC_RESEARCH_ARTIFACTS_DIR", str(RESEARCH_ROOT / "artifacts"))
).expanduser().resolve()
DATASETS_DIR = Path(
    os.environ.get("PGC_RESEARCH_DATASETS_DIR", str(RESEARCH_ROOT / "datasets"))
).expanduser().resolve()
DB_PATH = ARTIFACTS_DIR / "research_market.duckdb"


def ensure_quant_api_on_path() -> Path:
    """Allow offline research fetchers/probes to reuse MeoZAdapter without co-locating code."""
    api_str = str(QUANT_API_ROOT)
    if api_str not in sys.path:
        sys.path.insert(0, api_str)
    return QUANT_API_ROOT


def resolve_input_xlsx(cli_path: str | Path | None = None) -> Path:
    """Resolve input pool Excel file via --input-file, PGC_RESEARCH_INPUT_XLSX, or latest research/datasets/*.xlsx."""
    if cli_path:
        p = Path(cli_path).expanduser().resolve()
        if not p.is_file():
            raise FileNotFoundError(f"Specified input Excel not found: {p}")
        return p

    env_path = os.environ.get("PGC_RESEARCH_INPUT_XLSX", "").strip()
    if env_path:
        p = Path(env_path).expanduser().resolve()
        if not p.is_file():
            raise FileNotFoundError(f"PGC_RESEARCH_INPUT_XLSX not found: {p}")
        return p

    candidates = sorted(DATASETS_DIR.glob("*.xlsx"), key=lambda x: x.name, reverse=True)
    if candidates:
        return candidates[0]

    raise FileNotFoundError(
        f"No .xlsx dataset found in {DATASETS_DIR}. Pass --input-file or set PGC_RESEARCH_INPUT_XLSX."
    )
