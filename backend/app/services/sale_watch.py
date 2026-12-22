"""Sale watch: check watched product pages and update built sites.

The checker fetches each product page through the same public-address guard,
redirect checks, timeout and response-size cap as ``read_url``. It reads a
price and sale state from JSON-LD, Open Graph/meta tags, or clear visible price
text. When the price or sale state changes, it asks the existing website
builder to revise the site, then republishes it. A failed revise or republish
keeps the old live site and records the error for the owner.
"""

from __future__ import annotations

import html as html_lib
import json
import logging
import re
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Callable, Mapping
from urllib.parse import unquote, urlsplit

from app.core.config import load_gateway_settings, settings
from app.db import LOCAL_USER_ID
from app.personality import system_prompt
from app.services.built_site_store import BuiltSiteStore
from app.services.clock import clock_context, now_utc, resolve_timezone
from app.services.model_gateway import (
    ModelGateway,
    ProviderBusyError,
    ProviderError,
)
from app.services.nexus_router import pool_for_user_id
from app.services.site_builder import (
    BUILD_MAX_TOKENS,
    EMPTY_REPLY_MESSAGE,
    INVALID_HTML_MESSAGE,
    NO_PROVIDER_MESSAGE,
    PROVIDER_FAILURE_MESSAGE,
    TRUNCATED_REPLY_MESSAGE,
    WEBSITE_BUILDING_RULES,
    extract_html,
    provider_details,
    provider_failure_message,
    revise_prompt,
    sanitize_site_html,
)
from app.services.site_guide import (
    evaluate_guide,
    guide_failure_message,
    guide_repair_prompt,
)
from app.services.web_tools import SafeFetcher, ToolError, validate_public_url

logger = logging.getLogger(__name__)

WATCH_NAME_LIMIT = 120
WATCH_URL_LIMIT = 2048
SALE_WATCH_INTERVAL_SECONDS = 6 * 60 * 60

_CURRENCY_CODES = (
    "CAD",
    "USD",
    "AUD",
    "NZD",
    "EUR",
    "GBP",
    "INR",
    "JPY",
    "CHF",
    "SEK",
    "NOK",
    "DKK",
    "SGD",
    "HKD",
    "MXN",
    "BRL",
    "ZAR",
)
_CURRENCY_SYMBOLS = {
    "USD": "$",
    "CAD": "CA$",
    "AUD": "A$",
    "NZD": "NZ$",
    "EUR": "€",
    "GBP": "£",
    "JPY": "¥",
    "INR": "₹",
}
_PRICE_TOKEN = re.compile(
    r"(?P<prefix>(?:CAD|AUD|NZD|USD|CA|AU|NZ|US|C|A)?\$|€|£|¥|₹"
    r"|\b(?:" + "|".join(_CURRENCY_CODES) + r")\b)"
    r"\s*(?P<num>\d[\d.,]*)"
    r"|(?P<num2>\d[\d.,]*)\s*(?P<suffix>\b(?:"
    + "|".join(_CURRENCY_CODES)
    + r")\b)",
    re.IGNORECASE,
)
_JSON_LD_RE = re.compile(
    r"<script\b[^>]*type\s*=\s*[\"']application/ld\+json[\"'][^>]*>(.*?)</script\s*>",
    re.IGNORECASE | re.DOTALL,
)
_META_RE = re.compile(r"<meta\b[^>]*>", re.IGNORECASE | re.DOTALL)
_ATTR_RE = re.compile(
    r"([a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|([^\s\"'>]+))"
)
_TITLE_RE = re.compile(r"<title\b[^>]*>(.*?)</title\s*>", re.IGNORECASE | re.DOTALL)
_H1_RE = re.compile(r"<h1\b[^>]*>(.*?)</h1\s*>", re.IGNORECASE | re.DOTALL)
_OLD_ELEMENT_RE = re.compile(
    r"<(del|s|strike)\b[^>]*>(.*?)</\1\s*>"
    r"|<(span|div|p|small|b|strong|em)\b[^>]*class\s*=\s*[\"']([^\"']*)[\"'][^>]*>"
    r"(.*?)</\3\s*>",
    re.IGNORECASE | re.DOTALL,
)
_OLD_CLASS_TOKENS = {
    "old",
    "was",
    "compare",
    "strike",
    "strikethrough",
    "regular",
    "original",
    "list",
    "old-price",
    "was-price",
    "compare-at-price",
    "strikethrough-price",
    "regular-price",
    "list-price",
    "original-price",
}
_OLD_CLASS_PREFIXES = (
    "old-price",
    "was-price",
    "compare-at",
    "strikethrough",
    "regular-price",
    "list-price",
    "original-price",
)
_SCRIPT_STYLE_RE = re.compile(
    r"<(script|style|noscript|svg)\b[^>]*>.*?</\1\s*>",
    re.IGNORECASE | re.DOTALL,
)
_TAG_RE = re.compile(r"<[^>]+>")
_SALE_WORD_RE = re.compile(
    r"\b(?:on\s+sale|sale|clearance|discount|save|deal|special|reduced|off)\b|%\s*off",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ProductPrice:
    price_cents: int | None
    currency: str
    price_text: str
    on_sale: bool
    source: str
    title: str = ""


class SaleWatchError(RuntimeError):
    """A sale-watch step failed; the message is safe to show to the owner."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _clean_text(value: str, limit: int = 300) -> str:
    cleaned = " ".join(str(value or "").split())
    return cleaned[:limit]


def _currency_from_text(value: str) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    upper = text.upper()
    for code in _CURRENCY_CODES:
        if re.search(rf"\b{code}\b", upper):
            return code
    if re.search(r"(?:CAD|CA|C)\s*\$", upper):
        return "CAD"
    if re.search(r"(?:AUD|AU|A)\s*\$", upper):
        return "AUD"
    if re.search(r"(?:NZD|NZ)\s*\$", upper):
        return "NZD"
    if re.search(r"(?:USD|US)\s*\$", upper):
        return "USD"
    if "$" in text:
        return "USD"
    if "€" in text:
        return "EUR"
    if "£" in text:
        return "GBP"
    if "¥" in text:
        return "JPY"
    if "₹" in text:
        return "INR"
    return ""


def _parse_amount(value: Any) -> int | None:
    raw = str(value or "").strip()
    if not raw:
        return None
    # Keep digits and decimal separators only.
    cleaned = re.sub(r"[^\d.,]", "", raw)
    if not cleaned or not re.search(r"\d", cleaned):
        return None
    if "," in cleaned and "." in cleaned:
        if cleaned.rfind(",") > cleaned.rfind("."):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif "," in cleaned:
        if re.search(r",\d{2}$", cleaned):
            cleaned = cleaned.replace(".", "").replace(",", ".")
        else:
            cleaned = cleaned.replace(",", "")
    elif cleaned.count(".") > 1:
        parts = cleaned.split(".")
        cleaned = "".join(parts[:-1]) + "." + parts[-1]
    try:
        amount = Decimal(cleaned)
    except InvalidOperation:
        return None
    if amount <= 0 or amount > Decimal("10000000"):
        return None
    return int((amount * 100).quantize(Decimal("1")))


def format_price(cents: int | None, currency: str = "") -> str:
    if cents is None:
        return ""
    amount = Decimal(int(cents)) / Decimal(100)
    code = (currency or "").strip().upper()
    symbol = _CURRENCY_SYMBOLS.get(code)
    if symbol:
        return f"{symbol}{amount:,.2f}"
    if code:
        return f"{amount:,.2f} {code}"
    return f"{amount:,.2f}"


def _price_from_token(
    raw: str, prefix: str = "", suffix: str = "", context: str = ""
) -> tuple[int | None, str, str]:
    cents = _parse_amount(raw)
    currency = _currency_from_text(prefix) or _currency_from_text(suffix)
    if not currency:
        currency = _currency_from_text(context)
    if cents is None:
        return None, currency, ""
    return cents, currency, format_price(cents, currency)


def _find_prices(text: str) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    for match in _PRICE_TOKEN.finditer(text or ""):
        raw = match.group("num") or match.group("num2") or ""
        prefix = match.group("prefix") or ""
        suffix = match.group("suffix") or ""
        cents, currency, formatted = _price_from_token(
            raw, prefix, suffix, text[max(0, match.start() - 30) : match.end() + 30]
        )
        if cents is None:
            continue
        found.append(
            {
                "start": match.start(),
                "end": match.end(),
                "cents": cents,
                "currency": currency,
                "price_text": formatted or raw,
                "raw": match.group(0),
            }
        )
    return found


def _extract_title(html: str) -> str:
    for pattern in (_TITLE_RE, _H1_RE):
        match = pattern.search(html or "")
        if match:
            title = _clean_text(
                html_lib.unescape(_TAG_RE.sub(" ", match.group(1))), 160
            )
            if title:
                return title
    tags = _meta_tags(html)
    return _clean_text(
        _first_meta(tags, "og:title", "twitter:title", "product:name"), 160
    )


def _iter_price_nodes(node: Any, parent_kind: str = ""):
    """Yield product/offer nodes without reading offers from events or other types."""
    if isinstance(node, list):
        for item in node:
            yield from _iter_price_nodes(item, parent_kind)
    elif isinstance(node, dict):
        kind = _json_type(node)
        is_product = "product" in kind
        is_offer = "offer" in kind and (
            not parent_kind or "product" in parent_kind or "offer" in parent_kind
        )
        if is_product or is_offer:
            yield node
        for key, value in node.items():
            if key == "offers" and is_product:
                continue
            yield from _iter_price_nodes(value, kind)


def _json_type(node: Mapping[str, Any]) -> str:
    raw = node.get("@type")
    if isinstance(raw, list):
        return " ".join(str(item) for item in raw).lower()
    return str(raw or "").lower()


def _offer_price(
    offer: Mapping[str, Any], parent: Mapping[str, Any] | None = None
) -> ProductPrice | None:
    parent = parent or {}
    direct = offer.get("price")
    if direct is None:
        direct = offer.get("salePrice")
    if direct is None:
        direct = offer.get("lowPrice")
    currency = str(
        offer.get("priceCurrency") or parent.get("priceCurrency") or ""
    ).strip().upper()
    list_price = offer.get("listPrice") or offer.get("strikethroughPrice")
    sale_price = offer.get("salePrice")
    specs = offer.get("priceSpecification") or parent.get("priceSpecification")
    if isinstance(specs, Mapping):
        specs = [specs]
    if isinstance(specs, list):
        for spec in specs:
            if not isinstance(spec, Mapping):
                continue
            spec_price = spec.get("price")
            spec_type = str(spec.get("priceType") or "").lower()
            if spec_price is None:
                continue
            if "sale" in spec_type:
                sale_price = spec_price
            elif "list" in spec_type:
                list_price = spec_price
            elif direct is None:
                direct = spec_price
            if not currency:
                currency = str(spec.get("priceCurrency") or "").strip().upper()
    current = sale_price if sale_price is not None else direct
    if current is None:
        current = list_price
    cents = _parse_amount(current)
    if cents is None:
        return None
    if not currency:
        currency = _currency_from_text(str(current))
    list_cents = _parse_amount(list_price) if list_price is not None else None
    availability = str(offer.get("availability") or parent.get("availability") or "")
    on_sale = bool(
        (sale_price is not None and (list_cents is None or cents <= list_cents))
        or (list_cents is not None and list_cents > cents)
        or "sale" in availability.lower()
        or "clearance" in availability.lower()
    )
    return ProductPrice(
        price_cents=cents,
        currency=currency,
        price_text=format_price(cents, currency),
        on_sale=on_sale,
        source="json-ld",
    )


def _parse_json_ld(html: str) -> ProductPrice | None:
    for match in _JSON_LD_RE.finditer(html or ""):
        raw = match.group(1).strip()
        if not raw:
            continue
        try:
            data = json.loads(raw)
        except (ValueError, TypeError):
            continue
        for node in _iter_price_nodes(data):
            if not isinstance(node, dict):
                continue
            offers = node.get("offers")
            if isinstance(offers, Mapping):
                offers = [offers]
            if isinstance(offers, list):
                for offer in offers:
                    if not isinstance(offer, Mapping):
                        continue
                    parsed = _offer_price(offer, node)
                    if parsed is not None:
                        return parsed
            if "price" in node or "salePrice" in node or "lowPrice" in node:
                parsed = _offer_price(node)
                if parsed is not None:
                    return parsed
    return None


def _meta_tags(html: str) -> dict[str, list[str]]:
    tags: dict[str, list[str]] = {}
    for match in _META_RE.finditer(html or ""):
        attrs: dict[str, str] = {}
        for attr in _ATTR_RE.finditer(match.group(0)):
            key = attr.group(1).lower()
            value = attr.group(2) or attr.group(3) or attr.group(4) or ""
            attrs[key] = html_lib.unescape(value).strip()
        key = (
            attrs.get("property")
            or attrs.get("name")
            or attrs.get("itemprop")
            or ""
        ).lower()
        content = attrs.get("content") or attrs.get("value") or ""
        if key and content:
            tags.setdefault(key, []).append(content)
    return tags


def _first_meta(tags: Mapping[str, list[str]], *keys: str) -> str:
    for key in keys:
        values = tags.get(key)
        if values:
            for value in values:
                if str(value).strip():
                    return str(value).strip()
    return ""


def _parse_open_graph(html: str) -> ProductPrice | None:
    tags = _meta_tags(html)
    regular = _first_meta(
        tags, "product:price:amount", "og:price:amount", "price", "product:low_price"
    )
    sale = _first_meta(tags, "product:sale_price:amount", "og:sale_price:amount")
    list_price = _first_meta(
        tags,
        "product:list_price:amount",
        "product:original_price:amount",
        "og:list_price:amount",
        "product:strikethrough_price:amount",
    )
    current = sale or regular
    if not current:
        return None
    cents = _parse_amount(current)
    if cents is None:
        return None
    currency = _first_meta(
        tags,
        "product:price:currency",
        "og:price:currency",
        "pricecurrency",
        "product:sale_price:currency",
    ).upper()
    if not currency:
        currency = _currency_from_text(current)
    list_cents = _parse_amount(list_price) if list_price else None
    availability = _first_meta(tags, "product:availability", "og:availability")
    on_sale = bool(
        sale
        or (list_cents is not None and list_cents > cents)
        or "sale" in availability.lower()
        or "clearance" in availability.lower()
    )
    return ProductPrice(
        price_cents=cents,
        currency=currency,
        price_text=format_price(cents, currency),
        on_sale=on_sale,
        source="open-graph",
    )


def _strip_old_price_elements(html: str) -> tuple[str, list[dict[str, Any]]]:
    old_prices: list[dict[str, Any]] = []

    def replace(match: re.Match[str]) -> str:
        if match.group(1):
            inner = match.group(2) or ""
        else:
            classes = {
                token.lower()
                for token in re.split(r"\s+", match.group(4) or "")
                if token
            }
            if not any(
                token in _OLD_CLASS_TOKENS
                or token.startswith(_OLD_CLASS_PREFIXES)
                for token in classes
            ):
                return match.group(0)
            inner = match.group(5) or ""
        text = html_lib.unescape(_TAG_RE.sub(" ", inner))
        old_prices.extend(_find_prices(text))
        return " "

    cleaned = _OLD_ELEMENT_RE.sub(replace, html or "")
    return cleaned, old_prices


def _visible_text(html: str) -> str:
    text = _SCRIPT_STYLE_RE.sub(" ", html or "")
    text = _TAG_RE.sub(" ", text)
    text = html_lib.unescape(text)
    return " ".join(text.split())


def _parse_visible_text(html: str) -> ProductPrice | None:
    cleaned_html, old_prices = _strip_old_price_elements(html)
    text = _visible_text(cleaned_html)
    prices = _find_prices(text)
    if not prices:
        return None
    current = prices[0]
    old_cents: int | None = None
    if old_prices:
        old_cents = max(
            (item["cents"] for item in old_prices if item.get("cents") is not None),
            default=None,
        )
    # Plain text like "Was $30.00, now $24.00" has no markup to strip.
    if len(prices) >= 2:
        between = text[prices[0]["end"] : prices[1]["start"]].lower()
        before = text[max(0, prices[0]["start"] - 24) : prices[0]["start"]].lower()
        if re.search(r"\b(?:was|regular(?:ly)?|originally|list|compare)\b", before) and re.search(
            r"\b(?:now|sale|only|today|save)\b", between
        ):
            old_cents = prices[0]["cents"]
            current = prices[1]
    on_sale = bool(
        old_cents is not None
        and old_cents > current["cents"]
        or _SALE_WORD_RE.search(
            text[max(0, current["start"] - 80) : current["end"] + 80]
        )
    )
    return ProductPrice(
        price_cents=current["cents"],
        currency=current["currency"],
        price_text=current["price_text"],
        on_sale=on_sale,
        source="text",
    )


def parse_product_page(html: str, url: str = "") -> ProductPrice:
    """Read the current price and sale state from one product page."""
    title = _extract_title(html)
    for parser in (_parse_json_ld, _parse_open_graph, _parse_visible_text):
        parsed = parser(html)
        if parsed is not None and parsed.price_cents is not None:
            return ProductPrice(
                price_cents=parsed.price_cents,
                currency=parsed.currency,
                price_text=parsed.price_text,
                on_sale=parsed.on_sale,
                source=parsed.source,
                title=title,
            )
    return ProductPrice(None, "", "", False, "none", title)


def fetch_product_page(
    url: str, *, fetcher: SafeFetcher | None = None
) -> ProductPrice:
    """Fetch a public product page safely and parse its price."""
    active = fetcher or SafeFetcher()
    final_url, html, _content_type = active.get(url)
    return parse_product_page(html, final_url)


def clean_watch_url(value: str | None) -> str:
    raw = (value or "").strip()
    if not raw:
        raise ValueError("Add a product URL first.")
    if len(raw) > WATCH_URL_LIMIT:
        raise ValueError("Keep the product URL under 2048 characters.")
    try:
        return validate_public_url(raw, resolve=False)
    except ToolError as exc:
        raise ValueError(str(exc)) from exc


def clean_watch_name(value: str | None, url: str) -> str:
    cleaned = " ".join((value or "").split())
    if not cleaned:
        try:
            parts = urlsplit(url)
            segment = unquote((parts.path or "").rstrip("/").rsplit("/", 1)[-1])
            segment = re.sub(r"\.(?:html?|php|aspx?)$", "", segment, flags=re.I)
            cleaned = " ".join(re.sub(r"[-_]+", " ", segment).split())
            if not cleaned:
                cleaned = (parts.hostname or "Watched product").replace("www.", "")
            cleaned = cleaned[:1].upper() + cleaned[1:]
        except ValueError:
            cleaned = "Watched product"
    if len(cleaned) > WATCH_NAME_LIMIT:
        raise ValueError(f"Keep the product name under {WATCH_NAME_LIMIT} characters.")
    return cleaned


def detect_change(
    old: Mapping[str, Any], new: ProductPrice | Mapping[str, Any]
) -> dict[str, Any] | None:
    """Return a plain change record when price or sale state changed."""
    old_cents = old.get("price_cents")
    new_cents = new.get("price_cents") if isinstance(new, Mapping) else new.price_cents
    if old_cents is None or new_cents is None:
        return None
    old_cents = int(old_cents)
    new_cents = int(new_cents)
    old_currency = str(old.get("currency") or "").upper()
    new_currency = (
        str(new.get("currency") or "").upper()
        if isinstance(new, Mapping)
        else str(new.currency or "").upper()
    )
    old_on_sale = bool(old.get("on_sale"))
    new_on_sale = (
        bool(new.get("on_sale"))
        if isinstance(new, Mapping)
        else bool(new.on_sale)
    )
    if (
        old_cents == new_cents
        and old_currency == new_currency
        and old_on_sale == new_on_sale
    ):
        return None
    old_text = str(old.get("price_text") or "") or format_price(
        old_cents, old_currency
    )
    new_text = (
        str(new.get("price_text") or "")
        if isinstance(new, Mapping)
        else str(new.price_text or "")
    ) or format_price(new_cents, new_currency)
    name = str(old.get("name") or "Product")
    if not old_on_sale and new_on_sale:
        change_type = "went_on_sale"
        note = (
            f"{name} is now on sale at {new_text} (was {old_text})."
            if old_cents != new_cents
            else f"{name} is now on sale at {new_text}."
        )
    elif old_on_sale and not new_on_sale:
        change_type = "returned_from_sale"
        note = (
            f"{name} is no longer on sale: {new_text} (was {old_text})."
            if old_cents != new_cents
            else f"{name} is no longer on sale at {new_text}."
        )
    elif new_cents < old_cents:
        change_type = "price_dropped"
        note = f"{name} price dropped from {old_text} to {new_text}."
    elif new_cents > old_cents:
        change_type = "price_rose"
        note = f"{name} price rose from {old_text} to {new_text}."
    else:
        change_type = "price_changed"
        note = f"{name} price changed from {old_text} to {new_text}."
    return {
        "change_type": change_type,
        "old_price_cents": old_cents,
        "new_price_cents": new_cents,
        "old_price_text": old_text,
        "new_price_text": new_text,
        "old_on_sale": old_on_sale,
        "new_on_sale": new_on_sale,
        "new_currency": new_currency,
        "note": note,
    }


def _watch_instruction(
    watch: Mapping[str, Any], change: Mapping[str, Any]
) -> str:
    name = _clean_text(str(watch.get("name") or "Product"), 80)
    old_text = str(change.get("old_price_text") or "")
    new_text = str(change.get("new_price_text") or "")
    note = str(change.get("note") or "")
    sale_line = (
        "Mark it clearly as on sale."
        if change.get("new_on_sale")
        else "Remove any sale label for this product."
    )
    instruction = (
        f"Update the product “{name}” on this website because its price changed. "
        f"{note} Show the current price {new_text} and {sale_line.lower()} "
        f"Replace the old price {old_text} everywhere it appears, including product "
        "cards, pricing, offers, menus and structured data. Keep all other products, "
        "copy, layout, rounded style, art and scripts unchanged. Return the complete "
        "updated HTML document."
    )
    return instruction[:1000]


def _html_mentions_price(html: str, cents: int, currency: str) -> bool:
    text = _visible_text(html)
    amount = Decimal(int(cents)) / Decimal(100)
    variants = {f"{amount:.2f}", f"{amount:,.2f}"}
    if amount == amount.to_integral():
        variants.add(str(int(amount)))
    code = (currency or "").strip().upper()
    if code:
        symbols: list[str] = []
        mapped = _CURRENCY_SYMBOLS.get(code)
        if mapped:
            symbols.append(mapped)
        if code in {"USD", "CAD", "AUD", "NZD"}:
            symbols.append("$")
        tokens = [re.escape(symbol) for symbol in dict.fromkeys(symbols)]
        tokens.append(rf"\b{re.escape(code)}\b")
        for variant in variants:
            escaped = re.escape(variant)
            for token in tokens:
                if re.search(rf"(?:{token})\s*{escaped}(?![\d.])", text, re.I):
                    return True
                if re.search(rf"(?<![\d.]){escaped}\s*(?:{token})", text, re.I):
                    return True
        return False
    return any(
        re.search(rf"(?<![\d.]){re.escape(variant)}(?![\d.])", text)
        for variant in variants
        if "." in variant
    )


def _html_mentions_sale(html: str) -> bool:
    return bool(_SALE_WORD_RE.search(_visible_text(html)))


def revise_site_for_watch(
    gateway: ModelGateway,
    site: Mapping[str, Any],
    watch: Mapping[str, Any],
    change: Mapping[str, Any],
) -> tuple[str, str, str]:
    """Ask the existing builder flow for a complete revised HTML document."""
    instruction = _watch_instruction(watch, change)
    try:
        prompt_text = revise_prompt(
            str(site.get("html") or ""),
            str(site.get("prompt") or ""),
            mode="followup",
            instruction=instruction,
            vibe=site.get("vibe"),
        )
    except ValueError as exc:
        raise SaleWatchError(str(exc)) from exc
    try:
        reply = gateway.reply(
            [{"role": "user", "content": prompt_text}],
            context=WEBSITE_BUILDING_RULES,
            skip_examples=True,
            max_tokens=BUILD_MAX_TOKENS,
        )
    except ProviderBusyError as exc:
        raise SaleWatchError(provider_failure_message(exc)) from exc
    except ProviderError as exc:
        raise SaleWatchError(provider_failure_message(exc)) from exc
    except Exception as exc:  # noqa: BLE001 - provider faults become a visible error
        logger.exception("Sale watch builder revise failed.")
        raise SaleWatchError(PROVIDER_FAILURE_MESSAGE) from exc
    provider, model = provider_details(reply)
    if bool(getattr(reply, "is_mock", False)) or getattr(reply, "source", None) == "mock":
        raise SaleWatchError(NO_PROVIDER_MESSAGE)
    text = str(getattr(reply, "text", "") or "").strip()
    raw_reason = getattr(reply, "finish_reason", None)
    finish_reason = (
        raw_reason.strip()
        if isinstance(raw_reason, str) and raw_reason.strip()
        else None
    )
    if not text:
        raise SaleWatchError(
            TRUNCATED_REPLY_MESSAGE if finish_reason == "length" else EMPTY_REPLY_MESSAGE
        )
    html = extract_html(text)
    if html is None:
        raise SaleWatchError(
            TRUNCATED_REPLY_MESSAGE if finish_reason == "length" else INVALID_HTML_MESSAGE
        )
    html = sanitize_site_html(html, str(site.get("prompt") or ""))
    if not _html_mentions_price(
        html,
        int(change.get("new_price_cents") or 0),
        str(change.get("new_currency") or ""),
    ):
        raise SaleWatchError(
            "The builder did not include the new price in the revised site."
        )
    if bool(change.get("new_on_sale")) and not _html_mentions_sale(html):
        raise SaleWatchError(
            "The builder did not mark the product as on sale in the revised site."
        )
    guide = evaluate_guide(html)
    if not guide["passed"]:
        repair_prompt_text = guide_repair_prompt(
            html,
            str(site.get("prompt") or ""),
            guide["missing"],
            mode="followup",
            instruction=instruction,
            vibe=site.get("vibe"),
        )
        try:
            repair_reply = gateway.reply(
                [{"role": "user", "content": repair_prompt_text}],
                context=WEBSITE_BUILDING_RULES,
                skip_examples=True,
                max_tokens=BUILD_MAX_TOKENS,
            )
        except Exception as exc:  # noqa: BLE001 - keep old live site on failure
            raise SaleWatchError(provider_failure_message(exc)) from exc
        if bool(getattr(repair_reply, "is_mock", False)) or getattr(repair_reply, "source", None) == "mock":
            raise SaleWatchError(NO_PROVIDER_MESSAGE)
        repair_text = str(getattr(repair_reply, "text", "") or "").strip()
        repaired_html = extract_html(repair_text) if repair_text else None
        if repaired_html is not None:
            html = sanitize_site_html(repaired_html, str(site.get("prompt") or ""))
            provider, model = provider_details(repair_reply)
            guide = evaluate_guide(html)
        if not guide["passed"]:
            raise SaleWatchError(guide_failure_message(guide["missing"]))
        if not _html_mentions_price(
            html,
            int(change.get("new_price_cents") or 0),
            str(change.get("new_currency") or ""),
        ):
            raise SaleWatchError(
                "The builder did not include the new price in the revised site."
            )
        if bool(change.get("new_on_sale")) and not _html_mentions_sale(html):
            raise SaleWatchError(
                "The builder did not mark the product as on sale in the revised site."
            )
    return html, provider, model


def _default_republish(store: BuiltSiteStore, site_id: str, user_id: str):
    from app.api.built_sites import republish_site_for_watch

    return republish_site_for_watch(store, site_id, user_id)


def _watch_baseline(watch: Mapping[str, Any]) -> dict[str, Any]:
    """Return the price/sale state currently applied to the live site."""
    if watch.get("applied_price_cents") is not None:
        return {
            **watch,
            "price_cents": watch.get("applied_price_cents"),
            "currency": watch.get("applied_currency") or "",
            "price_text": watch.get("applied_price_text") or "",
            "on_sale": bool(watch.get("applied_on_sale")),
        }
    if watch.get("price_cents") is not None:
        return dict(watch)
    return {**watch, "price_cents": None}


def check_site_watches(
    store: BuiltSiteStore,
    site_id: str,
    user_id: str,
    *,
    gateway: ModelGateway | None = None,
    fetcher: SafeFetcher | None = None,
    republish_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
    allow_republish: bool = True,
    now: str | None = None,
) -> dict[str, Any]:
    """Check every watched product for one site and apply real changes."""
    site = store.get(site_id, user_id)
    if site is None:
        raise LookupError("That site is not in your account.")
    if site["status"] != "ready":
        raise ValueError("Only a finished site can watch products.")
    checked_at = now or _now()
    watches = store.list_watches(site_id, user_id)
    if not watches:
        store.set_site_watch_status(site_id, user_id, checked_at=checked_at, error="")
        return {
            "site": store.get(site_id, user_id),
            "checked": 0,
            "changed": 0,
            "applied": 0,
            "failed": 0,
            "errors": [],
            "message": "No products are watched yet.",
        }
    checked = 0
    changed = 0
    applied = 0
    errors: list[str] = []
    for watch in watches:
        checked += 1
        try:
            observed = fetch_product_page(str(watch["url"]), fetcher=fetcher)
        except Exception as exc:  # noqa: BLE001 - one bad page must not stop the rest
            message = str(exc) or "Could not read the product page."
            store.record_watch_check(
                str(watch["id"]),
                site_id,
                user_id,
                checked_at=checked_at,
                error=message,
                update_price=False,
            )
            errors.append(f"{watch['name']}: {message}")
            continue
        if observed.price_cents is None:
            message = "No price was found on that page."
            store.record_watch_check(
                str(watch["id"]),
                site_id,
                user_id,
                checked_at=checked_at,
                error=message,
                update_price=False,
            )
            errors.append(f"{watch['name']}: {message}")
            continue
        baseline = _watch_baseline(watch)
        change = detect_change(baseline, observed)
        # Keep the last observed value even if the builder revise later fails.
        store.record_watch_check(
            str(watch["id"]),
            site_id,
            user_id,
            checked_at=checked_at,
            error="",
            update_price=True,
            update_applied=False,
            price_cents=observed.price_cents,
            currency=observed.currency,
            price_text=observed.price_text,
            on_sale=observed.on_sale,
            source=observed.source,
        )
        if change is None:
            store.record_watch_applied(
                str(watch["id"]),
                site_id,
                user_id,
                price_cents=observed.price_cents,
                currency=observed.currency,
                price_text=observed.price_text,
                on_sale=observed.on_sale,
                updated_at=checked_at,
            )
            continue
        changed += 1
        change = {**change, "new_currency": observed.currency}
        if not allow_republish:
            message = "A product change needs your review before it can be published."
            store.record_watch_change(
                site_id,
                user_id,
                watch=watch,
                change=change,
                status="failed",
                error=message,
                created_at=checked_at,
            )
            store.record_watch_check(
                str(watch["id"]),
                site_id,
                user_id,
                checked_at=checked_at,
                error=message,
                update_price=False,
            )
            errors.append(f"{watch['name']}: {message}")
            continue
        if gateway is None:
            message = "The builder is not available right now."
            store.record_watch_change(
                site_id,
                user_id,
                watch=watch,
                change=change,
                status="failed",
                error=message,
                created_at=checked_at,
            )
            store.record_watch_check(
                str(watch["id"]),
                site_id,
                user_id,
                checked_at=checked_at,
                error=message,
                update_price=False,
            )
            errors.append(f"{watch['name']}: {message}")
            continue
        old_html = str(site.get("html") or "")
        old_provider = str(site.get("provider") or "")
        old_model = str(site.get("model") or "")
        saved_revision = False
        try:
            revised_html, provider, model = revise_site_for_watch(
                gateway, site, watch, change
            )
            updated_site = store.save_revision(
                site_id,
                user_id,
                html=revised_html,
                provider=provider,
                model=model,
            )
            saved_revision = True
            if updated_site.get("published"):
                republish = republish_fn or (
                    lambda current: _default_republish(store, site_id, user_id)
                )
                republished = republish(updated_site)
                if republished.get("publish_status") == "failed":
                    raise SaleWatchError(
                        str(republished.get("publish_error") or "")
                        or "Could not republish the site."
                    )
                updated_site = republished
            site = updated_site
        except Exception as exc:  # noqa: BLE001 - keep the old live site on failure
            message = str(exc) or "Could not update the site."
            # Restore the old HTML if the revision was saved before a republish
            # failure. The old Worker deploy is still live.
            if saved_revision:
                try:
                    store.save_revision(
                        site_id,
                        user_id,
                        html=old_html,
                        provider=old_provider,
                        model=old_model,
                    )
                except Exception:  # pragma: no cover - restore is best effort
                    logger.exception("Could not restore old HTML after sale watch failure.")
                site = store.get(site_id, user_id) or site
            store.record_watch_change(
                site_id,
                user_id,
                watch=watch,
                change=change,
                status="failed",
                error=message,
                created_at=checked_at,
            )
            store.record_watch_check(
                str(watch["id"]),
                site_id,
                user_id,
                checked_at=checked_at,
                error=message,
                update_price=False,
            )
            errors.append(f"{watch['name']}: {message}")
            continue
        store.record_watch_applied(
            str(watch["id"]),
            site_id,
            user_id,
            price_cents=observed.price_cents,
            currency=observed.currency,
            price_text=observed.price_text,
            on_sale=observed.on_sale,
            updated_at=checked_at,
        )
        store.record_watch_change(
            site_id,
            user_id,
            watch=watch,
            change=change,
            status="applied",
            error="",
            created_at=checked_at,
        )
        applied += 1
    store.set_site_watch_status(
        site_id,
        user_id,
        checked_at=checked_at,
        error="; ".join(errors)[:500] if errors else "",
    )
    final_site = store.get(site_id, user_id)
    if errors and applied:
        message = (
            f"Checked {checked} product(s). Updated {applied} change(s). "
            f"{len(errors)} problem(s): {errors[0]}"
        )
    elif errors:
        message = f"Checked {checked} product(s). {len(errors)} problem(s): {errors[0]}"
    elif applied:
        published = bool(final_site and final_site.get("published"))
        message = (
            f"Checked {checked} product(s). Updated {applied} change(s)"
            + (" and republished." if published else ".")
        )
    else:
        message = f"Checked {checked} product(s). No price changes."
    return {
        "site": final_site,
        "checked": checked,
        "changed": changed,
        "applied": applied,
        "failed": len(errors),
        "errors": errors,
        "message": message,
    }


def build_gateway_for_user(app: Any, user_id: str) -> ModelGateway:
    """Build a gateway for an account without a browser request."""
    config = load_gateway_settings()
    pool = pool_for_user_id(app, user_id)
    local_owner = user_id == LOCAL_USER_ID and not bool(
        getattr(app.state, "auth_required", False)
    )
    user = None
    try:
        from app.services.auth_store import UserStore

        user = UserStore(settings.database_path).get_user(user_id)
    except Exception:  # noqa: BLE001 - fall back to default persona and zone
        user = None
    zone = resolve_timezone(getattr(user, "timezone", None))
    personality = getattr(user, "personality", "") or None
    return ModelGateway(
        base_url=config.base_url,
        api_key=config.api_key if local_owner else "",
        model=config.model,
        timeout_seconds=config.timeout_seconds,
        system_prompt=system_prompt(personality),
        key_router=pool,
        clock_context=clock_context(now_utc(), zone),
    )


def check_all_sites(
    store: BuiltSiteStore,
    *,
    gateway_for_user: Callable[[str], ModelGateway | None] | None = None,
    fetcher: SafeFetcher | None = None,
    republish_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Check every site that has watched products."""
    results: list[dict[str, Any]] = []
    for row in store.list_watch_sites():
        site_id = row["site_id"]
        user_id = row["user_id"]
        site = store.get(site_id, user_id)
        if site is None or site["status"] != "ready" or not site.get("watches"):
            continue
        try:
            gateway = gateway_for_user(user_id) if gateway_for_user else None
            result = check_site_watches(
                store,
                site_id,
                user_id,
                gateway=gateway,
                fetcher=fetcher,
                republish_fn=republish_fn,
            )
        except Exception:  # noqa: BLE001 - one site must not stop the scheduler
            logger.exception("Sale watch check failed for site %s.", site_id)
            continue
        results.append(result)
    return results


def run_sale_watch_scheduler(
    stop: threading.Event,
    database_path: str | Path,
    app: Any = None,
    interval: float = SALE_WATCH_INTERVAL_SECONDS,
) -> None:
    """Check watched product pages every six hours until shutdown."""
    store = BuiltSiteStore(database_path)
    logger.info("Sale watch scheduler started (every 6 hours).")
    while not stop.is_set():
        try:
            if app is not None:
                check_all_sites(
                    store,
                    gateway_for_user=lambda user_id: build_gateway_for_user(
                        app, user_id
                    ),
                )
        except Exception:  # noqa: BLE001 - a scheduler loop must keep running
            logger.exception("Sale watch scheduler pass failed; waiting for the next pass.")
        stop.wait(max(1.0, float(interval)))
