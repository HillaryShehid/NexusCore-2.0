"""Nexus Business API: companies, calls, follow-ups, payments, and team.

All routes live under /api/business and are scoped to the signed-in owner
account by the shared auth dependency.
"""

from __future__ import annotations

from contextlib import contextmanager
from functools import lru_cache
from typing import Any, Iterator, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.services.business_foundation_store import (
    BusinessConflict,
    BusinessFoundationStore,
    BusinessNotFound,
)
from app.services.call_sheets import (
    DoNotCallError,
    build_call_sheet,
    list_call_sheets,
    save_call_sheet_outcome,
)
from app.services.quote_intake import start_quote_processing

def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


router = APIRouter(
    prefix="/business",
    tags=["business"],
    dependencies=[Depends(get_current_user), Depends(_no_store)],
)

CompanyStatus = Literal["new", "interested", "call_booked", "sold", "lost"]
WebsiteStatus = Literal["none", "old", "needs_work"]
CallOutcome = Literal[
    "no_answer",
    "decision_maker_reached",
    "interested",
    "not_interested",
    "follow_up",
    "sold",
]
PaymentStatus = Literal["expected", "invoiced", "paid"]
QuoteStatus = Literal["new", "replied", "draft_started"]
QuoteNotificationStatus = Literal["pending", "sent", "failed"]
QuoteReplyStatus = Literal["pending", "sent", "failed"]
QuoteDraftStatus = Literal["pending", "started", "failed"]


@lru_cache(maxsize=4)
def _store_for(path: str) -> BusinessFoundationStore:
    return BusinessFoundationStore(path)


def get_business_store() -> BusinessFoundationStore:
    return _store_for(settings.database_path)


@contextmanager
def _errors() -> Iterator[None]:
    try:
        yield
    except BusinessConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except BusinessNotFound as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# ----------------------------------------------------------------- responses
class TeamFollowUpOut(BaseModel):
    company_id: str
    company_name: str
    due_date: str
    overdue: bool
    outcome: CallOutcome


class TeamOut(BaseModel):
    id: str
    name: str
    email: str
    created_at: str
    updated_at: str
    open_follow_up_count: int = 0
    open_follow_ups: list[TeamFollowUpOut] = Field(default_factory=list)


class CompanyOut(BaseModel):
    id: str
    company_name: str
    location: str = ""
    services: str = ""
    website_status: WebsiteStatus = "none"
    social_google: str = ""
    social_instagram: str = ""
    social_facebook: str = ""
    phone: str = ""
    email: str = ""
    source: str = ""
    status: CompanyStatus = "new"
    assigned_to: str | None = None
    assigned_to_name: str | None = None
    notes: str = ""
    research_profile: dict[str, Any] = Field(default_factory=dict)
    accepted_price_cents: int | None = None
    accepted_price_note: str = ""
    accepted_price_currency: str = "CAD"
    accepted_price_at: str | None = None
    created_at: str
    last_touched_at: str
    call_count: int = 0
    last_called_at: str | None = None
    next_follow_up: str | None = None
    follow_up_overdue: bool = False


class ChecklistIn(BaseModel):
    contacted: bool = False
    decision_maker_reached: bool = False
    interested: bool = False
    price_discussed: bool = False
    follow_up_required: bool = False
    sold: bool = False


class CallOut(BaseModel):
    id: str
    company_id: str
    company_name: str = ""
    company_status: CompanyStatus | None = None
    caller_id: str | None = None
    caller_name: str = ""
    called_at: str
    outcome: CallOutcome
    notes: str = ""
    next_follow_up: str | None = None
    checklist: ChecklistIn
    created_at: str


class FollowUpOut(BaseModel):
    company_id: str
    company_name: str
    company_status: CompanyStatus
    caller_id: str | None = None
    caller_name: str
    last_caller_name: str
    outcome: CallOutcome
    due_date: str
    overdue: bool
    days_overdue: int


class PaymentOut(BaseModel):
    id: str
    company_id: str
    company_name: str = ""
    project_name: str
    amount_cents: int
    status: PaymentStatus
    payment_date: str
    note: str = ""
    created_at: str
    updated_at: str


class RevenueOut(BaseModel):
    month: str
    last_month: str
    this_month_cents: int
    last_month_cents: int
    unpaid_cents: int
    expected_cents: int
    invoiced_cents: int


class LeadOut(BaseModel):
    id: str
    company_name: str
    location: str = ""
    status: CompanyStatus
    assigned_to: str | None = None
    assigned_to_name: str | None = None
    created_at: str
    last_touched_at: str


class PipelineOut(BaseModel):
    new: int = 0
    interested: int = 0
    call_booked: int = 0
    sold: int = 0
    lost: int = 0
    total: int = 0


class DashboardOut(BaseModel):
    today: str
    month: str
    due_follow_ups: list[FollowUpOut]
    overdue_follow_up_count: int
    new_leads_no_call: list[LeadOut]
    unpaid_payments: list[PaymentOut]
    pipeline: PipelineOut
    revenue: RevenueOut
    team: list[TeamOut]


class QuoteActivityOut(BaseModel):
    at: str
    action: str
    detail: str = ""
    status: Literal["ok", "failed", "info"] = "ok"


class QuoteOut(BaseModel):
    id: str
    company_id: str | None = None
    company_name: str = ""
    name: str
    email: str
    business_name: str
    need: str
    budget: str = ""
    phone: str = ""
    status: QuoteStatus = "new"
    notification_status: QuoteNotificationStatus = "pending"
    notification_error: str = ""
    notification_message_id: str = ""
    reply_status: QuoteReplyStatus = "pending"
    reply_error: str = ""
    reply_body: str = ""
    reply_message_id: str = ""
    draft_status: QuoteDraftStatus = "pending"
    draft_error: str = ""
    built_site_id: str | None = None
    built_site_draft: bool = False
    source: str = "tzhhmsites quote form"
    price_status: Literal["pending", "ready", "failed"] = "pending"
    price_recommended_cents: int | None = None
    price_low_cents: int | None = None
    price_high_cents: int | None = None
    price_currency: str = "CAD"
    price_reasons: list[str] = Field(default_factory=list)
    price_confidence: str = ""
    price_confidence_note: str = ""
    price_scope: dict[str, Any] = Field(default_factory=dict)
    price_error: str = ""
    price_source: str = ""
    price_suggested_at: str | None = None
    accepted_price_cents: int | None = None
    accepted_price_note: str = ""
    accepted_price_at: str | None = None
    activity: list[QuoteActivityOut] = Field(default_factory=list)
    created_at: str
    updated_at: str


# ------------------------------------------------------------------- payloads
class TeamCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(default="", max_length=200)


class TeamUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    email: str | None = Field(default=None, max_length=200)


class CompanyCreate(BaseModel):
    company_name: str = Field(min_length=1, max_length=160)
    location: str | None = Field(default=None, max_length=200)
    services: str | None = Field(default=None, max_length=1000)
    website_status: WebsiteStatus = "none"
    social_google: str | None = Field(default=None, max_length=500)
    social_instagram: str | None = Field(default=None, max_length=500)
    social_facebook: str | None = Field(default=None, max_length=500)
    phone: str | None = Field(default=None, max_length=80)
    email: str | None = Field(default=None, max_length=200)
    source: str | None = Field(default=None, max_length=160)
    status: CompanyStatus = "new"
    assigned_to: str | None = Field(default=None, max_length=64)
    notes: str | None = Field(default=None, max_length=10_000)
    research_profile: dict[str, Any] = Field(default_factory=dict)


class CompanyUpdate(BaseModel):
    company_name: str | None = Field(default=None, min_length=1, max_length=160)
    location: str | None = Field(default=None, max_length=200)
    services: str | None = Field(default=None, max_length=1000)
    website_status: WebsiteStatus | None = None
    social_google: str | None = Field(default=None, max_length=500)
    social_instagram: str | None = Field(default=None, max_length=500)
    social_facebook: str | None = Field(default=None, max_length=500)
    phone: str | None = Field(default=None, max_length=80)
    email: str | None = Field(default=None, max_length=200)
    source: str | None = Field(default=None, max_length=160)
    status: CompanyStatus | None = None
    assigned_to: str | None = Field(default=None, max_length=64)
    notes: str | None = Field(default=None, max_length=10_000)
    research_profile: dict[str, Any] | None = None


class CallCreate(BaseModel):
    company_id: str = Field(min_length=1, max_length=64)
    caller_id: str | None = Field(default=None, max_length=64)
    caller_name: str | None = Field(default=None, max_length=120)
    called_at: str | None = Field(default=None, max_length=40)
    outcome: CallOutcome
    notes: str | None = Field(default=None, max_length=4000)
    next_follow_up: str | None = Field(default=None, max_length=10)
    checklist: ChecklistIn | None = None


class PaymentCreate(BaseModel):
    company_id: str = Field(min_length=1, max_length=64)
    project_name: str = Field(min_length=1, max_length=200)
    amount_cents: int = Field(ge=0, le=10**12)
    status: PaymentStatus = "expected"
    payment_date: str = Field(min_length=1, max_length=10)
    note: str | None = Field(default=None, max_length=2000)


class PaymentUpdate(BaseModel):
    company_id: str | None = Field(default=None, min_length=1, max_length=64)
    project_name: str | None = Field(default=None, min_length=1, max_length=200)
    amount_cents: int | None = Field(default=None, ge=0, le=10**12)
    status: PaymentStatus | None = None
    payment_date: str | None = Field(default=None, min_length=1, max_length=10)
    note: str | None = Field(default=None, max_length=2000)


class QuotePriceAccept(BaseModel):
    amount_cents: int = Field(ge=0, le=10**12)
    note: str = Field(default="", max_length=2000)


CallSheetOutcome = Literal["interested", "not_now", "do_not_call"]


class CallSheetOut(BaseModel):
    company_id: str
    company_name: str
    contact_name: str = ""
    phone: str = ""
    source: str = ""
    status: str = "new"
    site_built: bool = False
    site_status: str = ""
    site_title: str = ""
    site_url: str = ""
    price_quoted: str = ""
    price_quoted_cents: int | None = None
    last_message: str = ""
    last_message_day: str = ""
    last_contact_day: str = ""
    next_step: str = ""
    next_call_date: str = ""
    call_sheet_outcome: str = ""
    call_sheet_note: str = ""
    talking_points: list[str] = Field(default_factory=list)


class CallSheetListItemOut(BaseModel):
    company_id: str
    company_name: str
    last_contact_day: str = ""
    next_step: str = ""
    source: str = ""
    status: str = "new"
    priority: int = 2
    next_call_date: str = ""


class HiddenCallSheetOut(BaseModel):
    company_id: str
    company_name: str
    reason: str = ""
    marked_at: str = ""


class CallSheetListOut(BaseModel):
    items: list[CallSheetListItemOut] = Field(default_factory=list)
    hidden: list[HiddenCallSheetOut] = Field(default_factory=list)


class CallSheetOutcomeIn(BaseModel):
    outcome: CallSheetOutcome
    note: str = Field(default="", max_length=500)
    next_date: str | None = Field(default=None, max_length=10)


class CallSheetOutcomeOut(BaseModel):
    do_not_call: bool = False
    hidden_reason: str = ""
    sheet: CallSheetOut | None = None


# ----------------------------------------------------------------- endpoints
@router.get("/team", response_model=list[TeamOut])
def list_team(
    today: str | None = Query(default=None, max_length=10),
    user: AuthUser = Depends(get_current_user),
    store: BusinessFoundationStore = Depends(get_business_store),
) -> list[TeamOut]:
    with _errors():
        return [TeamOut(**member) for member in store.list_team(user.id, today)]


@router.post("/team", response_model=TeamOut, status_code=201)
def create_team_member(payload: TeamCreate, user: AuthUser = Depends(get_current_user), store: BusinessFoundationStore = Depends(get_business_store)) -> TeamOut:
    with _errors():
        return TeamOut(**store.create_team_member(user.id, name=payload.name, email=payload.email))


@router.patch("/team/{member_id}", response_model=TeamOut)
def update_team_member(
    member_id: str, payload: TeamUpdate, user: AuthUser = Depends(get_current_user),
    store: BusinessFoundationStore = Depends(get_business_store),
) -> TeamOut:
    with _errors():
        return TeamOut(**store.update_team_member(user.id, member_id, payload.model_dump(exclude_unset=True)))


@router.delete("/team/{member_id}", status_code=204)
def delete_team_member(member_id: str, user: AuthUser = Depends(get_current_user), store: BusinessFoundationStore = Depends(get_business_store)) -> Response:
    with _errors():
        store.delete_team_member(user.id, member_id)
    return Response(status_code=204)


@router.get("/companies", response_model=list[CompanyOut])
def list_companies(
    today: str | None = Query(default=None, max_length=10),
    limit: int = Query(default=500, ge=1, le=1000),
    user: AuthUser = Depends(get_current_user),
    store: BusinessFoundationStore = Depends(get_business_store),
) -> list[CompanyOut]:
    with _errors():
        return [CompanyOut(**company) for company in store.list_companies(user.id, today=today, limit=limit)]


@router.post("/companies", response_model=CompanyOut, status_code=201)
def create_company(payload: CompanyCreate, user: AuthUser = Depends(get_current_user), store: BusinessFoundationStore = Depends(get_business_store)) -> CompanyOut:
    with _errors():
        return CompanyOut(**store.create_company(user.id, payload.model_dump()))


@router.get("/companies/{company_id}", response_model=CompanyOut)
def get_company(
    company_id: str,
    today: str | None = Query(default=None, max_length=10),
    user: AuthUser = Depends(get_current_user),
    store: BusinessFoundationStore = Depends(get_business_store),
) -> CompanyOut:
    with _errors():
        return CompanyOut(**store.get_company(user.id, company_id, today=today))


@router.patch("/companies/{company_id}", response_model=CompanyOut)
def update_company(
    company_id: str, payload: CompanyUpdate, user: AuthUser = Depends(get_current_user),
    store: BusinessFoundationStore = Depends(get_business_store),
) -> CompanyOut:
    with _errors():
        return CompanyOut(**store.update_company(user.id, company_id, payload.model_dump(exclude_unset=True)))


@router.delete("/companies/{company_id}", status_code=204)
def delete_company(company_id: str, user: AuthUser = Depends(get_current_user), store: BusinessFoundationStore = Depends(get_business_store)) -> Response:
    with _errors():
        store.delete_company(user.id, company_id)
    return Response(status_code=204)


@router.get("/calls", response_model=list[CallOut])
def list_calls(
    company_id: str | None = Query(default=None, max_length=64),
    limit: int = Query(default=200, ge=1, le=500),
    user: AuthUser = Depends(get_current_user),
    store: BusinessFoundationStore = Depends(get_business_store),
) -> list[CallOut]:
    with _errors():
        return [CallOut(**call) for call in store.list_calls(user.id, company_id=company_id, limit=limit)]


@router.post("/calls", response_model=CallOut, status_code=201)
def create_call(payload: CallCreate, user: AuthUser = Depends(get_current_user), store: BusinessFoundationStore = Depends(get_business_store)) -> CallOut:
    data = payload.model_dump()
    data["checklist"] = payload.checklist.model_dump() if payload.checklist is not None else {}
    with _errors():
        return CallOut(**store.create_call(user.id, data))


@router.delete("/calls/{call_id}", status_code=204)
def delete_call(call_id: str, user: AuthUser = Depends(get_current_user), store: BusinessFoundationStore = Depends(get_business_store)) -> Response:
    with _errors():
        store.delete_call(user.id, call_id)
    return Response(status_code=204)


@router.get("/follow-ups", response_model=list[FollowUpOut])
def list_follow_ups(
    today: str | None = Query(default=None, max_length=10),
    scope: Literal["open", "due"] = Query(default="open"),
    user: AuthUser = Depends(get_current_user),
    store: BusinessFoundationStore = Depends(get_business_store),
) -> list[FollowUpOut]:
    with _errors():
        items = store.list_follow_ups(user.id, today)
        if scope == "due":
            today_value = today or ""
            if not today_value:
                from datetime import date

                today_value = date.today().isoformat()
            items = [item for item in items if item["due_date"] <= today_value]
        return [FollowUpOut(**item) for item in items]


@router.get("/payments", response_model=list[PaymentOut])
def list_payments(
    company_id: str | None = Query(default=None, max_length=64),
    status: PaymentStatus | None = Query(default=None),
    user: AuthUser = Depends(get_current_user),
    store: BusinessFoundationStore = Depends(get_business_store),
) -> list[PaymentOut]:
    with _errors():
        return [
            PaymentOut(**payment)
            for payment in store.list_payments(user.id, company_id=company_id, status=status)
        ]


def _upgrade_partner_if_paid(store: BusinessFoundationStore, user_id: str, payment: dict) -> None:
    if str(payment.get("status") or "") != "paid":
        return
    try:
        from app.services.auto_pipeline import record_customer_purchase

        company = None
        try:
            company = store.get_company(user_id, str(payment.get("company_id") or ""))
        except Exception:  # noqa: BLE001 - payment fields are enough
            company = None
        record_customer_purchase(
            user_id, payment, company, database_path=getattr(store, "path", None)
        )
    except Exception:  # noqa: BLE001 - a paid payment must still succeed
        pass


@router.post("/payments", response_model=PaymentOut, status_code=201)
def create_payment(payload: PaymentCreate, user: AuthUser = Depends(get_current_user), store: BusinessFoundationStore = Depends(get_business_store)) -> PaymentOut:
    with _errors():
        payment = store.create_payment(user.id, payload.model_dump())
        _upgrade_partner_if_paid(store, user.id, payment)
        return PaymentOut(**payment)


@router.patch("/payments/{payment_id}", response_model=PaymentOut)
def update_payment(
    payment_id: str, payload: PaymentUpdate, user: AuthUser = Depends(get_current_user),
    store: BusinessFoundationStore = Depends(get_business_store),
) -> PaymentOut:
    with _errors():
        payment = store.update_payment(user.id, payment_id, payload.model_dump(exclude_unset=True))
        _upgrade_partner_if_paid(store, user.id, payment)
        return PaymentOut(**payment)


@router.delete("/payments/{payment_id}", status_code=204)
def delete_payment(payment_id: str, user: AuthUser = Depends(get_current_user), store: BusinessFoundationStore = Depends(get_business_store)) -> Response:
    with _errors():
        store.delete_payment(user.id, payment_id)
    return Response(status_code=204)


@router.get("/revenue", response_model=RevenueOut)
def revenue_summary(
    month: str | None = Query(default=None, max_length=7),
    user: AuthUser = Depends(get_current_user),
    store: BusinessFoundationStore = Depends(get_business_store),
) -> RevenueOut:
    with _errors():
        return RevenueOut(**store.revenue_summary(user.id, month))


@router.get("/dashboard", response_model=DashboardOut)
def dashboard(
    today: str | None = Query(default=None, max_length=10),
    user: AuthUser = Depends(get_current_user),
    store: BusinessFoundationStore = Depends(get_business_store),
) -> DashboardOut:
    with _errors():
        return DashboardOut(**store.dashboard(user.id, today))


@router.get("/quotes", response_model=list[QuoteOut])
def list_quotes(
    limit: int = Query(default=100, ge=1, le=500),
    user: AuthUser = Depends(get_current_user),
    store: BusinessFoundationStore = Depends(get_business_store),
) -> list[QuoteOut]:
    with _errors():
        return [QuoteOut(**quote) for quote in store.list_quotes(user.id, limit=limit)]


@router.get("/quotes/{quote_id}", response_model=QuoteOut)
def get_quote(
    quote_id: str,
    user: AuthUser = Depends(get_current_user),
    store: BusinessFoundationStore = Depends(get_business_store),
) -> QuoteOut:
    with _errors():
        return QuoteOut(**store.get_quote(user.id, quote_id))


@router.post("/quotes/{quote_id}/retry", response_model=QuoteOut)
def retry_quote(
    quote_id: str,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    store: BusinessFoundationStore = Depends(get_business_store),
) -> QuoteOut:
    """Retry any quote step that failed or was left pending."""
    with _errors():
        quote = store.get_quote(user.id, quote_id)
        if (
            quote["notification_status"] == "sent"
            and quote["reply_status"] == "sent"
            and quote["draft_status"] == "started"
            and quote.get("price_status") != "failed"
        ):
            return QuoteOut(**quote)
        start_quote_processing(quote_id, user.id, app=request.app)
        return QuoteOut(**store.get_quote(user.id, quote_id))


@router.post("/quotes/{quote_id}/price", response_model=QuoteOut)
def suggest_quote_price(
    quote_id: str,
    request: Request,
    user: AuthUser = Depends(get_current_user),
    store: BusinessFoundationStore = Depends(get_business_store),
) -> QuoteOut:
    """Ask Nexus to suggest a price again for one quote."""
    from app.services.quote_pricing import suggest_quote_price_for_quote

    with _errors():
        updated = suggest_quote_price_for_quote(
            user.id,
            quote_id,
            store=store,
            app=request.app,
        )
        return QuoteOut(**updated)


@router.patch("/quotes/{quote_id}/price", response_model=QuoteOut)
def accept_quote_price(
    quote_id: str,
    payload: QuotePriceAccept,
    user: AuthUser = Depends(get_current_user),
    store: BusinessFoundationStore = Depends(get_business_store),
) -> QuoteOut:
    """Save the owner's accepted or edited price and note on the quote."""
    with _errors():
        updated = store.accept_quote_price(
            user.id,
            quote_id,
            amount_cents=payload.amount_cents,
            note=payload.note,
        )
        return QuoteOut(**updated)

@router.get("/call-sheets", response_model=CallSheetListOut)
def get_call_sheets(
    user: AuthUser = Depends(get_current_user),
    store: BusinessFoundationStore = Depends(get_business_store),
) -> CallSheetListOut:
    return CallSheetListOut(**list_call_sheets(store.path, user.id))


@router.get("/call-sheets/{company_id}", response_model=CallSheetOut)
def get_call_sheet(
    company_id: str,
    user: AuthUser = Depends(get_current_user),
    store: BusinessFoundationStore = Depends(get_business_store),
) -> CallSheetOut:
    try:
        return CallSheetOut(**build_call_sheet(store.path, user.id, company_id))
    except DoNotCallError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/call-sheets/{company_id}/outcome", response_model=CallSheetOutcomeOut)
def save_call_sheet(
    company_id: str,
    payload: CallSheetOutcomeIn,
    user: AuthUser = Depends(get_current_user),
    store: BusinessFoundationStore = Depends(get_business_store),
) -> CallSheetOutcomeOut:
    try:
        result = save_call_sheet_outcome(
            store.path,
            user.id,
            company_id,
            outcome=payload.outcome,
            note=payload.note,
            next_date=payload.next_date,
            caller_name=user.display_name or "Owner",
        )
        return CallSheetOutcomeOut(**result)
    except DoNotCallError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
