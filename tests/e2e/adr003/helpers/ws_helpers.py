"""Unified WebSocket helpers (in-process TestClient and live websockets.sync.client)."""

from __future__ import annotations

import json
import os
import queue
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from starlette.websockets import WebSocketDisconnect
from websockets.exceptions import ConnectionClosed

from helpers.server_harness import get_ws_intraday_url

_WS_CLOSE_EXCEPTIONS = (WebSocketDisconnect, ConnectionClosed, OSError, ValueError)


class WsSessionHandle:
    """Adapter normalizing TestClient WebSocketTestSession and websockets.sync.client."""

    def __init__(self, raw_ws: Any, *, is_live: bool) -> None:
        self._ws = raw_ws
        self._is_live = is_live

    def send_json(self, payload: dict[str, Any]) -> None:
        if self._is_live:
            self._ws.send(json.dumps(payload))
        else:
            self._ws.send_json(payload)

    def receive_json(self, timeout: float = 5.0) -> dict[str, Any]:
        """Receive one JSON frame with bounded timeout in both live and ASGI TestClient modes."""
        if self._is_live:
            raw = self._ws.recv(timeout=timeout)
            return json.loads(raw)

        result_queue: queue.Queue[tuple[bool, Any]] = queue.Queue(maxsize=1)

        def _reader() -> None:
            try:
                result_queue.put((True, self._ws.receive_json()))
            except BaseException as exc:  # noqa: BLE001
                result_queue.put((False, exc))

        reader_thread = threading.Thread(target=_reader, daemon=True)
        reader_thread.start()
        try:
            ok, payload = result_queue.get(timeout=timeout)
        except queue.Empty as exc:
            raise TimeoutError(f"Timed out after {timeout:.2f}s waiting for ASGI WebSocket JSON frame") from exc
        reader_thread.join(timeout=0.05)
        if ok:
            return payload
        raise payload

    def expect_force_logout(self, timeout: float = 6.0) -> dict[str, Any]:
        """Drain non-control frames until force_logout arrives, then verify socket closes cleanly."""
        deadline = time.monotonic() + timeout
        found_frame: dict[str, Any] | None = None

        while time.monotonic() < deadline:
            remaining = max(0.2, deadline - time.monotonic())
            try:
                msg = self.receive_json(timeout=remaining)
            except TimeoutError:
                break
            except _WS_CLOSE_EXCEPTIONS as exc:
                if found_frame is not None:
                    _assert_ws_close_code(exc)
                    return found_frame
                raise AssertionError(f"WebSocket closed before force_logout frame arrived: {exc!r}") from exc

            if isinstance(msg, dict) and msg.get("type") == "force_logout":
                found_frame = msg
                # Confirm the server closes the WebSocket right after sending force_logout
                for _ in range(2):
                    close_timeout = min(2.0, max(0.2, deadline - time.monotonic()))
                    try:
                        _ = self.receive_json(timeout=close_timeout)
                    except TimeoutError as exc:
                        raise AssertionError(
                            "Server sent force_logout frame but did not close WebSocket"
                        ) from exc
                    except _WS_CLOSE_EXCEPTIONS as exc:
                        _assert_ws_close_code(exc)
                        return found_frame
                raise AssertionError("Server sent force_logout frame but kept streaming frames without closing")

        raise AssertionError(f"Timed out after {timeout}s waiting for force_logout WebSocket frame")


def _assert_ws_close_code(exc: Exception) -> None:
    """Validate acceptable WebSocket close codes on revocation (4001/1008/1000)."""
    code = getattr(exc, "code", None)
    if code is None:
        rcvd = getattr(exc, "rcvd", None)
        code = getattr(rcvd, "code", None) if rcvd is not None else None
    if code is not None:
        assert code in (1000, 1005, 1008, 4001), f"Unexpected WS close code on revocation: {code}"


@contextmanager
def ws_connect_intraday(
    client: Any,
    *,
    token: str | None = None,
    cookie_token: str | None = None,
) -> Iterator[WsSessionHandle]:
    """Open /ws/v1/intraday-flash using either cookie auth or ?token= in both ASGI and live modes."""
    live_api = os.environ.get("PGC_E2E_API_URL", "").strip()
    if live_api:
        from websockets.sync.client import connect

        headers = {"Cookie": f"pgc_access_token={cookie_token}"} if cookie_token else None
        url = get_ws_intraday_url(live_api, token=None if cookie_token else token)
        with connect(url, additional_headers=headers, open_timeout=8) as ws:
            yield WsSessionHandle(ws, is_live=True)
        return

    path = "/ws/v1/intraday-flash"
    if token and not cookie_token:
        path = f"{path}?token={token}"
    headers = {"Cookie": f"pgc_access_token={cookie_token}"} if cookie_token else {}
    with client.websocket_connect(path, headers=headers) as ws:
        yield WsSessionHandle(ws, is_live=False)
