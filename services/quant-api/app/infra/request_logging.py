"""Keep request query strings out of HTTP and socket connection records."""

from __future__ import annotations

import logging
import re

_QUERY = re.compile(r"""(/[^\s?"']*)\?[^\s"']*""")


def _path_only(value: object) -> object:
    return _QUERY.sub(r"\1", value) if isinstance(value, str) and "?" in value else value


class RequestPathFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        # AccessFormatter expects the original argument tuple, including the numeric status.
        record.msg = _path_only(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(_path_only(value) for value in record.args)
        elif isinstance(record.args, dict):
            record.args = {key: _path_only(value) for key, value in record.args.items()}
        return True


_path_filter = RequestPathFilter()


def configure_request_logging() -> None:
    for name in ("uvicorn.error", "uvicorn.access"):
        logging.getLogger(name).addFilter(_path_filter)
