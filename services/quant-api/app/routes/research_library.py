"""Private library, member-authored memory and validated methods."""

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query

from app.auth.owner import Owner
from app.domains.research import library, memory, methods
from app.domains.research import response_schemas as responses
from app.domains.strategy.notebook import Key
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/user/research", tags=["personal-research"])
Db = Annotated[DuckDBClient, Depends(get_db)]
Row = dict[str, Any]


@router.post("/search", response_model=list[responses.MaterialSummary], response_model_exclude_unset=True)
def find_materials(db: Db, owner: Owner, body: library.Search) -> list[Row]:
    return library.search(db, owner, body)


@router.get("/sources", response_model=list[responses.ImportSource], response_model_exclude_unset=True)
def import_sources(
    db: Db, owner: Owner, kind: Literal["clip", "note"], offset: int = Query(0, ge=0, le=1_000_000)
) -> list[Row]:
    return library.sources(db, owner, kind, offset)


@router.get("/materials/{key}/versions", response_model=list[responses.MaterialSummary], response_model_exclude_unset=True)
def material_versions(db: Db, owner: Owner, key: Key, before: int | None = Query(None, ge=1)) -> list[Row]:
    return library.versions_of(db, owner, key, before)


@router.get("/materials/{key}", response_model=responses.MaterialDetail, response_model_exclude_unset=True)
def get_material(db: Db, owner: Owner, key: Key, revision: int | None = Query(None, ge=1)) -> Row:
    return library.read(db, owner, key, revision)


@router.post("/materials", response_model=responses.MaterialDetail, response_model_exclude_unset=True)
def save_material(db: Db, owner: Owner, body: library.Material | library.Archive) -> Row:
    return library.save(db, owner, body)


@router.get("/memory", response_model=list[responses.MemoryEntry], response_model_exclude_unset=True)
def list_memory(db: Db, owner: Owner) -> list[Row]:
    return memory.entries(db, owner)


@router.post("/memory", response_model=list[responses.MemoryEntry], response_model_exclude_unset=True)
def edit_memory(db: Db, owner: Owner, body: memory.Statement | memory.Action) -> list[Row]:
    return memory.apply(db, owner, body)


@router.get("/methods", response_model=list[responses.MethodSummary], response_model_exclude_unset=True)
def my_methods(db: Db, owner: Owner, key: Key | None = None) -> list[Row]:
    return methods.history(db, owner, key)


@router.get("/methods/{key}", response_model=responses.MethodDetail, response_model_exclude_unset=True)
def method_detail(db: Db, owner: Owner, key: Key, revision: int = Query(ge=1)) -> Row:
    return methods.read(db, owner, library.Ref(key=key, revision=revision))


@router.post("/methods/check", response_model=responses.StudyResult, response_model_exclude_unset=True)
def verify_method(db: Db, owner: Owner, body: methods.Proposal) -> Row:
    return methods.verify(db, owner, body)


@router.post("/methods", response_model=responses.MethodSummary, response_model_exclude_unset=True)
def save_method(db: Db, owner: Owner, body: methods.Adopt | methods.Disable) -> Row:
    return methods.record(db, owner, body)
