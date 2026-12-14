"""Cross-market research reads and member-owned studies."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.auth.owner import Owner
from app.config import Settings, get_settings
from app.domains.account import response_schemas as responses
from app.domains.market import reaction, studies, world
from app.domains.us_options import directory, earnings
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(tags=["market-research"])
DB = Annotated[DuckDBClient, Depends(get_db)]
Config = Annotated[Settings, Depends(get_settings)]


@router.get("/us/directory")
def lookup(
    db: DB,
    settings: Config,
    q: str = Query("", max_length=80),
    offset: int = Query(0, ge=0, le=105000),
    limit: int = Query(30, ge=1, le=80),
) -> directory.SearchResults:
    return directory.search(db, settings, q, offset, limit)


@router.get("/us/directory/{symbol}/history")
def read_history(
    symbol: str, owner: Owner, db: DB, settings: Config, cik: str = Query(pattern=r"^[0-9]{10}$")
) -> directory.IssuerArchive:
    return directory.historical(db, settings, symbol, cik)


@router.get("/us/earnings/{symbol}")
def financial_window(
    symbol: str,
    db: DB,
    settings: Config,
    at: datetime | None = None,
    accession: str | None = Query(default=None, pattern=r"^[0-9]{10}-[0-9]{2}-[0-9]{6}$"),
) -> earnings.Results:
    return earnings.read_earnings(db, settings, symbol, at, accession)


UsFilter = Annotated[str, Query(max_length=16, pattern=r"^[A-Za-z0-9.:-]*$")]
CnFilter = Annotated[str, Query(max_length=12, pattern=r"^([0-9]{6}\.(SH|SZ|BJ))?$")]


@router.get("/markets/world")
def global_board(db: DB, settings: Config) -> list[world.Asset]:
    return world.world(db, settings)


@router.get("/markets/links")
def bilateral(db: DB, settings: Config, us: UsFilter = "", cn: CnFilter = "") -> list[reaction.Dossier]:
    return reaction.mapping(db, settings, datetime.now(UTC), us, cn)


@router.get("/user/market-studies", response_model=responses.MarketStudyPage, response_model_exclude_unset=True)
def studies_list(
    owner: Owner,
    db: DB,
    settings: Config,
    us: UsFilter = "",
    cn: CnFilter = "",
    offset: int = Query(0, ge=0, le=100000),
) -> dict:
    return studies.list_studies(db, owner, settings, us=us.upper(), cn=cn, offset=offset)


@router.post("/user/market-studies", response_model=responses.MarketStudyReceipt, response_model_exclude_unset=True)
def record_study(body: studies.Change, owner: Owner, db: DB, settings: Config) -> dict:
    return studies.save(db, owner, settings, body)
