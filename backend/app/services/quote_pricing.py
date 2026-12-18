"""Dynamic quote pricing for Nexus Business.

Nexus reads the scope in a quote request, asks the existing Nexus model router
for a recommended price with a low-high range and plain reasons, and stores the
suggestion on the quote. Nothing here sends a price to a customer or spends
money. The owner accepts or edits the price before it becomes the quote price.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Mapping

from app.services.business_foundation_store import BusinessFoundationStore
from app.services.site_builder import detect_kind

logger = logging.getLogger(__name__)

CURRENCY = "CAD"
MIN_PRICE_CENTS = 150_00
MAX_PRICE_CENTS = 500_000_00
FAILED_PRICE_MESSAGE = (
    "Nexus could not suggest a price right now. Add a price by hand."
)
PRICING_CONTEXT = (
    "You are pricing a small web studio quote for tzhhmsites in Toronto. "
    "Give a fair one-time project price in Canadian dollars based only on the "
    "scope the customer described. There are no fixed packages or price menu. "
    "Never invent discounts or promotions. If the scope is vague, widen the "
    "range and lower the confidence. Reply with only one JSON object and no "
    "extra text. Money is safe: this suggestion is shown to the owner only."
)

_NUMBER_WORDS = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
}

_FEATURE_PATTERNS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("Booking", ("book", "booking", "appointment", "reservation", "reserve", "schedule", "scheduling")),
    ("Payments", ("payment", "payments", "checkout", "stripe", "paypal", "online store", "e-commerce", "ecommerce", "cart", "shop", "take payment", "sell online", "ordering", "order online")),
    ("Forms", ("form", "forms", "contact form", "quote form", "application", "request form", "intake")),
    ("Customer accounts", ("login", "log in", "sign in", "sign up", "account", "accounts", "portal", "member", "members")),
    ("Dashboard", ("dashboard", "admin panel", "admin", "back office")),
    ("Multiple languages", ("bilingual", "multilingual", "french", "spanish", "mandarin", "cantonese", "arabic", "punjabi", "tagalog", "portuguese", "two languages", "multiple languages", "translation")),
    ("Blog or news", ("blog", "news", "articles", "cms")),
    ("Events or calendar", ("event", "events", "calendar", "tickets", "ticketing")),
    ("Calculator", ("calculator", "estimate", "estimator")),
    ("Inventory", ("inventory", "stock", "catalog", "catalogue", "products")),
    ("Seo", ("seo", "search engine", "google ranking", "google listing")),
    ("Redesign", ("redesign", "refresh", "rebuild", "migrate", "migration", "existing site", "old site")),
    ("Copywriting", ("copywriting", "copy", "content writing", "write the content")),
    ("Chat or messaging", ("live chat", "chat", "messaging", "whatsapp")),
)

_URGENT_PATTERNS = (
    "asap",
    "urgent",
    "rush",
    "right away",
    "this week",
    "by next week",
    "by friday",
    "deadline",
    "quickly",
    "as soon as possible",
    "soon as possible",
)

_PAGE_WORD_PATTERN = re.compile(
    r"\b(\d{1,3}|" + "|".join(_NUMBER_WORDS) + r")\s*(?:-|to)?\s*(?:page|pages|screen|screens|section|sections|step|steps)\b",
    re.IGNORECASE,
)
_PAGE_COUNT_PATTERN = re.compile(
    r"\b(\d{1,3})\s*(?:-|to)\s*(\d{1,3})\s*(?:page|pages|screen|screens|section|sections|step|steps)\b",
    re.IGNORECASE,
)
_SINGLE_PAGE_PATTERN = re.compile(
    r"\b(one[- ]page|single[- ]page|landing page|splash page)\b", re.IGNORECASE
)
_MULTI_PAGE_PATTERN = re.compile(
    r"\b(multi[- ]page|several pages|a few pages|multiple pages|many pages)\b",
    re.IGNORECASE,
)


def _plain(text: Any, limit: int = 4000) -> str:
    return " ".join(str(text or "").replace("\x00", "").split())[:limit]


def extract_scope(need: Any) -> dict[str, Any]:
    """Read the scope signals from the quote text in plain words."""
    text = _plain(need, 6000)
    lower = text.lower()
    words = re.findall(r"[a-z0-9$]+", lower)
    kind = detect_kind(text)
    pages: int | None = None
    page_range = _PAGE_COUNT_PATTERN.search(lower)
    if page_range:
        first = int(page_range.group(1))
        second = int(page_range.group(2))
        pages = max(first, second)
    else:
        for match in _PAGE_WORD_PATTERN.finditer(lower):
            token = match.group(1).lower()
            value = int(token) if token.isdigit() else _NUMBER_WORDS.get(token)
            if value and 1 <= value <= 100:
                pages = value if pages is None else max(pages, value)
    if pages is None:
        if _SINGLE_PAGE_PATTERN.search(lower):
            pages = 1
        elif _MULTI_PAGE_PATTERN.search(lower):
            pages = None
    features: list[str] = []
    for label, cues in _FEATURE_PATTERNS:
        if any(cue in lower for cue in cues):
            if label not in features:
                features.append(label)
    urgency = ""
    if any(cue in lower for cue in _URGENT_PATTERNS):
        urgency = "urgent"
    elif any(cue in lower for cue in ("no rush", "not urgent", "flexible", "whenever", "next month", "next quarter")):
        urgency = "flexible"
    # A quote is vague when the customer gives little to price against.
    vague = bool(
        len(words) < 10
        or (pages is None and not features and len(words) < 25)
        or lower in {"website", "a website", "new website", "site", "a site", "app", "an app"}
    )
    baseline = "Web app" if kind == "app" else "Website"
    if pages == 1 and kind == "site":
        baseline = "One-page website"
    elif pages and pages > 1 and kind == "site":
        baseline = f"{pages}-page website"
    return {
        "kind": kind,
        "kind_label": "Web app" if kind == "app" else "Website",
        "baseline": baseline,
        "pages": pages,
        "features": features,
        "urgency": urgency,
        "vague": vague,
    }


def describe_scope(scope: Mapping[str, Any]) -> str:
    parts: list[str] = []
    baseline = str(scope.get("baseline") or "").strip()
    if baseline:
        parts.append(baseline)
    features = [str(item) for item in (scope.get("features") or []) if str(item).strip()]
    if features:
        parts.append(", ".join(features))
    urgency = str(scope.get("urgency") or "").strip()
    if urgency == "urgent":
        parts.append("urgent timing")
    elif urgency == "flexible":
        parts.append("flexible timing")
    if scope.get("vague"):
        parts.append("vague scope")
    return " · ".join(parts)


def pricing_prompt(quote: Mapping[str, Any], scope: Mapping[str, Any]) -> str:
    scope_text = describe_scope(scope) or "Not clear from the request"
    return (
        "Price this tzhhmsites quote request.\n\n"
        f"Customer business: {_plain(quote.get('business_name'), 200) or 'not provided'}\n"
        f"What they need:\n{_plain(quote.get('need'), 4000)}\n\n"
        f"Customer budget range: {_plain(quote.get('budget'), 160) or 'not provided'}\n"
        f"Nexus read the scope as: {scope_text}\n\n"
        "Use only the request above. Do not use fixed packages or a price menu. "
        "Do not invent discounts, promotions or extra work. Prices are one-time "
        "project prices in Canadian dollars. Give a recommended price, a "
        "realistic low-high range around it, and 3 to 5 short plain reasons that "
        "point to what the customer asked for. If the request is vague, widen the "
        "range, set confidence to low and write a short confidence note that "
        "says the scope is vague and what to confirm before a firm quote.\n\n"
        "Return ONLY one JSON object with these keys:\n"
        '{"recommended": whole CAD dollars, "low": whole CAD dollars, '
        '"high": whole CAD dollars, "reasons": ["plain reason", ...], '
        '"confidence": "high" | "medium" | "low", '
        '"confidence_note": "short plain note or empty string"}\n'
    )


def _money_value(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        number = float(value)
    else:
        text = str(value).strip().lower()
        text = re.sub(r"(cad|canadian dollar[s]?|\$|,|\s)", "", text)
        try:
            number = float(text)
        except ValueError:
            return None
    if number <= 0 or number != number or number in (float("inf"), float("-inf")):
        return None
    return int(round(number * 100))


def _find_json_object(text: str) -> dict[str, Any]:
    raw = str(text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z0-9_-]*\s*", "", raw)
        raw = re.sub(r"\s*```$", "", raw)
    candidates = [raw]
    start = raw.find("{")
    end = raw.rfind("}")
    if start != -1 and end > start:
        candidates.append(raw[start : end + 1])
    for candidate in candidates:
        try:
            parsed = json.loads(candidate)
        except (TypeError, ValueError):
            continue
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("The model reply was not a JSON object.")


def _pick(item: Mapping[str, Any], names: tuple[str, ...]) -> Any:
    for name in names:
        if name in item and item[name] not in (None, ""):
            return item[name]
    return None


def _clean_reasons(value: Any) -> list[str]:
    if isinstance(value, str):
        raw_items = re.split(r"[\n;]+", value)
    elif isinstance(value, list):
        raw_items = value
    else:
        raw_items = []
    reasons: list[str] = []
    for item in raw_items:
        text = _plain(item, 240)
        if text and text not in reasons:
            reasons.append(text)
        if len(reasons) >= 5:
            break
    return reasons


def parse_price_suggestion(text: str, scope: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Parse and validate a model price suggestion."""
    payload = _find_json_object(text)
    # Preferred keys are whole CAD dollars. Also tolerate *_cents keys.
    recommended = _money_value(
        _pick(payload, ("recommended", "recommended_cad", "recommended_price", "price"))
    )
    low = _money_value(_pick(payload, ("low", "low_cad", "low_price", "minimum")))
    high = _money_value(_pick(payload, ("high", "high_cad", "high_price", "maximum")))
    if recommended is None:
        recommended = _money_value(
            _pick(payload, ("recommended_cents", "price_cents"))
        ) if payload.get("recommended_cents") is not None or payload.get("price_cents") is not None else None
    if low is None and payload.get("low_cents") is not None:
        low = _money_value(payload.get("low_cents"))
    if high is None and payload.get("high_cents") is not None:
        high = _money_value(payload.get("high_cents"))
    # If the model used *_cents keys the value is already in cents.
    if payload.get("recommended_cents") is not None:
        try:
            recommended = int(payload["recommended_cents"])
        except (TypeError, ValueError):
            pass
    if payload.get("low_cents") is not None:
        try:
            low = int(payload["low_cents"])
        except (TypeError, ValueError):
            pass
    if payload.get("high_cents") is not None:
        try:
            high = int(payload["high_cents"])
        except (TypeError, ValueError):
            pass
    if recommended is None or low is None or high is None:
        raise ValueError("The price suggestion is missing an amount.")
    if low > high:
        low, high = high, low
    if not (MIN_PRICE_CENTS <= low <= recommended <= high <= MAX_PRICE_CENTS):
        raise ValueError("The price suggestion amounts are out of order or out of range.")
    reasons = _clean_reasons(payload.get("reasons"))
    if not reasons:
        raise ValueError("The price suggestion has no reasons.")
    confidence = str(payload.get("confidence") or "medium").strip().lower()
    if confidence not in {"high", "medium", "low"}:
        confidence = "medium"
    note = _plain(payload.get("confidence_note") or payload.get("note"), 300)
    scope_info = dict(scope or {})
    if scope_info.get("vague"):
        if confidence != "low":
            confidence = "low"
        if not note:
            note = (
                "The scope is vague, so this range is wide. Confirm the pages, "
                "features and timing before you send a firm quote."
            )
    if confidence == "low" and not note:
        note = "The scope is not fully clear, so confirm details before a firm quote."
    return {
        "recommended_cents": int(recommended),
        "low_cents": int(low),
        "high_cents": int(high),
        "currency": CURRENCY,
        "reasons": reasons,
        "confidence": confidence,
        "confidence_note": note,
    }


def suggest_price_from_gateway(
    quote: Mapping[str, Any], gateway: Any
) -> dict[str, Any]:
    """Ask the existing Nexus model router for a price suggestion."""
    if gateway is None:
        raise ValueError("No model provider is configured.")
    scope = extract_scope(quote.get("need"))
    prompt = pricing_prompt(quote, scope)
    try:
        reply = gateway.reply(
            [{"role": "user", "content": prompt}],
            context=PRICING_CONTEXT,
            skip_examples=True,
            max_tokens=700,
        )
    except TypeError:
        # Older test fakes may not accept max_tokens.
        reply = gateway.reply(
            [{"role": "user", "content": prompt}],
            context=PRICING_CONTEXT,
            skip_examples=True,
        )
    if bool(getattr(reply, "is_mock", False)) or getattr(reply, "source", None) == "mock":
        raise ValueError("No model provider is connected to suggest a price.")
    text = str(getattr(reply, "text", "") or "").strip()
    if not text:
        raise ValueError("The model returned an empty price suggestion.")
    parsed = parse_price_suggestion(text, scope)
    parsed["scope"] = scope
    routing = getattr(reply, "routing", None)
    if isinstance(routing, Mapping):
        provider = str(routing.get("provider") or "").strip()
        model = str(routing.get("model") or "").strip()
        parsed["source"] = "/".join(part for part in (provider, model) if part)
    else:
        parsed["source"] = ""
    return parsed


def _format_money(cents: int, currency: str = CURRENCY) -> str:
    whole = int(cents) // 100
    return f"${whole:,} {currency}".strip()


def suggest_quote_price_for_quote(
    user_id: str,
    quote_id: str,
    *,
    database_path: str | Path | None = None,
    store: BusinessFoundationStore | None = None,
    gateway: Any = None,
    app: Any = None,
) -> dict[str, Any]:
    """Compute and save a price suggestion for one quote, failing safely."""
    if store is None:
        store = BusinessFoundationStore(database_path or "")
    quote = store.get_quote(user_id, quote_id)
    if gateway is None and app is not None:
        try:
            from app.services.sale_watch import build_gateway_for_user

            gateway = build_gateway_for_user(app, user_id)
        except Exception:  # noqa: BLE001 - keep the quote visible without a model
            logger.exception("Could not build a model gateway for quote pricing.")
            gateway = None
    try:
        suggestion = suggest_price_from_gateway(quote, gateway)
    except Exception as exc:  # noqa: BLE001 - a failed suggestion must not stop the quote
        logger.warning("Price suggestion failed for quote %s: %s", quote_id, exc)
        updated = store.update_quote_price_suggestion(
            user_id,
            quote_id,
            status="failed",
            error=FAILED_PRICE_MESSAGE,
        )
        try:
            store.add_quote_activity(
                user_id,
                quote_id,
                "Price suggestion unavailable",
                "Nexus could not suggest a price. Add a price by hand.",
                status="failed",
            )
        except Exception:  # noqa: BLE001 - logging must not stop the flow
            logger.exception("Could not log pricing failure for %s.", quote_id)
        return updated
    updated = store.update_quote_price_suggestion(
        user_id,
        quote_id,
        status="ready",
        recommended_cents=suggestion["recommended_cents"],
        low_cents=suggestion["low_cents"],
        high_cents=suggestion["high_cents"],
        currency=suggestion["currency"],
        reasons=suggestion["reasons"],
        confidence=suggestion["confidence"],
        confidence_note=suggestion["confidence_note"],
        scope=suggestion.get("scope") or {},
        source=suggestion.get("source") or "",
    )
    detail = (
        f"Recommended {_format_money(suggestion['recommended_cents'])} "
        f"(range {_format_money(suggestion['low_cents'], '')}–"
        f"{_format_money(suggestion['high_cents'])})."
    )
    try:
        store.add_quote_activity(
            user_id,
            quote_id,
            "Suggested a quote price",
            detail,
            status="ok",
        )
    except Exception:  # noqa: BLE001 - logging must not stop the flow
        logger.exception("Could not log price suggestion for %s.", quote_id)
    return updated
