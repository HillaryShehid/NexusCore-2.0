"""Owner-only account and chat review.

Every route is read only, and the admin check runs before any query. No query
selects a password hash or a provider key payload, so neither can be returned.
"""

from __future__ import annotations

from contextlib import closing

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, current_user_or_none, get_user_store
from app.db import LOCAL_OWNER_NAME, connect, name_from_email
from app.services.auth_store import UserStore
from app.services.memory_store import MemoryStore
from app.services.money_guard import MAX_LIMIT_CENTS, MoneyGuard
from app.services.watch_mode import WatchError, WatchStore


def _no_store(response: Response) -> None:
    """These responses hold every account's email and chat text."""
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(
    prefix="/admin", tags=["admin"], dependencies=[Depends(_no_store)]
)

ACCOUNTS_SQL = """
SELECT u.id, u.name, u.email, u.created_at,
       (SELECT COUNT(*) FROM conversations c WHERE c.user_id = u.id)
           AS conversations,
       (SELECT COUNT(*) FROM messages m
            JOIN conversations c ON c.id = m.conversation_id
            WHERE c.user_id = u.id) AS messages,
       (SELECT COUNT(*) FROM reminders r WHERE r.user_id = u.id) AS reminders,
       (SELECT COUNT(*) FROM memories m WHERE m.user_id = u.id) AS memories
FROM users u
ORDER BY u.created_at DESC, u.id DESC
"""

CONVERSATIONS_SQL = """
SELECT c.id, c.title, c.created_at,
       (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id)
           AS message_count
FROM conversations c
WHERE c.user_id = ?
ORDER BY c.updated_at DESC, c.id DESC
"""

MESSAGES_SQL = """
SELECT id, role, content, created_at
FROM messages
WHERE conversation_id = ?
ORDER BY id ASC
"""


class AdminAccount(BaseModel):
    id: str
    name: str
    email: str | None = None
    created_at: str
    conversations: int
    messages: int
    reminders: int
    memories: int


class AdminConversation(BaseModel):
    id: str
    title: str
    created_at: str
    message_count: int


class AdminMessage(BaseModel):
    id: int
    role: str
    content: str
    created_at: str


class MemoryPersonCount(BaseModel):
    id: str
    label: str
    memories: int


class AdminMemoryState(BaseModel):
    enabled: bool
    people: list[MemoryPersonCount]


def get_admin_user(
    user: AuthUser | None = Depends(current_user_or_none),
) -> AuthUser:
    """Refuse the owner view to everyone except the admin, even without a session."""
    if user is None or not user.is_admin:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the owner can open this view.",
        )
    return user


MEMORY_PEOPLE_SQL = """
SELECT u.id, u.name, u.email,
       (SELECT COUNT(*) FROM memories m WHERE m.user_id = u.id) AS memories
FROM users u
ORDER BY u.created_at DESC, u.id DESC
"""


def _memory_state(store: UserStore) -> AdminMemoryState:
    memories = MemoryStore(store.path)
    with closing(connect(store.path)) as connection:
        rows = connection.execute(MEMORY_PEOPLE_SQL).fetchall()
    people = [
        MemoryPersonCount(
            id=row["id"],
            label=row["name"] or name_from_email(row["email"]) or LOCAL_OWNER_NAME,
            memories=int(row["memories"]),
        )
        for row in rows
    ]
    return AdminMemoryState(enabled=memories.global_enabled(), people=people)


class MemoryToggleIn(BaseModel):
    enabled: bool


class MoneyJobOut(BaseModel):
    id: int
    kind: str
    label: str
    estimate_cents: int
    actual_cents: int | None = None
    cost_cents: int
    service: str = ""
    status: str
    failed: bool = False
    error: str = ""
    day: str
    started_at: str
    finished_at: str = ""
    created_at: str


class AdminMoneyState(BaseModel):
    month: str
    monthly_limit_cents: int
    job_limit_cents: int
    spent_cents: int
    left_cents: int
    jobs: list[MoneyJobOut]


class MoneyLimitsIn(BaseModel):
    monthly_limit_cents: int | None = Field(
        default=None, ge=0, le=MAX_LIMIT_CENTS
    )
    job_limit_cents: int | None = Field(default=None, ge=0, le=MAX_LIMIT_CENTS)


@router.get("/money", response_model=AdminMoneyState)
def get_money_state(
    admin: AuthUser = Depends(get_admin_user),
    store: UserStore = Depends(get_user_store),
) -> AdminMoneyState:
    return AdminMoneyState(**MoneyGuard(store.path).state())


@router.put("/money", response_model=AdminMoneyState)
def set_money_state(
    payload: MoneyLimitsIn,
    admin: AuthUser = Depends(get_admin_user),
    store: UserStore = Depends(get_user_store),
) -> AdminMoneyState:
    state = MoneyGuard(store.path).set_limits(
        monthly_limit_cents=payload.monthly_limit_cents,
        job_limit_cents=payload.job_limit_cents,
    )
    return AdminMoneyState(**state)


class WatchIn(BaseModel):
    kind: str = Field(min_length=1, max_length=20)
    value: str = Field(default="", max_length=2048)
    name: str = Field(default="", max_length=120)
    interval: str = Field(default="1h", max_length=20)


class WatchToggleIn(BaseModel):
    enabled: bool


class WatchOut(BaseModel):
    id: int
    kind: str
    name: str
    value: str
    interval: str
    enabled: bool
    paused: bool = False
    baseline_set: bool = False
    last_checked_at: str = ""
    last_changed_at: str = ""
    last_change_text: str = ""
    last_error: str = ""
    failure_count: int = 0
    created_at: str
    updated_at: str = ""


@router.get("/watches", response_model=list[WatchOut])
def list_watches(
    admin: AuthUser = Depends(get_admin_user),
    store: UserStore = Depends(get_user_store),
) -> list[WatchOut]:
    return [
        WatchOut(**row)
        for row in WatchStore(store.path).list_watches(admin.id)
    ]


@router.post("/watches", response_model=WatchOut, status_code=201)
def add_watch(
    payload: WatchIn,
    admin: AuthUser = Depends(get_admin_user),
    store: UserStore = Depends(get_user_store),
) -> WatchOut:
    try:
        row = WatchStore(store.path).add_watch(
            admin.id,
            kind=payload.kind,
            value=payload.value,
            name=payload.name,
            interval=payload.interval,
        )
    except WatchError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return WatchOut(**row)


@router.patch("/watches/{watch_id}", response_model=WatchOut)
def toggle_watch(
    watch_id: int,
    payload: WatchToggleIn,
    admin: AuthUser = Depends(get_admin_user),
    store: UserStore = Depends(get_user_store),
) -> WatchOut:
    row = WatchStore(store.path).set_enabled(watch_id, admin.id, payload.enabled)
    if row is None:
        raise HTTPException(status_code=404, detail="That watch is not in your account.")
    return WatchOut(**row)


@router.delete("/watches/{watch_id}", status_code=204)
def remove_watch(
    watch_id: int,
    admin: AuthUser = Depends(get_admin_user),
    store: UserStore = Depends(get_user_store),
) -> Response:
    if not WatchStore(store.path).delete_watch(watch_id, admin.id):
        raise HTTPException(status_code=404, detail="That watch is not in your account.")
    return Response(status_code=204)


@router.get("/memory", response_model=AdminMemoryState)
def get_memory_state(
    admin: AuthUser = Depends(get_admin_user),
    store: UserStore = Depends(get_user_store),
) -> AdminMemoryState:
    return _memory_state(store)


@router.put("/memory", response_model=AdminMemoryState)
def set_memory_state(
    payload: MemoryToggleIn,
    admin: AuthUser = Depends(get_admin_user),
    store: UserStore = Depends(get_user_store),
) -> AdminMemoryState:
    MemoryStore(store.path).set_global_enabled(payload.enabled)
    return _memory_state(store)


@router.get("/accounts", response_model=list[AdminAccount])
def list_accounts(
    admin: AuthUser = Depends(get_admin_user),
    store: UserStore = Depends(get_user_store),
) -> list[AdminAccount]:
    with closing(connect(store.path)) as connection:
        rows = connection.execute(ACCOUNTS_SQL).fetchall()
    return [
        AdminAccount(
            id=row["id"],
            name=row["name"] or name_from_email(row["email"]) or LOCAL_OWNER_NAME,
            email=row["email"],
            created_at=row["created_at"],
            conversations=int(row["conversations"]),
            messages=int(row["messages"]),
            reminders=int(row["reminders"]),
            memories=int(row["memories"]),
        )
        for row in rows
    ]


@router.get(
    "/accounts/{user_id}/conversations",
    response_model=list[AdminConversation],
)
def list_account_conversations(
    user_id: str,
    admin: AuthUser = Depends(get_admin_user),
    store: UserStore = Depends(get_user_store),
) -> list[AdminConversation]:
    with closing(connect(store.path)) as connection:
        if connection.execute(
            "SELECT 1 FROM users WHERE id = ?", (user_id,)
        ).fetchone() is None:
            raise HTTPException(status_code=404, detail="Account not found.")
        rows = connection.execute(CONVERSATIONS_SQL, (user_id,)).fetchall()
    return [
        AdminConversation(
            id=row["id"],
            title=row["title"],
            created_at=row["created_at"],
            message_count=int(row["message_count"]),
        )
        for row in rows
    ]


@router.get(
    "/conversations/{conversation_id}/messages",
    response_model=list[AdminMessage],
)
def list_conversation_messages(
    conversation_id: str,
    admin: AuthUser = Depends(get_admin_user),
    store: UserStore = Depends(get_user_store),
) -> list[AdminMessage]:
    with closing(connect(store.path)) as connection:
        if connection.execute(
            "SELECT 1 FROM conversations WHERE id = ?", (conversation_id,)
        ).fetchone() is None:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        rows = connection.execute(
            MESSAGES_SQL, (conversation_id,)
        ).fetchall()
    return [
        AdminMessage(
            id=int(row["id"]),
            role=row["role"],
            content=row["content"],
            created_at=row["created_at"],
        )
        for row in rows
    ]
