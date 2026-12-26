"""Account backup export and restore endpoints.

Each signed-in account can export its own workspace as a JSON file and restore
that file later. Backups hold no passwords, sessions or API keys. Restore is
scoped to the same account and runs in one transaction.
"""

from __future__ import annotations

from functools import lru_cache

from fastapi import APIRouter, Body, Depends, HTTPException, Response
from pydantic import BaseModel

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.services.backup_store import BackupError, BackupStore

router = APIRouter(prefix="/backup", tags=["backup"])


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


@lru_cache(maxsize=4)
def _store_for(path: str) -> BackupStore:
    return BackupStore(path)


def get_backup_store() -> BackupStore:
    return _store_for(settings.database_path)


class RestoreOut(BaseModel):
    account_id: str
    restored_at: str
    replaced_existing: bool
    counts: dict[str, int]
    message: str


@router.get("/export")
def export_backup(
    response: Response,
    user: AuthUser = Depends(get_current_user),
    store: BackupStore = Depends(get_backup_store),
) -> dict:
    _no_store(response)
    return store.export_account(user.id)


@router.post("/restore", response_model=RestoreOut)
def restore_backup(
    response: Response,
    backup: dict = Body(...),
    user: AuthUser = Depends(get_current_user),
    store: BackupStore = Depends(get_backup_store),
) -> RestoreOut:
    _no_store(response)
    try:
        result = store.restore_account(user.id, backup)
    except BackupError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    counts = result["counts"]
    parts = [
        f"{counts['conversations']} {'conversation' if counts['conversations'] == 1 else 'conversations'}",
        f"{counts['messages']} {'message' if counts['messages'] == 1 else 'messages'}",
        f"{counts['memories']} {'memory' if counts['memories'] == 1 else 'memories'}",
        f"{counts['reminders']} {'reminder' if counts['reminders'] == 1 else 'reminders'}",
        f"{counts['pastes']} {'paste' if counts['pastes'] == 1 else 'pastes'}",
        f"{counts['personal_notes']} {'note' if counts['personal_notes'] == 1 else 'notes'}",
        f"{counts['goals']} {'goal' if counts['goals'] == 1 else 'goals'}",
    ]
    return RestoreOut(
        **result,
        message="Restored: " + ", ".join(parts) + ". The previous copy in the backup tables was replaced.",
    )
