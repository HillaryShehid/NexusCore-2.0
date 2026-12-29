"""Owner-only account and chat review.

Every route is read only, and the admin check runs before any query. No query
selects a password hash or a provider key payload, so neither can be returned.
"""

from __future__ import annotations

from contextlib import closing
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, current_user_or_none, get_user_store
from app.api.built_sites import (
    BuiltSiteOut,
    CostApprovalIn,
    _ensure_checked,
    publish_site_now,
)
from app.db import LOCAL_OWNER_NAME, connect, name_from_email
from app.services.auth_store import UserStore
from app.services.built_site_store import BuiltSiteStore
from app.services.memory_store import MemoryStore
from app.services.money_guard import MAX_LIMIT_CENTS, MoneyGuard
from app.services.site_review import (
    NO_CUSTOMER,
    SiteLessonStore,
    build_site_review,
)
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
    free_only: bool = False
    jobs: list[MoneyJobOut]


class MoneyLimitsIn(BaseModel):
    monthly_limit_cents: int | None = Field(
        default=None, ge=0, le=MAX_LIMIT_CENTS
    )
    job_limit_cents: int | None = Field(default=None, ge=0, le=MAX_LIMIT_CENTS)
    free_only: bool | None = None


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
        free_only=payload.free_only,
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


class SiteReviewOut(BaseModel):
    site_id: str
    title: str
    kind: str
    customer: str
    site_type: str
    guide_passed: bool
    guide_applicable: bool = True
    guide_missing: list[str] = Field(default_factory=list)
    design_taste: dict[str, Any] = Field(default_factory=dict)
    owner_approved: bool = False
    owner_approved_at: str | None = None
    published: bool = False
    publish_status: str = ""
    updated_at: str = ""


class SiteRejectIn(BaseModel):
    lesson: str = Field(default="", max_length=2000)


class SiteLessonOut(BaseModel):
    id: int
    site_id: str
    site_name: str
    customer: str = ""
    site_type: str = ""
    guide_passed: bool = False
    guide_missing: list[str] = Field(default_factory=list)
    lesson: str
    day: str
    created_at: str


class SiteRejectOut(BaseModel):
    site: BuiltSiteOut
    lesson: SiteLessonOut


def _owned_site(
    store: UserStore, site_id: str, admin_id: str, *, ready_only: bool = False
) -> tuple[BuiltSiteStore, dict]:
    site_store = BuiltSiteStore(store.path)
    site = site_store.get(site_id, admin_id)
    if site is None:
        raise HTTPException(status_code=404, detail="That site is not in your account.")
    if ready_only and site.get("status") != "ready":
        raise HTTPException(
            status_code=409, detail="Only a finished site can be reviewed."
        )
    return site_store, site


@router.get("/site-reviews/{site_id}", response_model=SiteReviewOut)
def get_site_review(
    site_id: str,
    admin: AuthUser = Depends(get_admin_user),
    store: UserStore = Depends(get_user_store),
) -> SiteReviewOut:
    _site_store, site = _owned_site(store, site_id, admin.id, ready_only=True)
    info = build_site_review(store.path, admin.id, site)
    return SiteReviewOut(
        site_id=info["site_id"],
        title=info["title"],
        kind=info["kind"],
        customer=info["customer"],
        site_type=info["site_type"],
        guide_passed=info["guide_passed"],
        guide_applicable=info["guide_applicable"],
        guide_missing=info["guide_missing"],
        design_taste=info.get("design_taste") or {},
        owner_approved=info["owner_approved"],
        owner_approved_at=info["owner_approved_at"],
        published=info["published"],
        publish_status=info["publish_status"],
        updated_at=info["updated_at"],
    )


@router.post("/site-reviews/{site_id}/approve", response_model=BuiltSiteOut)
def approve_site_review(
    site_id: str,
    payload: CostApprovalIn | None = None,
    admin: AuthUser = Depends(get_admin_user),
    store: UserStore = Depends(get_user_store),
) -> BuiltSiteOut:
    site_store, site = _owned_site(store, site_id, admin.id, ready_only=True)
    if site.get("published") and site.get("owner_approved"):
        return BuiltSiteOut(**site)
    site_store.set_approval(site_id, admin.id, approved=True, approved_by=admin.id)
    current = site_store.get(site_id, admin.id)
    if current is None:  # pragma: no cover - approval just read the row
        raise HTTPException(status_code=404, detail="That site is not in your account.")
    current = _ensure_checked(site_store, current, admin.id)
    result = publish_site_now(
        site_store, current, admin.id, bool(payload and payload.approve_cost)
    )
    return BuiltSiteOut(**result)


@router.post("/site-reviews/{site_id}/reject", response_model=SiteRejectOut)
def reject_site_review(
    site_id: str,
    payload: SiteRejectIn,
    admin: AuthUser = Depends(get_admin_user),
    store: UserStore = Depends(get_user_store),
) -> SiteRejectOut:
    site_store, site = _owned_site(store, site_id, admin.id, ready_only=True)
    if site.get("published"):
        raise HTTPException(
            status_code=409, detail="Unpublish the site before rejecting it."
        )
    lesson_text = payload.lesson.replace("\x00", "").strip()
    if not lesson_text:
        raise HTTPException(
            status_code=422, detail="Write what was wrong before rejecting the site."
        )
    info = build_site_review(store.path, admin.id, site)
    site_store.set_approval(site_id, admin.id, approved=False)
    lesson = SiteLessonStore(store.path).add_lesson(
        admin.id,
        site=site,
        customer="" if info["customer"] == NO_CUSTOMER else info["customer"],
        customer_key=info["customer_key"],
        site_type=info["site_type"],
        site_type_key=info["site_type_key"],
        guide=info["guide"],
        lesson=lesson_text,
    )
    updated = site_store.get(site_id, admin.id) or site
    return SiteRejectOut(site=BuiltSiteOut(**updated), lesson=SiteLessonOut(**lesson))


@router.get("/site-lessons", response_model=list[SiteLessonOut])
def list_site_lessons(
    admin: AuthUser = Depends(get_admin_user),
    store: UserStore = Depends(get_user_store),
) -> list[SiteLessonOut]:
    rows = SiteLessonStore(store.path).list_lessons(admin.id)
    return [SiteLessonOut(**row) for row in rows]


@router.delete("/site-lessons/{lesson_id}", status_code=204)
def delete_site_lesson(
    lesson_id: int,
    admin: AuthUser = Depends(get_admin_user),
    store: UserStore = Depends(get_user_store),
) -> Response:
    if not SiteLessonStore(store.path).delete_lesson(admin.id, lesson_id):
        raise HTTPException(status_code=404, detail="That lesson was not found.")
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
