"""Settle one interactive answer after the last response byte. A disconnect releases the hold."""

from __future__ import annotations

from typing import Any

import anyio
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.config import Settings
from app.domains.copilot.metering import AiCreditReservation, finalize_ai_usage, set_active_ai_reservation
from app.storage.duckdb_client import DuckDBClient

SCOPE_KEY = "pgc.usage.receipts"


def attach(
    scope: Scope, reservation: AiCreditReservation, db: DuckDBClient | None, settings: Settings
) -> None:
    if SCOPE_KEY in scope:
        reservation.deferred = True
        scope[SCOPE_KEY].append((reservation, db, settings))


def finish(items: list[tuple[AiCreditReservation, DuckDBClient | None, Settings]], delivered: bool) -> None:
    for reservation, db, settings in items:
        if reservation.finalized:
            continue
        result: dict[str, Any] = dict(reservation.delivery or {})
        reservation.deferred = False
        reservation.delivery = None
        if not result or not delivered:
            result["status_str"] = "ERROR"
        finalize_ai_usage(db, reservation, settings=settings, **result)


class AnswerSettlement:
    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        scope[SCOPE_KEY] = []
        ok = complete = False

        async def response(message: Message) -> None:
            nonlocal ok, complete
            await send(message)
            if message["type"] == "http.response.start":
                ok = 200 <= message["status"] < 300
            if message["type"] == "http.response.body" and not message.get("more_body"):
                complete = True

        try:
            await self.app(scope, receive, response)
        finally:
            try:
                items = scope.pop(SCOPE_KEY)
                if items:
                    with anyio.CancelScope(shield=True):
                        await anyio.to_thread.run_sync(finish, items, ok and complete)
            finally:
                set_active_ai_reservation(None)
