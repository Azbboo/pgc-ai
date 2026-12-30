"""V5 remains decodable, but no process setting enables new V5 scoring."""

import logging
import os
from threading import Lock

RULES_VERSION = "auction-v6.0"
RULES = {"v5": "auction-v5", "v6": RULES_VERSION}
_warning_lock = Lock()
_warned = False


def _resolve(version):
    global _warned
    if version not in RULES:
        raise ValueError("AUCTION_SCORER_VERSION must be v5 or v6")
    if version == "v5":
        with _warning_lock:
            if not _warned:
                logging.getLogger(__name__).warning("AUCTION_SCORER_VERSION=v5 已废弃停用，实时计算强制使用 v6")
                _warned = True
    return "v6"


def scorer_version():
    return _resolve(os.environ.get("AUCTION_SCORER_VERSION", "v6"))


def short_key(kind, td):
    version = scorer_version()
    return f"pgc:auction:{kind}:{version}:{RULES[version]}:{td}"
