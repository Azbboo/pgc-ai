"""Authenticated, owner-scoped portfolios and US trade reviews."""

from typing import Annotated, Any

from fastapi import APIRouter, Depends

from app.auth.owner import Owner
from app.config import Settings, get_settings
from app.domains.account import books, capital_summary
from app.domains.us_options import executions
from app.domains.us_options.execution_inputs import JournalChange
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/user", tags=["personal-capital"])
DB = Annotated[DuckDBClient, Depends(get_db)]
Config = Annotated[Settings, Depends(get_settings)]


@router.get("/capital")
def read_books(owner: Owner, db: DB) -> dict[str, Any]:
    return books.catalog(db, owner)


@router.post("/capital")
def save_book(body: books.BookChange, owner: Owner, db: DB) -> dict[str, Any]:
    return books.save_book(db, owner, body)


@router.get("/capital/summary")
def portfolio_summary(owner: Owner, db: DB, cfg: Config) -> dict[str, Any]:
    return capital_summary.summary(db, owner, cfg)


@router.get("/us-trades")
def read_us(owner: Owner, db: DB, cfg: Config, book_id: books.BookId = "main") -> dict[str, Any]:
    return executions.state(db, owner, book_id, cfg)


@router.post("/us-trades")
def change_us(body: JournalChange, owner: Owner, db: DB, cfg: Config) -> dict[str, Any]:
    return executions.state(db, owner, body.book_id, cfg, body)
