"""The account's own money ledger and payment records.

Every figure is computed from rows in these tables. There are no defaults that
look like income, and every query is scoped to one account.
"""

from __future__ import annotations

from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Final
from uuid import uuid4

from app.db import LOCAL_USER_ID, connect, initialize

KINDS: Final = ("revenue", "cost")
DIRECTIONS: Final = ("in", "out")
PAYMENT_STATUSES: Final = ("pending", "paid", "failed")
MONTHS_IN_SUMMARY: Final = 4


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean(value: str | None, limit: int, label: str) -> str:
    cleaned = " ".join((value or "").split())
    if not cleaned:
        raise ValueError(f"{label} cannot be empty.")
    if len(cleaned) > limit:
        raise ValueError(f"Keep {label.lower()} under {limit} characters.")
    return cleaned


def _optional_text(value: str | None, limit: int) -> str | None:
    cleaned = " ".join((value or "").split())
    return cleaned[:limit] or None


def _clean_date(value: str) -> str:
    try:
        return date.fromisoformat((value or "").strip()).isoformat()
    except ValueError as exc:
        raise ValueError("Use a date in YYYY-MM-DD form.") from exc


def _clean_month(value: str | None) -> str:
    if not value:
        return date.today().strftime("%Y-%m")
    cleaned = value.strip()
    try:
        parsed = datetime.strptime(cleaned, "%Y-%m")
    except ValueError as exc:
        raise ValueError("Use a month in YYYY-MM form.") from exc
    return parsed.strftime("%Y-%m")


def _month_before(month: str, count: int) -> str:
    year, number = (int(part) for part in month.split("-"))
    number -= count
    while number <= 0:
        number += 12
        year -= 1
    return f"{year:04d}-{number:02d}"


def _summary_months(month: str) -> list[str]:
    return [_month_before(month, index) for index in range(MONTHS_IN_SUMMARY)]


def _summary_row(month: str, row: Any | None) -> dict[str, Any]:
    revenue = int(row["revenue_cents"] or 0) if row is not None else 0
    cost = int(row["cost_cents"] or 0) if row is not None else 0
    return {
        "month": month,
        "revenue_cents": revenue,
        "cost_cents": cost,
        "net_cents": revenue - cost,
        "entry_count": int(row["entry_count"] or 0) if row is not None else 0,
    }


class LedgerStore:
    """Stored revenue and cost entries for one account at a time."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        initialize(self.path)

    # ------------------------------------------------------------ business

    def create_entry(
        self,
        *,
        entry_date: str,
        label: str,
        amount_cents: int,
        kind: str,
        note: str | None = None,
        user_id: str = LOCAL_USER_ID,
    ) -> dict[str, Any]:
        if kind not in KINDS:
            raise ValueError("Choose revenue or cost.")
        if isinstance(amount_cents, bool) or not isinstance(amount_cents, int):
            raise ValueError("The amount must be a whole number of cents.")
        if amount_cents < 0:
            raise ValueError("The amount cannot be negative.")

        timestamp = _now()
        entry_id = uuid4().hex
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO ledger_entries"
                " (id, user_id, entry_date, label, amount_cents, kind, note,"
                "  created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    entry_id,
                    user_id,
                    _clean_date(entry_date),
                    _clean(label, 120, "The label"),
                    amount_cents,
                    kind,
                    _optional_text(note, 1000),
                    timestamp,
                    timestamp,
                ),
            )
            connection.commit()
        entry = self.get_entry(entry_id, user_id)
        if entry is None:  # pragma: no cover - the insert just succeeded
            raise RuntimeError("The entry could not be read after saving.")
        return entry

    def get_entry(self, entry_id: str, user_id: str = LOCAL_USER_ID) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT id, entry_date, label, amount_cents, kind, note,"
                " created_at, updated_at FROM ledger_entries"
                " WHERE id = ? AND user_id = ?",
                (entry_id, user_id),
            ).fetchone()
        return dict(row) if row is not None else None

    def update_entry(
        self,
        entry_id: str,
        user_id: str = LOCAL_USER_ID,
        **changes: Any,
    ) -> dict[str, Any]:
        current = self.get_entry(entry_id, user_id)
        if current is None:
            raise LookupError("That entry is not in this account.")

        values: dict[str, Any] = {}
        if "entry_date" in changes and changes["entry_date"] is not None:
            values["entry_date"] = _clean_date(str(changes["entry_date"]))
        if "label" in changes and changes["label"] is not None:
            values["label"] = _clean(str(changes["label"]), 120, "The label")
        if "amount_cents" in changes and changes["amount_cents"] is not None:
            amount = changes["amount_cents"]
            if isinstance(amount, bool) or not isinstance(amount, int) or amount < 0:
                raise ValueError("The amount cannot be negative.")
            values["amount_cents"] = amount
        if "kind" in changes and changes["kind"] is not None:
            if changes["kind"] not in KINDS:
                raise ValueError("Choose revenue or cost.")
            values["kind"] = changes["kind"]
        if "note" in changes:
            values["note"] = _optional_text(changes["note"], 1000)
        if not values:
            raise ValueError("Send at least one field to change.")

        values["updated_at"] = _now()
        assignments = ", ".join(f"{column} = ?" for column in values)
        with closing(connect(self.path)) as connection:
            connection.execute(
                f"UPDATE ledger_entries SET {assignments}"
                " WHERE id = ? AND user_id = ?",
                (*values.values(), entry_id, user_id),
            )
            connection.commit()
        entry = self.get_entry(entry_id, user_id)
        if entry is None:  # pragma: no cover - the row was checked above
            raise LookupError("That entry is not in this account.")
        return entry

    def delete_entry(self, entry_id: str, user_id: str = LOCAL_USER_ID) -> bool:
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "DELETE FROM ledger_entries WHERE id = ? AND user_id = ?",
                (entry_id, user_id),
            )
            connection.commit()
        return bool(cursor.rowcount)

    def list_entries(
        self, user_id: str = LOCAL_USER_ID, limit: int = 200
    ) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, entry_date, label, amount_cents, kind, note,"
                " created_at, updated_at FROM ledger_entries"
                " WHERE user_id = ?"
                " ORDER BY entry_date DESC, created_at DESC LIMIT ?",
                (user_id, max(1, min(limit, 500))),
            ).fetchall()
        return [dict(row) for row in rows]

    def summary(
        self, month: str | None = None, user_id: str = LOCAL_USER_ID
    ) -> dict[str, Any]:
        current_month = _clean_month(month)
        months = _summary_months(current_month)
        placeholders = ", ".join("?" for _ in months)
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                f"SELECT substr(entry_date, 1, 7) AS month,"
                " SUM(CASE WHEN kind = 'revenue' THEN amount_cents ELSE 0 END)"
                "  AS revenue_cents,"
                " SUM(CASE WHEN kind = 'cost' THEN amount_cents ELSE 0 END)"
                "  AS cost_cents,"
                " COUNT(*) AS entry_count"
                " FROM ledger_entries WHERE user_id = ?"
                f" AND substr(entry_date, 1, 7) IN ({placeholders})"
                " GROUP BY substr(entry_date, 1, 7)",
                (user_id, *months),
            ).fetchall()
        by_month = {row["month"]: row for row in rows}
        totals = [_summary_row(month, by_month.get(month)) for month in months]
        return {
            "current_month": current_month,
            "current": totals[0],
            "months": totals,
        }

    # ------------------------------------------------------------ payments

    def create_payment(
        self,
        *,
        entry_date: str,
        counterparty: str,
        direction: str,
        amount_cents: int,
        currency: str,
        status: str,
        user_id: str = LOCAL_USER_ID,
    ) -> dict[str, Any]:
        if direction not in DIRECTIONS:
            raise ValueError("Choose money in or money out.")
        if status not in PAYMENT_STATUSES:
            raise ValueError("Choose pending, paid or failed.")
        if isinstance(amount_cents, bool) or not isinstance(amount_cents, int):
            raise ValueError("The amount must be a whole number of cents.")
        if amount_cents < 0:
            raise ValueError("The amount cannot be negative.")
        cleaned_currency = (currency or "").strip().upper()
        if len(cleaned_currency) != 3 or not cleaned_currency.isalpha():
            raise ValueError("Use a three-letter currency code, for example USD.")

        timestamp = _now()
        payment_id = uuid4().hex
        with closing(connect(self.path)) as connection:
            connection.execute(
                "INSERT INTO payment_entries"
                " (id, user_id, entry_date, counterparty, direction, amount_cents,"
                "  currency, status, created_at, updated_at)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    payment_id,
                    user_id,
                    _clean_date(entry_date),
                    _clean(counterparty, 160, "The payer or payee"),
                    direction,
                    amount_cents,
                    cleaned_currency,
                    status,
                    timestamp,
                    timestamp,
                ),
            )
            connection.commit()
        payment = self.get_payment(payment_id, user_id)
        if payment is None:  # pragma: no cover - the insert just succeeded
            raise RuntimeError("The payment could not be read after saving.")
        return payment

    def get_payment(
        self, payment_id: str, user_id: str = LOCAL_USER_ID
    ) -> dict[str, Any] | None:
        with closing(connect(self.path)) as connection:
            row = connection.execute(
                "SELECT id, entry_date, counterparty, direction, amount_cents,"
                " currency, status, created_at, updated_at"
                " FROM payment_entries WHERE id = ? AND user_id = ?",
                (payment_id, user_id),
            ).fetchone()
        return dict(row) if row is not None else None

    def update_payment(
        self,
        payment_id: str,
        user_id: str = LOCAL_USER_ID,
        **changes: Any,
    ) -> dict[str, Any]:
        if self.get_payment(payment_id, user_id) is None:
            raise LookupError("That payment is not in this account.")

        values: dict[str, Any] = {}
        if "entry_date" in changes and changes["entry_date"] is not None:
            values["entry_date"] = _clean_date(str(changes["entry_date"]))
        if "counterparty" in changes and changes["counterparty"] is not None:
            values["counterparty"] = _clean(
                str(changes["counterparty"]), 160, "The payer or payee"
            )
        if "direction" in changes and changes["direction"] is not None:
            if changes["direction"] not in DIRECTIONS:
                raise ValueError("Choose money in or money out.")
            values["direction"] = changes["direction"]
        if "amount_cents" in changes and changes["amount_cents"] is not None:
            amount = changes["amount_cents"]
            if isinstance(amount, bool) or not isinstance(amount, int) or amount < 0:
                raise ValueError("The amount cannot be negative.")
            values["amount_cents"] = amount
        if "currency" in changes and changes["currency"] is not None:
            currency = str(changes["currency"]).strip().upper()
            if len(currency) != 3 or not currency.isalpha():
                raise ValueError("Use a three-letter currency code, for example USD.")
            values["currency"] = currency
        if "status" in changes and changes["status"] is not None:
            if changes["status"] not in PAYMENT_STATUSES:
                raise ValueError("Choose pending, paid or failed.")
            values["status"] = changes["status"]
        if not values:
            raise ValueError("Send at least one field to change.")

        values["updated_at"] = _now()
        assignments = ", ".join(f"{column} = ?" for column in values)
        with closing(connect(self.path)) as connection:
            connection.execute(
                f"UPDATE payment_entries SET {assignments}"
                " WHERE id = ? AND user_id = ?",
                (*values.values(), payment_id, user_id),
            )
            connection.commit()
        payment = self.get_payment(payment_id, user_id)
        if payment is None:  # pragma: no cover - the row was checked above
            raise LookupError("That payment is not in this account.")
        return payment

    def delete_payment(self, payment_id: str, user_id: str = LOCAL_USER_ID) -> bool:
        with closing(connect(self.path)) as connection:
            cursor = connection.execute(
                "DELETE FROM payment_entries WHERE id = ? AND user_id = ?",
                (payment_id, user_id),
            )
            connection.commit()
        return bool(cursor.rowcount)

    def list_payments(
        self, user_id: str = LOCAL_USER_ID, limit: int = 200
    ) -> list[dict[str, Any]]:
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT id, entry_date, counterparty, direction, amount_cents,"
                " currency, status, created_at, updated_at"
                " FROM payment_entries WHERE user_id = ?"
                " ORDER BY entry_date DESC, created_at DESC LIMIT ?",
                (user_id, max(1, min(limit, 500))),
            ).fetchall()
        return [dict(row) for row in rows]

    def payment_summary(
        self, month: str | None = None, user_id: str = LOCAL_USER_ID
    ) -> dict[str, Any]:
        current_month = _clean_month(month)
        with closing(connect(self.path)) as connection:
            rows = connection.execute(
                "SELECT currency,"
                " SUM(CASE WHEN direction = 'in' THEN amount_cents ELSE 0 END)"
                "  AS in_cents,"
                " SUM(CASE WHEN direction = 'out' THEN amount_cents ELSE 0 END)"
                "  AS out_cents,"
                " COUNT(*) AS count"
                " FROM payment_entries"
                " WHERE user_id = ? AND substr(entry_date, 1, 7) = ?"
                "   AND status = 'paid'"
                " GROUP BY currency ORDER BY currency",
                (user_id, current_month),
            ).fetchall()
        totals = [
            {
                "currency": row["currency"],
                "in_cents": int(row["in_cents"] or 0),
                "out_cents": int(row["out_cents"] or 0),
                "net_cents": int(row["in_cents"] or 0) - int(row["out_cents"] or 0),
                "count": int(row["count"] or 0),
            }
            for row in rows
        ]
        return {"current_month": current_month, "totals": totals}
