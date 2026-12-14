"""Business ledger and payment records.

Both features store real money entries per account. Every endpoint resolves the
signed-in account before it reads or writes a row.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Literal, NoReturn

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field

from app.api.auth import AuthUser, get_current_user
from app.core.config import settings
from app.services.ledger_store import LedgerStore, _clean_month

router = APIRouter(tags=["ledger"])

Kind = Literal["revenue", "cost"]
Direction = Literal["in", "out"]
PaymentStatus = Literal["pending", "paid", "failed"]


def _no_store(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"


@lru_cache(maxsize=4)
def _store_for(path: str) -> LedgerStore:
    return LedgerStore(path)


def get_ledger_store() -> LedgerStore:
    return _store_for(settings.database_path)


class LedgerEntryIn(BaseModel):
    entry_date: str = Field(min_length=1, max_length=10)
    label: str = Field(min_length=1, max_length=120)
    amount_cents: int = Field(ge=0)
    kind: Kind
    note: str | None = Field(default=None, max_length=1000)


class LedgerEntryUpdate(BaseModel):
    entry_date: str | None = Field(default=None, min_length=1, max_length=10)
    label: str | None = Field(default=None, min_length=1, max_length=120)
    amount_cents: int | None = Field(default=None, ge=0)
    kind: Kind | None = None
    note: str | None = Field(default=None, max_length=1000)


class LedgerEntryOut(BaseModel):
    id: str
    entry_date: str
    label: str
    amount_cents: int
    kind: Kind
    note: str | None
    created_at: str
    updated_at: str


class MonthTotalsOut(BaseModel):
    month: str
    revenue_cents: int
    cost_cents: int
    net_cents: int
    entry_count: int


class LedgerSummaryOut(BaseModel):
    current_month: str
    current: MonthTotalsOut
    months: list[MonthTotalsOut]


class PaymentIn(BaseModel):
    entry_date: str = Field(min_length=1, max_length=10)
    counterparty: str = Field(min_length=1, max_length=160)
    direction: Direction
    amount_cents: int = Field(ge=0)
    currency: str = Field(min_length=3, max_length=3)
    status: PaymentStatus


class PaymentUpdate(BaseModel):
    entry_date: str | None = Field(default=None, min_length=1, max_length=10)
    counterparty: str | None = Field(default=None, min_length=1, max_length=160)
    direction: Direction | None = None
    amount_cents: int | None = Field(default=None, ge=0)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    status: PaymentStatus | None = None


class PaymentOut(BaseModel):
    id: str
    entry_date: str
    counterparty: str
    direction: Direction
    amount_cents: int
    currency: str
    status: PaymentStatus
    created_at: str
    updated_at: str


class PaymentTotalOut(BaseModel):
    currency: str
    in_cents: int
    out_cents: int
    net_cents: int
    count: int


class PaymentSummaryOut(BaseModel):
    current_month: str
    totals: list[PaymentTotalOut]


def _fail(exc: Exception) -> NoReturn:
    if isinstance(exc, LookupError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    raise HTTPException(status_code=422, detail=str(exc)) from exc


def _month_query(month: str | None) -> str | None:
    if month is None:
        return None
    try:
        return _clean_month(month)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get(
    "/business/entries",
    response_model=list[LedgerEntryOut],
    dependencies=[Depends(_no_store)],
)
def list_entries(
    store: LedgerStore = Depends(get_ledger_store),
    user: AuthUser = Depends(get_current_user),
) -> list[LedgerEntryOut]:
    return [LedgerEntryOut(**row) for row in store.list_entries(user.id)]


@router.post(
    "/business/entries",
    response_model=LedgerEntryOut,
    status_code=201,
    dependencies=[Depends(_no_store)],
)
def create_entry(
    payload: LedgerEntryIn,
    store: LedgerStore = Depends(get_ledger_store),
    user: AuthUser = Depends(get_current_user),
) -> LedgerEntryOut:
    try:
        entry = store.create_entry(
            entry_date=payload.entry_date,
            label=payload.label,
            amount_cents=payload.amount_cents,
            kind=payload.kind,
            note=payload.note,
            user_id=user.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return LedgerEntryOut(**entry)


@router.patch(
    "/business/entries/{entry_id}",
    response_model=LedgerEntryOut,
    dependencies=[Depends(_no_store)],
)
def update_entry(
    entry_id: str,
    payload: LedgerEntryUpdate,
    store: LedgerStore = Depends(get_ledger_store),
    user: AuthUser = Depends(get_current_user),
) -> LedgerEntryOut:
    changes = payload.model_dump(exclude_unset=True)
    try:
        entry = store.update_entry(entry_id, user.id, **changes)
    except (ValueError, LookupError) as exc:
        _fail(exc)
    return LedgerEntryOut(**entry)


@router.delete(
    "/business/entries/{entry_id}",
    status_code=204,
    dependencies=[Depends(_no_store)],
)
def delete_entry(
    entry_id: str,
    store: LedgerStore = Depends(get_ledger_store),
    user: AuthUser = Depends(get_current_user),
) -> None:
    if not store.delete_entry(entry_id, user.id):
        raise HTTPException(status_code=404, detail="That entry is not in this account.")


@router.get(
    "/business/summary",
    response_model=LedgerSummaryOut,
    dependencies=[Depends(_no_store)],
)
def ledger_summary(
    month: str | None = Query(default=None),
    store: LedgerStore = Depends(get_ledger_store),
    user: AuthUser = Depends(get_current_user),
) -> LedgerSummaryOut:
    clean = _month_query(month)
    return LedgerSummaryOut(**store.summary(clean, user.id))


@router.get(
    "/payments",
    response_model=list[PaymentOut],
    dependencies=[Depends(_no_store)],
)
def list_payments(
    store: LedgerStore = Depends(get_ledger_store),
    user: AuthUser = Depends(get_current_user),
) -> list[PaymentOut]:
    return [PaymentOut(**row) for row in store.list_payments(user.id)]


@router.post(
    "/payments",
    response_model=PaymentOut,
    status_code=201,
    dependencies=[Depends(_no_store)],
)
def create_payment(
    payload: PaymentIn,
    store: LedgerStore = Depends(get_ledger_store),
    user: AuthUser = Depends(get_current_user),
) -> PaymentOut:
    try:
        payment = store.create_payment(
            entry_date=payload.entry_date,
            counterparty=payload.counterparty,
            direction=payload.direction,
            amount_cents=payload.amount_cents,
            currency=payload.currency,
            status=payload.status,
            user_id=user.id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return PaymentOut(**payment)


@router.get(
    "/payments/summary",
    response_model=PaymentSummaryOut,
    dependencies=[Depends(_no_store)],
)
def payment_summary(
    month: str | None = Query(default=None),
    store: LedgerStore = Depends(get_ledger_store),
    user: AuthUser = Depends(get_current_user),
) -> PaymentSummaryOut:
    clean = _month_query(month)
    return PaymentSummaryOut(**store.payment_summary(clean, user.id))


@router.patch(
    "/payments/{payment_id}",
    response_model=PaymentOut,
    dependencies=[Depends(_no_store)],
)
def update_payment(
    payment_id: str,
    payload: PaymentUpdate,
    store: LedgerStore = Depends(get_ledger_store),
    user: AuthUser = Depends(get_current_user),
) -> PaymentOut:
    changes = payload.model_dump(exclude_unset=True)
    try:
        payment = store.update_payment(payment_id, user.id, **changes)
    except (ValueError, LookupError) as exc:
        _fail(exc)
    return PaymentOut(**payment)


@router.delete(
    "/payments/{payment_id}",
    status_code=204,
    dependencies=[Depends(_no_store)],
)
def delete_payment(
    payment_id: str,
    store: LedgerStore = Depends(get_ledger_store),
    user: AuthUser = Depends(get_current_user),
) -> None:
    if not store.delete_payment(payment_id, user.id):
        raise HTTPException(
            status_code=404, detail="That payment is not in this account."
        )
