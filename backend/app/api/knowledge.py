"""Account-scoped access to the owner's master vision and plan status."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.services.knowledge_store import KnowledgeStore, knowledge_store_for

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


def get_knowledge_store() -> KnowledgeStore:
    return knowledge_store_for(str(settings.database_path))


class KnowledgeSummaryOut(BaseModel):
    slug: str
    title: str
    characters: int
    updated_at: str


class KnowledgeDocumentOut(BaseModel):
    slug: str
    title: str
    content: str
    updated_at: str


@router.get(
    "",
    response_model=list[KnowledgeSummaryOut],
    dependencies=[Depends(_no_store)],
)
def list_knowledge(
    store: KnowledgeStore = Depends(get_knowledge_store),
    user: AuthUser = Depends(get_current_user),
) -> list[KnowledgeSummaryOut]:
    """List the master documents available to this account."""
    return [
        KnowledgeSummaryOut(**row) for row in store.list_documents(user.id)
    ]


@router.get(
    "/{slug}",
    response_model=KnowledgeDocumentOut,
    dependencies=[Depends(_no_store)],
)
def read_knowledge(
    slug: str,
    store: KnowledgeStore = Depends(get_knowledge_store),
    user: AuthUser = Depends(get_current_user),
) -> KnowledgeDocumentOut:
    """Return one full master document for this account."""
    try:
        document = store.get_document(user.id, slug)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return KnowledgeDocumentOut(**document)
