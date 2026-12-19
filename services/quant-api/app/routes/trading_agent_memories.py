"""Personal memory confirmations."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.auth.security import AuthUser, get_current_user
from app.domains.trading_agent.advisor_v2_actions import MemoryDraft
from app.domains.trading_agent.ledger_memory_service import delete_memory, save_memory
from app.storage.duckdb_client import DuckDBClient, get_db

router = APIRouter(prefix="/trading-agent/memories")


def require_current_user(user: AuthUser = Depends(get_current_user)) -> AuthUser:
    if not user.user_id or user.user_id == "user-demo-trader":
        raise HTTPException(403, "请先登录个人账户")
    return user


class SavedMemory(MemoryDraft):
    memory_id: str
    scope: str
    is_active: bool


class DeletedMemory(BaseModel):
    memory_id: str
    deleted: bool


@router.post("", response_model=SavedMemory)
def confirm_memory(
    body: MemoryDraft, user: AuthUser = Depends(require_current_user), db: DuckDBClient = Depends(get_db)
):
    return save_memory(db, user.user_id, body)


@router.delete("/{memory_id}", response_model=DeletedMemory)
def remove_memory(
    memory_id: str, user: AuthUser = Depends(require_current_user), db: DuckDBClient = Depends(get_db)
):
    return delete_memory(db, user.user_id, memory_id)
