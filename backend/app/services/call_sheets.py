"""One short call sheet per company, built from company records only.

The sheet reads business companies, calls, quotes, Researcher leads, built sites
and payments for the signed-in owner. It never reads the personal memory store,
card numbers or API keys. A company marked "Do not call again" is left out of
the call sheet list and its sheet returns a plain reason instead.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from app.db import connect
from app.services.business_foundation_store import BusinessFoundationStore

CALLOUT_OUTCOMES = ("interested", "not_now", "do_not_call")
DNC_DEFAULT_REASON = "Owner marked this company Do not call again."

_CARD_RE = re.compile(r"\b(?:\d[ -]*?){13,19}\b")
_SECRET_RE = re.compile(
    r"\b(?:sk|pk|ghp|gho|ghs|glpat|AIza|xox[baprs])[-_][A-Za-z0-9_-]{8,}\b",
    re.IGNORECASE,
)
_BEARER_RE = re.compile(r"\bBearer\s+[A-Za-z0-9._~+/=-]{12,}", re.IGNORECASE)
_LONG_TOKEN_RE = re.compile(r"\b[A-Za-z0-9_+/=-]{32,}\b")


class DoNotCallError(ValueError):
    """The company is marked Do not call again and must stay hidden."""

    def __init__(self, reason: str) -> None:
        self.reason = reason or DNC_DEFAULT_REASON
        super().__init__(f"Do not call again. {self.reason}")


def _safe(value: Any, limit: int = 240) -> str:
    text = " ".join(str(value or "").replace("\x00", "").split())
    text = _CARD_RE.sub("••••", text)
    text = _SECRET_RE.sub("••••", text)
    text = _BEARER_RE.sub("Bearer ••••", text)
    text = _LONG_TOKEN_RE.sub("••••", text)
    if limit > 0 and len(text) > limit:
        text = text[: limit - 1].rstrip() + "…"
    return text


def _day(value: Any) -> str:
    raw = str(value or "").strip().replace(" ", "T")
    if not raw:
        return ""
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00")).date().isoformat()
    except ValueError:
        return raw[:10] if len(raw) >= 10 and raw[4] == "-" else ""


def _stamp(value: Any) -> tuple[float, str]:
    raw = str(value or "").strip().replace(" ", "T")
    if not raw:
        return (0.0, "")
    try:
        parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=timezone.utc)
        return (parsed.timestamp(), raw)
    except ValueError:
        return (0.0, raw)


def _profile(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if not isinstance(value, str) or not value.strip():
        return {}
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _money(cents: int, currency: str = "CAD") -> str:
    return f"${int(cents) // 100:,} {currency}".strip()


def _one_line(value: Any, limit: int = 170) -> str:
    return _safe(value, limit)


def _call_outcome_label(outcome: str) -> str:
    return {
        "no_answer": "No answer",
        "decision_maker_reached": "Decision maker reached",
        "interested": "Interested",
        "not_interested": "Not interested",
        "follow_up": "Follow-up",
        "sold": "Sold",
    }.get(outcome, outcome or "Call logged")


def _load_records(path: str | Path, user_id: str) -> dict[str, Any]:
    store = BusinessFoundationStore(path)
    with connect(path) as connection:
        companies = [
            dict(row)
            for row in connection.execute(
                "SELECT * FROM business_companies WHERE user_id = ?"
                " ORDER BY last_touched_at DESC, created_at DESC, rowid DESC",
                (user_id,),
            ).fetchall()
        ]
        calls = [
            dict(row)
            for row in connection.execute(
                "SELECT * FROM business_calls WHERE user_id = ?"
                " ORDER BY called_at DESC, created_at DESC, rowid DESC",
                (user_id,),
            ).fetchall()
        ]
        lead_rows = [
            dict(row)
            for row in connection.execute(
                "SELECT * FROM researcher_leads WHERE user_id = ?"
                " ORDER BY updated_at DESC, created_at DESC, rowid DESC",
                (user_id,),
            ).fetchall()
        ]
        sites = [
            dict(row)
            for row in connection.execute(
                "SELECT id, title, status, published, worker_url, draft,"
                " source_quote_id, source_lead_id, updated_at"
                " FROM built_sites WHERE user_id = ?"
                " ORDER BY updated_at DESC, rowid DESC",
                (user_id,),
            ).fetchall()
        ]
        payments = [
            dict(row)
            for row in connection.execute(
                "SELECT company_id, status FROM business_payments WHERE user_id = ?",
                (user_id,),
            ).fetchall()
        ]
    leads: list[dict[str, Any]] = []
    for row in lead_rows:
        row["profile"] = _profile(row.get("profile_json"))
        row["do_not_contact"] = bool(row.get("do_not_contact"))
        leads.append(row)
    quotes = store.list_quotes(user_id, limit=500)
    return {
        "companies": companies,
        "calls": calls,
        "leads": leads,
        "quotes": quotes,
        "sites": sites,
        "payments": payments,
    }


def _context(
    company: dict[str, Any], records: dict[str, Any]
) -> dict[str, Any]:
    company_id = str(company["id"])
    calls = [call for call in records["calls"] if call.get("company_id") == company_id]
    quotes = [quote for quote in records["quotes"] if quote.get("company_id") == company_id]
    leads = [lead for lead in records["leads"] if lead.get("company_id") == company_id]
    payments = [
        payment
        for payment in records["payments"]
        if payment.get("company_id") == company_id
    ]
    quote_ids = {str(item["id"]) for item in quotes if item.get("id")}
    lead_ids = {str(item["id"]) for item in leads if item.get("id")}
    linked_site_ids = {
        str(item["built_site_id"])
        for item in [*quotes, *leads]
        if item.get("built_site_id")
    }
    sites: list[dict[str, Any]] = []
    for site in records["sites"]:
        if (
            str(site.get("id")) in linked_site_ids
            or str(site.get("source_quote_id") or "") in quote_ids
            or str(site.get("source_lead_id") or "") in lead_ids
        ):
            sites.append(site)
    if not sites:
        name_key = str(company.get("company_name") or "").strip().lower()
        sites = [
            site
            for site in records["sites"]
            if str(site.get("title") or "").strip().lower() == name_key
        ]
    return {
        "company": company,
        "calls": calls,
        "quotes": quotes,
        "leads": leads,
        "payments": payments,
        "sites": sites,
    }


def _dnc_reason(company: dict[str, Any], leads: list[dict[str, Any]]) -> str:
    if company.get("do_not_call"):
        return _safe(company.get("do_not_call_reason") or DNC_DEFAULT_REASON, 240)
    for lead in leads:
        if lead.get("do_not_contact"):
            return _safe(lead.get("do_not_contact_reason") or DNC_DEFAULT_REASON, 240)
    return ""


def _next_date(company: dict[str, Any], calls: list[dict[str, Any]]) -> str:
    explicit = str(company.get("next_call_date") or "").strip()
    if explicit:
        return _day(explicit)
    if company.get("status") in ("sold", "lost"):
        return ""
    for call in calls:
        value = str(call.get("next_follow_up") or "").strip()
        if value:
            return _day(value)
    return ""


def _site_info(sites: list[dict[str, Any]]) -> tuple[bool, str, str, str]:
    if not sites:
        return (False, "Not built yet", "", "")
    site = sites[0]
    title = _safe(site.get("title") or "Built site", 120)
    url = str(site.get("worker_url") or "")
    status = str(site.get("status") or "")
    published = bool(site.get("published"))
    draft = bool(site.get("draft"))
    if published:
        return (True, f"Built and published: {title}", url, title)
    if status == "ready":
        return (True, f"Built, waiting to publish: {title}", url, title)
    if draft or status != "ready":
        return (False, f"Draft started, not built yet: {title}", url, title)
    return (True, f"Built, not published: {title}", url, title)


def _last_message(
    company: dict[str, Any],
    calls: list[dict[str, Any]],
    leads: list[dict[str, Any]],
    quotes: list[dict[str, Any]],
) -> tuple[str, str, tuple[float, str]]:
    candidates: list[tuple[tuple[float, str], str, str]] = []

    def add(at: Any, message: str) -> None:
        cleaned = _one_line(message, 180)
        if not cleaned:
            return
        stamp = _stamp(at)
        if stamp == (0.0, "") and not _day(at):
            return
        candidates.append((stamp, cleaned, _day(at)))

    for call in calls[:5]:
        notes = _safe(call.get("notes") or "", 140)
        label = _call_outcome_label(str(call.get("outcome") or ""))
        add(
            call.get("called_at") or call.get("created_at"),
            f"Call note: {notes}" if notes else f"Call logged: {label}.",
        )
    for lead in leads[:5]:
        reply = _safe(lead.get("reply_body") or "", 150)
        if reply:
            add(lead.get("replied_at") or lead.get("updated_at"), f"They replied: {reply}")
        if lead.get("sent_at"):
            add(lead.get("sent_at"), f"Outreach email sent to {lead.get('email') or 'them'}.")
    for quote in quotes[:5]:
        for item in quote.get("activity") or []:
            if not isinstance(item, dict):
                continue
            action = _safe(item.get("action") or "", 80)
            detail = _safe(item.get("detail") or "", 120)
            text = f"{action}: {detail}" if action and detail else action or detail
            add(item.get("at") or quote.get("updated_at"), text)
        reply = _safe(quote.get("reply_body") or "", 140)
        if reply and quote.get("reply_status") == "sent":
            add(quote.get("updated_at") or quote.get("created_at"), f"Reply sent: {reply}")
        if quote.get("need"):
            add(
                quote.get("created_at"),
                f"Quote request: {_safe(quote.get('need'), 140)}",
            )
    note = _safe(company.get("call_sheet_note") or "", 160)
    if note:
        add(
            company.get("last_touched_at") or company.get("call_sheet_day"),
            f"Last call: {note}",
        )
    if not candidates:
        return ("No message yet", "", (0.0, ""))
    stamp, message, day = max(candidates, key=lambda item: item[0])
    return (message, day, stamp)


def _price_info(
    company: dict[str, Any], quotes: list[dict[str, Any]]
) -> tuple[str, int | None]:
    cents = company.get("accepted_price_cents")
    currency = str(company.get("accepted_price_currency") or "CAD")
    if cents is None:
        for quote in quotes:
            if quote.get("accepted_price_cents") is not None:
                cents = quote.get("accepted_price_cents")
                currency = str(quote.get("price_currency") or currency)
                break
    if cents is not None:
        return (f"Quoted {_money(int(cents), currency)}", int(cents))
    suggested = None
    for quote in quotes:
        if quote.get("price_recommended_cents") is not None:
            suggested = quote
            break
    if suggested is not None:
        return (
            f"Not quoted yet; suggested {_money(int(suggested['price_recommended_cents']), str(suggested.get('price_currency') or currency))}",
            None,
        )
    return ("Not quoted yet", None)


def _contact_name(
    company: dict[str, Any], quotes: list[dict[str, Any]], leads: list[dict[str, Any]]
) -> str:
    for quote in quotes:
        name = _safe(quote.get("name") or "", 100)
        if name:
            return name
    for lead in leads:
        profile = lead.get("profile") or {}
        name = _safe(
            profile.get("owner_name")
            or profile.get("contact_person")
            or lead.get("owner_name")
            or "",
            100,
        )
        if name:
            return name
    profile = _profile(company.get("research_profile"))
    return _safe(
        profile.get("owner_name") or profile.get("contact_person") or "",
        100,
    )


def _source_label(
    company: dict[str, Any],
    leads: list[dict[str, Any]],
    quotes: list[dict[str, Any]],
    payments: list[dict[str, Any]],
) -> str:
    source = _safe(company.get("source") or "", 100)
    paid = any(str(payment.get("status") or "") == "paid" for payment in payments)
    if company.get("status") == "sold" or paid:
        return "Past customer"
    if (
        company.get("status") == "interested"
        or company.get("call_sheet_outcome") == "interested"
        or any(lead.get("reply_classification") == "interested" for lead in leads)
    ):
        return "Replied interested"
    profile = _profile(company.get("research_profile"))
    if (
        leads
        or "research" in source.lower()
        or (profile and not source)
    ):
        return "Found by research"
    if source:
        return source
    if quotes:
        return _safe(quotes[0].get("source") or "tzhhmsites quote form", 100)
    return "Source not recorded"


def _next_step(
    company: dict[str, Any],
    calls: list[dict[str, Any]],
    sites: list[dict[str, Any]],
    quotes: list[dict[str, Any]],
    next_date: str,
    price_cents: int | None,
    source: str,
) -> str:
    if next_date:
        return f"Call back on {next_date}."
    if company.get("status") == "sold":
        return "Past customer. Check in or ask for a referral."
    if company.get("call_sheet_outcome") == "not_now":
        return "They said not now. Try again later."
    site_built, _, _, _ = _site_info(sites)
    if site_built:
        site = sites[0]
        if site.get("published"):
            return "Site is live. Ask if they need any changes."
        return "Site is built. Ask for their text or feedback."
    if quotes and price_cents is not None:
        return "Confirm the deposit and start the build."
    if source == "Replied interested":
        return "They are interested. Call and confirm the next step."
    if quotes:
        return "Call about the quote and confirm what they need."
    if not calls:
        return "First call. Ask what they need."
    return "Call and ask what they need next."


def _talking_points(
    company: dict[str, Any],
    calls: list[dict[str, Any]],
    leads: list[dict[str, Any]],
    quotes: list[dict[str, Any]],
    sites: list[dict[str, Any]],
    *,
    source: str,
    contact: str,
    phone: str,
    price_text: str,
    price_cents: int | None,
    last_message: str,
    last_day: str,
    next_date: str,
) -> list[str]:
    points: list[str] = []

    if source == "Past customer":
        points.append("Past customer. Thank them and ask how the last site is working.")
    elif source == "Replied interested":
        points.append("They replied interested. Mention their reply and ask what matters most.")
    elif source == "Found by research":
        points.append("Found by research. Mention their website and ask if now is a good time.")
    elif source != "Source not recorded":
        points.append(f"Source: {source}. Ask how they heard about TZHHMsites.")
    else:
        points.append("No source on record. Ask how they found TZHHMsites.")

    if not phone:
        points.append("No phone on record. Ask for the number before you call.")
    if not contact:
        points.append("No contact name on record. Ask who handles the website.")
    elif phone:
        points.append(f"Ask for {contact} and confirm they handle the website.")

    quote = quotes[0] if quotes else None
    need = _safe(quote.get("need") or "", 110) if quote else ""
    if need:
        points.append(f"They asked for: {need}.")
    elif quotes:
        points.append("Quote on record. Confirm what they need.")
    else:
        points.append("No quote on record. Ask what they need and if they have a website.")

    if price_cents is not None:
        quoted = price_text.removeprefix("Quoted ")
        points.append(f"You quoted {quoted}. Confirm the deposit.")
    elif quote is not None and quote.get("price_recommended_cents") is not None:
        points.append("Price is not quoted yet. Confirm the scope before you quote.")
    elif quote is not None:
        points.append("No price quoted yet. Confirm the scope before you quote.")

    site_built, _, _, _ = _site_info(sites)
    if sites:
        site = sites[0]
        if site.get("published"):
            points.append("The site is live. Ask if they want any changes.")
        elif site_built:
            points.append("The site is built and waiting for their text.")
        else:
            points.append("A draft exists but the site is not finished. Tell them it is in progress.")
    elif quote is not None:
        points.append("No site built yet. Confirm the pages they need.")

    if next_date:
        points.append(f"Next call is set for {next_date}. Confirm it still works.")
    elif last_message != "No message yet" and last_day:
        points.append(f"Last message was {last_day}. Ask if anything changed.")
    elif last_message == "No message yet":
        points.append("No message yet. Ask if now is a good time to talk.")

    extras = [
        "Confirm the best phone number and email for follow-up.",
        "Ask who decides on the website and the budget.",
        "Ask when they want the site to go live.",
    ]
    for extra in extras:
        if len(points) >= 3:
            break
        if extra not in points:
            points.append(extra)
    cleaned: list[str] = []
    for point in points:
        line = _one_line(point, 170)
        if line and line not in cleaned:
            cleaned.append(line)
    return cleaned[:5]


def _sheet_data(company: dict[str, Any], records: dict[str, Any]) -> dict[str, Any]:
    ctx = _context(company, records)
    company = ctx["company"]
    calls = ctx["calls"]
    quotes = ctx["quotes"]
    leads = ctx["leads"]
    payments = ctx["payments"]
    sites = ctx["sites"]

    reason = _dnc_reason(company, leads)
    if reason:
        raise DoNotCallError(reason)

    source = _source_label(company, leads, quotes, payments)
    contact = _contact_name(company, quotes, leads)
    phone = _safe(company.get("phone") or "", 80)
    if not phone:
        for lead in leads:
            if lead.get("phone"):
                phone = _safe(lead["phone"], 80)
                break
    if not phone:
        for quote in quotes:
            if quote.get("phone"):
                phone = _safe(quote["phone"], 80)
                break
    site_built, site_status, site_url, site_title = _site_info(sites)
    price_text, price_cents = _price_info(company, quotes)
    last_message, last_day, last_stamp = _last_message(company, calls, leads, quotes)
    next_date = _next_date(company, calls)
    next_step = _next_step(
        company, calls, sites, quotes, next_date, price_cents, source
    )
    points = _talking_points(
        company,
        calls,
        leads,
        quotes,
        sites,
        source=source,
        contact=contact,
        phone=phone,
        price_text=price_text,
        price_cents=price_cents,
        last_message=last_message,
        last_day=last_day,
        next_date=next_date,
    )

    if source == "Replied interested" or company.get("call_sheet_outcome") == "interested":
        priority = 0
    elif (
        company.get("status") in ("new", "call_booked")
        or next_date
        or not calls
        or any(quote.get("status") == "new" for quote in quotes)
        or any(lead.get("reply_classification") for lead in leads)
    ):
        priority = 1
    else:
        priority = 2

    return {
        "company_id": str(company["id"]),
        "company_name": _safe(company.get("company_name") or "Company", 160),
        "contact_name": contact,
        "phone": phone,
        "source": source,
        "status": str(company.get("status") or "new"),
        "site_built": site_built,
        "site_status": site_status,
        "site_title": site_title,
        "site_url": site_url,
        "price_quoted": price_text,
        "price_quoted_cents": price_cents,
        "last_message": last_message,
        "last_message_day": last_day,
        "last_contact_day": last_day,
        "next_step": next_step,
        "next_call_date": next_date,
        "call_sheet_outcome": str(company.get("call_sheet_outcome") or ""),
        "call_sheet_note": _safe(company.get("call_sheet_note") or "", 500),
        "talking_points": points,
        "priority": priority,
        "_sort_stamp": last_stamp,
    }


def _list_item(sheet: dict[str, Any]) -> dict[str, Any]:
    return {
        "company_id": sheet["company_id"],
        "company_name": sheet["company_name"],
        "last_contact_day": sheet["last_contact_day"],
        "next_step": sheet["next_step"],
        "source": sheet["source"],
        "status": sheet["status"],
        "priority": sheet["priority"],
        "next_call_date": sheet["next_call_date"],
    }


def _public_sheet(sheet: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in sheet.items() if not key.startswith("_")}


def build_call_sheet(
    path: str | Path, user_id: str, company_id: str
) -> dict[str, Any]:
    records = _load_records(path, user_id)
    company = next(
        (
            item
            for item in records["companies"]
            if str(item.get("id")) == str(company_id)
        ),
        None,
    )
    if company is None:
        raise LookupError("Company not found.")
    return _public_sheet(_sheet_data(company, records))


def list_call_sheets(path: str | Path, user_id: str) -> dict[str, Any]:
    records = _load_records(path, user_id)
    items: list[dict[str, Any]] = []
    hidden: list[dict[str, Any]] = []
    for company in records["companies"]:
        ctx = _context(company, records)
        reason = _dnc_reason(company, ctx["leads"])
        if reason:
            hidden_at = company.get("do_not_call_at")
            if not hidden_at:
                for lead in ctx["leads"]:
                    if lead.get("do_not_contact"):
                        hidden_at = lead.get("do_not_contact_at") or lead.get("updated_at")
                        break
            hidden.append(
                {
                    "company_id": str(company["id"]),
                    "company_name": _safe(company.get("company_name") or "Company", 160),
                    "reason": reason,
                    "marked_at": str(hidden_at or ""),
                }
            )
            continue
        items.append(_sheet_data(company, records))
    items.sort(
        key=lambda sheet: (
            int(sheet["priority"]),
            sheet["next_call_date"] or "9999-12-31",
            -sheet["_sort_stamp"][0],
            sheet["company_name"].lower(),
        )
    )
    return {
        "items": [_list_item(item) for item in items],
        "hidden": hidden,
    }


def save_call_sheet_outcome(
    path: str | Path,
    user_id: str,
    company_id: str,
    *,
    outcome: str,
    note: str = "",
    next_date: str | None = None,
    caller_name: str = "Owner",
) -> dict[str, Any]:
    cleaned_outcome = str(outcome or "").strip()
    if cleaned_outcome not in CALLOUT_OUTCOMES:
        raise ValueError("Choose Interested, Not now, or Do not call again.")
    store = BusinessFoundationStore(path)
    company = store.get_company(user_id, company_id)
    records = _load_records(path, user_id)
    ctx = _context(company, records)
    reason = _dnc_reason(company, ctx["leads"])
    if reason:
        raise DoNotCallError(reason)

    default_note = {
        "interested": "Interested on the call.",
        "not_now": "Not now.",
        "do_not_call": DNC_DEFAULT_REASON,
    }[cleaned_outcome]
    clean_note = _one_line(note, 500) or default_note
    clean_next = ""
    if cleaned_outcome != "do_not_call" and next_date and str(next_date).strip():
        try:
            clean_next = date.fromisoformat(str(next_date).strip()[:10]).isoformat()
        except ValueError as exc:
            raise ValueError("Next date must use YYYY-MM-DD.") from exc

    checklist = {
        "contacted": True,
        "decision_maker_reached": cleaned_outcome == "interested",
        "interested": cleaned_outcome == "interested",
        "price_discussed": False,
        "follow_up_required": bool(clean_next) and cleaned_outcome == "not_now",
        "sold": False,
    }
    store.create_call(
        user_id,
        {
            "company_id": company_id,
            "caller_name": caller_name or "Owner",
            "outcome": "interested" if cleaned_outcome == "interested" else "not_interested",
            "notes": clean_note,
            "next_follow_up": clean_next or None,
            "checklist": checklist,
        },
    )

    stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
    today = date.today().isoformat()
    if company.get("status") == "sold":
        new_status = "sold"
    elif cleaned_outcome == "interested":
        new_status = "interested"
    else:
        new_status = "lost"
    with connect(path) as connection:
        if cleaned_outcome == "do_not_call":
            connection.execute(
                "UPDATE business_companies SET status = ?, last_touched_at = ?,"
                " call_sheet_outcome = ?, call_sheet_note = ?, call_sheet_day = ?,"
                " next_call_date = NULL, do_not_call = 1, do_not_call_at = ?,"
                " do_not_call_reason = ? WHERE id = ? AND user_id = ?",
                (
                    new_status,
                    stamp,
                    cleaned_outcome,
                    clean_note,
                    today,
                    stamp,
                    clean_note,
                    company_id,
                    user_id,
                ),
            )
        else:
            connection.execute(
                "UPDATE business_companies SET status = ?, last_touched_at = ?,"
                " call_sheet_outcome = ?, call_sheet_note = ?, call_sheet_day = ?,"
                " next_call_date = ? WHERE id = ? AND user_id = ?",
                (
                    new_status,
                    stamp,
                    cleaned_outcome,
                    clean_note,
                    today,
                    clean_next or None,
                    company_id,
                    user_id,
                ),
            )
        connection.commit()

    if cleaned_outcome == "do_not_call":
        return {
            "do_not_call": True,
            "hidden_reason": clean_note,
            "sheet": None,
        }
    return {
        "do_not_call": False,
        "hidden_reason": "",
        "sheet": build_call_sheet(path, user_id, company_id),
    }
