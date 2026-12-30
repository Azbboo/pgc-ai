"""Only unfrozen computations follow the process setting."""

import os

RULES_VERSION = "auction-v6.0"
RULES = {"v5": "auction-v5", "v6": RULES_VERSION}


def scorer_version():
    version = os.environ.get("AUCTION_SCORER_VERSION", "v6")
    if version not in RULES:
        raise ValueError("AUCTION_SCORER_VERSION must be v5 or v6")
    return version


def short_key(kind, td):
    version = scorer_version()
    return f"pgc:auction:{kind}:{version}:{RULES[version]}:{td}"
