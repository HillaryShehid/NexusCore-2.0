"""Sale watch parser, change detection, checker and API tests."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.built_sites import get_built_site_store
from app.api.chat import get_gateway
from app.main import create_app
from app.services import sale_watch
from app.services.built_site_store import BuiltSiteStore
from app.services.launch_checklist import enforce_launch_checklist
from app.services.model_gateway import ProviderError
from tests.guide_fixture import decorate_with_guide
from app.services.sale_watch import (
    ProductPrice,
    SaleWatchError,
    _html_mentions_price,
    _html_mentions_sale,
    check_all_sites,
    check_site_watches,
    clean_watch_name,
    clean_watch_url,
    detect_change,
    format_price,
    parse_product_page,
    revise_site_for_watch,
)

SITE_HTML = decorate_with_guide(enforce_launch_checklist("""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>Maple Bean Cafe</title></head>
<body>
  <h1>Maple Bean Cafe</h1>
  <p>Holiday Coffee Bundle: $30.00</p>
</body>
</html>
""".strip()))

REVISED_HTML = decorate_with_guide(enforce_launch_checklist("""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>Maple Bean Cafe</title></head>
<body>
  <h1>Maple Bean Cafe</h1>
  <p>Holiday Coffee Bundle: $24.00 <strong>On sale</strong></p>
</body>
</html>
""".strip()))


def make_store(tmp_path: Path) -> BuiltSiteStore:
    return BuiltSiteStore(tmp_path / "sale-watch.db")


def create_site(store: BuiltSiteStore) -> dict:
    return store.create(
        prompt="A warm cafe landing page with a holiday coffee bundle.",
        title="Maple Bean Cafe",
        html=SITE_HTML,
        model="test-model",
        provider="test-provider",
        status="ready",
    )


class FakeReply:
    def __init__(self, text: str) -> None:
        self.text = text
        self.routing = {"provider": "test-provider", "model": "test-model"}
        self.is_mock = False
        self.source = "model"
        self.finish_reason = "stop"


class FakeGateway:
    def __init__(self, html: str = REVISED_HTML, error: Exception | None = None) -> None:
        self.html = html
        self.error = error
        self.calls: list[list[dict]] = []

    def reply(self, messages, **kwargs):
        self.calls.append(messages)
        if self.error is not None:
            raise self.error
        return FakeReply(self.html)


def make_app(tmp_path: Path, store: BuiltSiteStore, gateway: FakeGateway):
    app = create_app([], auth_required=False)
    app.state.setup_token = ""
    app.state.database_path = str(tmp_path / "sale-watch.db")
    app.dependency_overrides[get_built_site_store] = lambda: store
    app.dependency_overrides[get_gateway] = lambda: gateway
    return app


def client_for(app) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def test_price_parser_reads_json_ld_sale_price() -> None:
    html = """
    <html><head><title>Holiday Bundle</title>
    <script type="application/ld+json">
    {"@context":"https://schema.org","@type":"Product","name":"Holiday Bundle",
     "offers":{"@type":"Offer","price":"24.00","priceCurrency":"USD","listPrice":"30.00"}}
    </script></head><body><h1>Holiday Bundle</h1></body></html>
    """
    parsed = parse_product_page(html)
    assert parsed.price_cents == 2400
    assert parsed.currency == "USD"
    assert parsed.price_text == "$24.00"
    assert parsed.on_sale is True
    assert parsed.source == "json-ld"
    assert parsed.title == "Holiday Bundle"


def test_price_parser_reads_json_ld_price_specification() -> None:
    html = """
    <html><head><script type="application/ld+json">
    {"@type":"Product","offers":{"@type":"Offer","priceCurrency":"CAD",
     "priceSpecification":[
       {"@type":"UnitPriceSpecification","priceType":"ListPrice","price":"40.00"},
       {"@type":"UnitPriceSpecification","priceType":"SalePrice","price":"29.50"}
     ]}}
    </script></head><body></body></html>
    """
    parsed = parse_product_page(html)
    assert parsed.price_cents == 2950
    assert parsed.currency == "CAD"
    assert parsed.price_text == "CA$29.50"
    assert parsed.on_sale is True
    assert parsed.source == "json-ld"


def test_price_parser_reads_open_graph_and_sale_meta() -> None:
    html = """
    <html><head>
      <meta property="og:title" content="Winter Mug">
      <meta property="product:price:amount" content="19.99">
      <meta property="product:price:currency" content="CAD">
    </head><body></body></html>
    """
    parsed = parse_product_page(html)
    assert parsed.price_cents == 1999
    assert parsed.currency == "CAD"
    assert parsed.on_sale is False
    assert parsed.source == "open-graph"
    assert parsed.title == "Winter Mug"

    sale_html = """
    <html><head>
      <meta property="product:price:amount" content="19.99">
      <meta property="product:sale_price:amount" content="14.99">
      <meta property="product:price:currency" content="USD">
    </head><body></body></html>
    """
    sale = parse_product_page(sale_html)
    assert sale.price_cents == 1499
    assert sale.on_sale is True
    assert sale.source == "open-graph"


def test_price_parser_reads_visible_text_and_strikethrough_sale() -> None:
    html = """
    <html><head><title>Christmas Sale</title></head><body>
      <h1>Christmas Sale</h1>
      <p><del>$30.00</del> <span class="sale-price">$24.00</span></p>
    </body></html>
    """
    parsed = parse_product_page(html)
    assert parsed.price_cents == 2400
    assert parsed.price_text == "$24.00"
    assert parsed.on_sale is True
    assert parsed.source == "text"

    plain = parse_product_page("<html><body><p>Was $30.00, now $24.00</p></body></html>")
    assert plain.price_cents == 2400
    assert plain.on_sale is True

    regular = parse_product_page("<html><body><p>Price: €19,99</p></body></html>")
    assert regular.price_cents == 1999
    assert regular.currency == "EUR"
    assert regular.price_text == "€19.99"
    assert regular.on_sale is False

    missing = parse_product_page("<html><body><p>No price here.</p></body></html>")
    assert missing.price_cents is None
    assert missing.source == "none"


def test_price_parser_keeps_product_list_and_wishlist_containers() -> None:
    for html in (
        '<html><body><div class="product-list"><p>$24.00</p></div></body></html>',
        '<html><body><div class="wishlist"><span>$24.00</span></div></body></html>',
    ):
        parsed = parse_product_page(html)
        assert parsed.price_cents == 2400
        assert parsed.source == "text"
    old = parse_product_page(
        '<html><body><span class="old-price">$30.00</span>'
        ' <span class="sale-price">$24.00</span></body></html>'
    )
    assert old.price_cents == 2400
    assert old.on_sale is True


def test_price_parser_ignores_event_json_ld_offers() -> None:
    html = """
    <html><head><script type="application/ld+json">
    {"@context":"https://schema.org","@type":"Event","name":"Holiday Market",
     "offers":{"@type":"Offer","price":"10.00","priceCurrency":"USD"}}
    </script></head><body><p>Holiday Coffee Bundle $24.00</p></body></html>
    """
    parsed = parse_product_page(html)
    assert parsed.price_cents == 2400
    assert parsed.source == "text"


def test_revise_verification_requires_visible_price_and_sale_badge(
    tmp_path: Path,
) -> None:
    store = make_store(tmp_path)
    site = create_site(store)
    watch = {
        "name": "Holiday Bundle",
        "price_cents": 3000,
        "currency": "USD",
        "price_text": "$30.00",
        "on_sale": False,
    }
    change = detect_change(
        watch, ProductPrice(2400, "USD", "$24.00", True, "json-ld")
    )
    assert change is not None
    with pytest.raises(SaleWatchError, match="new price"):
        revise_site_for_watch(
            FakeGateway(
                html="<html><body><p>Price $30.00</p>"
                "<div style='width:24px'></div></body></html>"
            ),
            site,
            watch,
            change,
        )
    with pytest.raises(SaleWatchError, match="on sale"):
        revise_site_for_watch(
            FakeGateway(html="<html><body><p>$24.00</p></body></html>"),
            site,
            watch,
            change,
        )
    assert _html_mentions_price(
        "<style>.x{width:24px}</style><body>Price $30.00</body>", 2400, "USD"
    ) is False
    assert _html_mentions_price("<body><p>$24.00</p></body>", 2400, "USD") is True
    assert _html_mentions_price("<body><p>24.00 USD</p></body>", 2400, "USD") is True
    assert _html_mentions_sale("<body><p>$24.00 On sale</p></body>") is True


def test_change_detection_for_drop_sale_return_and_noop() -> None:
    old = {
        "name": "Holiday Bundle",
        "price_cents": 3000,
        "currency": "USD",
        "price_text": "$30.00",
        "on_sale": False,
    }
    drop = detect_change(
        old,
        ProductPrice(2400, "USD", "$24.00", False, "json-ld"),
    )
    assert drop is not None
    assert drop["change_type"] == "price_dropped"
    assert drop["old_price_cents"] == 3000
    assert drop["new_price_cents"] == 2400
    assert drop["note"] == "Holiday Bundle price dropped from $30.00 to $24.00."

    sale = detect_change(
        old,
        ProductPrice(2400, "USD", "$24.00", True, "json-ld"),
    )
    assert sale is not None
    assert sale["change_type"] == "went_on_sale"
    assert "now on sale at $24.00" in sale["note"]

    returned = detect_change(
        {**old, "price_cents": 2400, "price_text": "$24.00", "on_sale": True},
        ProductPrice(3000, "USD", "$30.00", False, "json-ld"),
    )
    assert returned is not None
    assert returned["change_type"] == "returned_from_sale"
    assert "no longer on sale" in returned["note"]

    assert detect_change(old, ProductPrice(3000, "USD", "$30.00", False, "json-ld")) is None
    assert detect_change({**old, "price_cents": None}, ProductPrice(2400, "USD", "$24.00", False, "json-ld")) is None


def test_watch_url_and_name_validation_blocks_private_hosts() -> None:
    assert clean_watch_url("https://example.com/product?ref=1") == "https://example.com/product?ref=1"
    for bad in (
        "",
        "ftp://example.com/product",
        "http://localhost/product",
        "http://127.0.0.1/product",
        "http://10.0.0.5/product",
        "http://[::1]/product",
        "https://user:pass@example.com/product",
    ):
        with pytest.raises(ValueError):
            clean_watch_url(bad)
    assert clean_watch_name("", "https://example.com/holiday-coffee-bundle") == "Holiday coffee bundle"
    assert clean_watch_name("  Gift Box  ", "https://example.com/x") == "Gift Box"
    assert format_price(2400, "USD") == "$24.00"


def test_store_add_edit_remove_and_url_change_resets_baseline(tmp_path: Path) -> None:
    store = make_store(tmp_path)
    site = create_site(store)
    site = store.add_watch(
        site["id"], "local-owner", name="Holiday Bundle", url="https://example.com/bundle"
    )
    watch = site["watches"][0]
    assert watch["name"] == "Holiday Bundle"
    assert watch["price_cents"] is None
    store.record_watch_check(
        watch["id"],
        site["id"],
        "local-owner",
        checked_at="2026-12-17T10:00:00+00:00",
        update_price=True,
        price_cents=3000,
        currency="USD",
        price_text="$30.00",
        on_sale=False,
        source="json-ld",
    )
    site = store.update_watch(
        watch["id"],
        site["id"],
        "local-owner",
        name="Holiday Coffee Bundle",
        url="https://example.com/bundle",
    )
    assert site["watches"][0]["price_cents"] == 3000
    assert site["watches"][0]["name"] == "Holiday Coffee Bundle"
    site = store.update_watch(
        watch["id"],
        site["id"],
        "local-owner",
        name="Holiday Coffee Bundle",
        url="https://example.com/new-bundle",
    )
    assert site["watches"][0]["price_cents"] is None
    assert site["watches"][0]["applied_price_cents"] is None
    assert site["watches"][0]["last_checked_at"] is None
    assert store.delete_watch(watch["id"], site["id"], "local-owner") is True
    assert store.get(site["id"])["watches"] == []


def test_check_now_noop_does_not_revise_or_republish(tmp_path: Path, monkeypatch) -> None:
    store = make_store(tmp_path)
    site = create_site(store)
    site = store.publish(site["id"])
    site = store.record_publish(
        site["id"],
        "local-owner",
        provider="render",
        worker_name="",
        worker_url="",
        status="fallback",
        last_published_at="2026-12-17T09:00:00+00:00",
    )
    site = store.add_watch(
        site["id"], "local-owner", name="Holiday Bundle", url="https://example.com/bundle"
    )
    watch = site["watches"][0]
    store.record_watch_check(
        watch["id"],
        site["id"],
        "local-owner",
        checked_at="2026-12-17T09:00:00+00:00",
        update_price=True,
        price_cents=3000,
        currency="USD",
        price_text="$30.00",
        on_sale=False,
        source="json-ld",
    )
    gateway = FakeGateway()
    monkeypatch.setattr(
        sale_watch,
        "fetch_product_page",
        lambda url, fetcher=None: ProductPrice(3000, "USD", "$30.00", False, "json-ld"),
    )
    result = check_site_watches(
        store,
        site["id"],
        "local-owner",
        gateway=gateway,
        republish_fn=lambda current: (_ for _ in ()).throw(AssertionError("must not republish")),
        now="2026-12-17T10:00:00+00:00",
    )
    assert result["checked"] == 1
    assert result["changed"] == 0
    assert result["applied"] == 0
    assert result["errors"] == []
    assert gateway.calls == []
    refreshed = store.get(site["id"])
    assert refreshed["html"] == SITE_HTML
    assert refreshed["last_published_at"] == "2026-12-17T09:00:00+00:00"
    assert refreshed["watches"][0]["last_checked_at"] == "2026-12-17T10:00:00+00:00"
    assert refreshed["watch_changes"] == []


def test_check_without_republish_reports_price_change_without_publishing(
    tmp_path: Path, monkeypatch
) -> None:
    store = make_store(tmp_path)
    site = create_site(store)
    site = store.publish(site["id"])
    site = store.record_publish(
        site["id"],
        "local-owner",
        provider="render",
        worker_name="",
        worker_url="",
        status="fallback",
        last_published_at="2026-12-17T09:00:00+00:00",
    )
    site = store.add_watch(
        site["id"], "local-owner", name="Holiday Bundle", url="https://example.com/bundle"
    )
    watch = site["watches"][0]
    store.record_watch_check(
        watch["id"],
        site["id"],
        "local-owner",
        checked_at="2026-12-17T09:00:00+00:00",
        update_price=True,
        price_cents=3000,
        currency="USD",
        price_text="$30.00",
        on_sale=False,
        source="json-ld",
    )
    gateway = FakeGateway()
    monkeypatch.setattr(
        sale_watch,
        "fetch_product_page",
        lambda url, fetcher=None: ProductPrice(2400, "USD", "$24.00", True, "json-ld"),
    )
    result = check_site_watches(
        store,
        site["id"],
        "local-owner",
        gateway=gateway,
        allow_republish=False,
        republish_fn=lambda current: (_ for _ in ()).throw(
            AssertionError("must not republish")
        ),
        now="2026-12-17T10:00:00+00:00",
    )
    assert result["checked"] == 1
    assert result["changed"] == 1
    assert result["applied"] == 0
    assert result["failed"] == 1
    assert "review" in result["errors"][0].lower()
    assert gateway.calls == []
    refreshed = store.get(site["id"])
    assert refreshed["html"] == SITE_HTML
    assert refreshed["last_published_at"] == "2026-12-17T09:00:00+00:00"
    assert "review" in (refreshed["sale_watch_error"] or "").lower()
    assert refreshed["watch_changes"][-1]["status"] == "failed"


def test_check_now_updates_site_and_republishes_on_price_drop(tmp_path: Path, monkeypatch) -> None:
    store = make_store(tmp_path)
    site = create_site(store)
    site = store.publish(site["id"])
    site = store.record_publish(
        site["id"],
        "local-owner",
        provider="render",
        worker_name="",
        worker_url="",
        status="fallback",
        last_published_at="2026-12-17T09:00:00+00:00",
    )
    site = store.add_watch(
        site["id"], "local-owner", name="Holiday Bundle", url="https://example.com/bundle"
    )
    watch = site["watches"][0]
    store.record_watch_check(
        watch["id"],
        site["id"],
        "local-owner",
        checked_at="2026-12-17T09:00:00+00:00",
        update_price=True,
        price_cents=3000,
        currency="USD",
        price_text="$30.00",
        on_sale=False,
        source="json-ld",
    )
    gateway = FakeGateway()
    republished: list[str] = []

    def fake_republish(current):
        republished.append(current["html"])
        return store.record_publish(
            site["id"],
            "local-owner",
            provider="render",
            worker_name="",
            worker_url="",
            status="fallback",
            last_published_at="2026-12-17T10:00:00+00:00",
        )

    monkeypatch.setattr(
        sale_watch,
        "fetch_product_page",
        lambda url, fetcher=None: ProductPrice(2400, "USD", "$24.00", True, "json-ld"),
    )
    result = check_site_watches(
        store,
        site["id"],
        "local-owner",
        gateway=gateway,
        republish_fn=fake_republish,
        now="2026-12-17T10:00:00+00:00",
    )
    assert result["changed"] == 1
    assert result["applied"] == 1
    assert result["failed"] == 0
    assert len(gateway.calls) == 1
    assert "24.00" in gateway.calls[0][0]["content"]
    assert len(republished) == 1
    assert "$24.00" in republished[0]
    refreshed = store.get(site["id"])
    assert "$24.00" in refreshed["html"]
    assert refreshed["last_published_at"] == "2026-12-17T10:00:00+00:00"
    assert refreshed["watches"][0]["price_cents"] == 2400
    assert refreshed["watches"][0]["on_sale"] is True
    assert refreshed["sale_watch_last_note"] == (
        "Holiday Bundle is now on sale at $24.00 (was $30.00)."
    )
    assert refreshed["watch_changes"][0]["status"] == "applied"
    assert refreshed["watch_changes"][0]["old_price_cents"] == 3000
    assert refreshed["watch_changes"][0]["new_price_cents"] == 2400


def test_revise_failure_keeps_old_site_and_records_error(tmp_path: Path, monkeypatch) -> None:
    store = make_store(tmp_path)
    site = create_site(store)
    site = store.publish(site["id"])
    site = store.record_publish(
        site["id"],
        "local-owner",
        provider="render",
        worker_name="",
        worker_url="",
        status="fallback",
        last_published_at="2026-12-17T09:00:00+00:00",
    )
    site = store.add_watch(
        site["id"], "local-owner", name="Holiday Bundle", url="https://example.com/bundle"
    )
    watch = site["watches"][0]
    store.record_watch_check(
        watch["id"],
        site["id"],
        "local-owner",
        checked_at="2026-12-17T09:00:00+00:00",
        update_price=True,
        price_cents=3000,
        currency="USD",
        price_text="$30.00",
        on_sale=False,
        source="json-ld",
    )
    gateway = FakeGateway(error=ProviderError("provider is busy"))
    republished: list[str] = []
    monkeypatch.setattr(
        sale_watch,
        "fetch_product_page",
        lambda url, fetcher=None: ProductPrice(2400, "USD", "$24.00", True, "json-ld"),
    )
    result = check_site_watches(
        store,
        site["id"],
        "local-owner",
        gateway=gateway,
        republish_fn=lambda current: republished.append(current["html"]) or current,
        now="2026-12-17T10:00:00+00:00",
    )
    assert result["changed"] == 1
    assert result["applied"] == 0
    assert result["failed"] == 1
    assert republished == []
    refreshed = store.get(site["id"])
    assert refreshed["html"] == SITE_HTML
    assert refreshed["last_published_at"] == "2026-12-17T09:00:00+00:00"
    assert refreshed["watches"][0]["price_cents"] == 2400
    assert refreshed["watches"][0]["on_sale"] is True
    assert refreshed["watches"][0]["applied_price_cents"] == 3000
    assert refreshed["watches"][0]["last_error"]
    assert refreshed["sale_watch_error"]
    assert refreshed["watch_changes"][0]["status"] == "failed"
    assert refreshed["watch_changes"][0]["error"]

    # The failed change stays pending and is retried on the next check.
    gateway.error = None
    republished.clear()
    retry = check_site_watches(
        store,
        site["id"],
        "local-owner",
        gateway=gateway,
        republish_fn=lambda current: republished.append(current["html"]) or current,
        now="2026-12-17T11:00:00+00:00",
    )
    assert retry["changed"] == 1
    assert retry["applied"] == 1
    assert retry["failed"] == 0
    assert len(republished) == 1
    retried = store.get(site["id"])
    assert retried["watches"][0]["price_cents"] == 2400
    assert retried["watches"][0]["applied_price_cents"] == 2400
    assert retried["watch_changes"][0]["status"] == "applied"


def test_republish_failure_restores_old_html_and_records_error(tmp_path: Path, monkeypatch) -> None:
    store = make_store(tmp_path)
    site = create_site(store)
    site = store.publish(site["id"])
    site = store.record_publish(
        site["id"],
        "local-owner",
        provider="render",
        worker_name="",
        worker_url="",
        status="fallback",
        last_published_at="2026-12-17T09:00:00+00:00",
    )
    site = store.add_watch(
        site["id"], "local-owner", name="Holiday Bundle", url="https://example.com/bundle"
    )
    watch = site["watches"][0]
    store.record_watch_check(
        watch["id"],
        site["id"],
        "local-owner",
        checked_at="2026-12-17T09:00:00+00:00",
        update_price=True,
        price_cents=3000,
        currency="USD",
        price_text="$30.00",
        on_sale=False,
        source="json-ld",
    )
    monkeypatch.setattr(
        sale_watch,
        "fetch_product_page",
        lambda url, fetcher=None: ProductPrice(2400, "USD", "$24.00", True, "json-ld"),
    )
    result = check_site_watches(
        store,
        site["id"],
        "local-owner",
        gateway=FakeGateway(),
        republish_fn=lambda current: (_ for _ in ()).throw(
            SaleWatchError("Cloudflare rejected the deploy.")
        ),
        now="2026-12-17T10:00:00+00:00",
    )
    assert result["applied"] == 0
    assert result["failed"] == 1
    refreshed = store.get(site["id"])
    assert refreshed["html"] == SITE_HTML
    assert refreshed["watches"][0]["price_cents"] == 2400
    assert refreshed["watches"][0]["applied_price_cents"] == 3000
    assert "Cloudflare rejected" in (refreshed["sale_watch_error"] or "")
    assert refreshed["watch_changes"][0]["status"] == "failed"


@pytest.mark.anyio
async def test_watch_api_add_edit_check_and_remove(tmp_path: Path, monkeypatch) -> None:
    store = make_store(tmp_path)
    site = create_site(store)
    store.set_approval(site["id"], approved=True, approved_by="local-owner")
    gateway = FakeGateway()
    app = make_app(tmp_path, store, gateway)
    monkeypatch.setattr(
        sale_watch,
        "fetch_product_page",
        lambda url, fetcher=None: ProductPrice(3000, "USD", "$30.00", False, "json-ld"),
    )
    async with client_for(app) as client:
        published = await client.post(f"/api/built-sites/{site['id']}/publish")
        assert published.status_code == 200
        slug = published.json()["slug"]

        added = await client.post(
            f"/api/built-sites/{site['id']}/watches",
            json={"name": "Holiday Bundle", "url": "https://example.com/bundle"},
        )
        assert added.status_code == 201, added.text
        body = added.json()
        assert body["watch_count"] == 1
        assert body["watches"][0]["name"] == "Holiday Bundle"
        watch_id = body["watches"][0]["id"]

        baseline = await client.post(f"/api/built-sites/{site['id']}/watches/check")
        assert baseline.status_code == 200, baseline.text
        assert baseline.json()["changed"] == 0
        assert baseline.json()["site"]["watches"][0]["price_cents"] == 3000

        edited = await client.patch(
            f"/api/built-sites/{site['id']}/watches/{watch_id}",
            json={"name": "Holiday Coffee Bundle", "url": "https://example.com/bundle"},
        )
        assert edited.status_code == 200, edited.text
        assert edited.json()["watches"][0]["name"] == "Holiday Coffee Bundle"

        monkeypatch.setattr(
            sale_watch,
            "fetch_product_page",
            lambda url, fetcher=None: ProductPrice(2400, "USD", "$24.00", True, "json-ld"),
        )
        checked = await client.post(f"/api/built-sites/{site['id']}/watches/check")
        assert checked.status_code == 200, checked.text
        checked_body = checked.json()
        assert checked_body["applied"] == 1
        assert checked_body["site"]["watches"][0]["price_cents"] == 2400
        assert checked_body["site"]["watches"][0]["on_sale"] is True
        assert "$24.00" in checked_body["site"]["html"]
        assert checked_body["site"]["watch_changes"][0]["status"] == "applied"
        fallback = await client.get(f"/s/{slug}")
        assert fallback.status_code == 200
        assert "$24.00" in fallback.text

        removed = await client.delete(
            f"/api/built-sites/{site['id']}/watches/{watch_id}"
        )
        assert removed.status_code == 200
        assert removed.json()["watches"] == []


@pytest.mark.anyio
async def test_watch_api_rejects_private_url_and_shows_failed_check(tmp_path: Path, monkeypatch) -> None:
    store = make_store(tmp_path)
    site = create_site(store)
    gateway = FakeGateway(error=ProviderError("provider is busy"))
    app = make_app(tmp_path, store, gateway)
    async with client_for(app) as client:
        bad = await client.post(
            f"/api/built-sites/{site['id']}/watches",
            json={"name": "Local", "url": "http://127.0.0.1/product"},
        )
        assert bad.status_code == 422
        assert "blocked" in bad.json()["detail"].lower()

        added = await client.post(
            f"/api/built-sites/{site['id']}/watches",
            json={"url": "https://example.com/holiday-bundle"},
        )
        assert added.status_code == 201
        assert added.json()["watches"][0]["name"] == "Holiday bundle"
        watch_id = added.json()["watches"][0]["id"]
        store.record_watch_check(
            watch_id,
            site["id"],
            "local-owner",
            checked_at="2026-12-17T09:00:00+00:00",
            update_price=True,
            price_cents=3000,
            currency="USD",
            price_text="$30.00",
            on_sale=False,
            source="json-ld",
        )
        monkeypatch.setattr(
            sale_watch,
            "fetch_product_page",
            lambda url, fetcher=None: ProductPrice(2400, "USD", "$24.00", True, "json-ld"),
        )
        checked = await client.post(f"/api/built-sites/{site['id']}/watches/check")
        assert checked.status_code == 200, checked.text
        body = checked.json()
        assert body["failed"] == 1
        assert body["site"]["html"] == SITE_HTML
        assert body["site"]["sale_watch_error"]
        assert body["site"]["watch_changes"][0]["status"] == "failed"


def test_check_all_sites_runs_only_sites_with_watches(tmp_path: Path, monkeypatch) -> None:
    store = make_store(tmp_path)
    with_watch = create_site(store)
    without_watch = store.create(
        prompt="A second site",
        title="Second Site",
        html=SITE_HTML,
        status="ready",
    )
    store.add_watch(
        with_watch["id"], "local-owner", name="Holiday Bundle", url="https://example.com/bundle"
    )
    calls: list[str] = []
    monkeypatch.setattr(
        sale_watch,
        "fetch_product_page",
        lambda url, fetcher=None: ProductPrice(3000, "USD", "$30.00", False, "json-ld"),
    )
    results = check_all_sites(
        store,
        gateway_for_user=lambda user_id: calls.append(user_id) or FakeGateway(),
    )
    assert len(results) == 1
    assert results[0]["site"]["id"] == with_watch["id"]
    assert calls == ["local-owner"]
    assert store.get(without_watch["id"])["watches"] == []


def test_check_all_sites_continues_when_one_account_gateway_fails(
    tmp_path: Path, monkeypatch
) -> None:
    store = make_store(tmp_path)
    site_a = store.create(
        prompt="First site",
        title="First Site",
        html=SITE_HTML,
        status="ready",
        user_id="user-a",
    )
    site_b = store.create(
        prompt="Second site",
        title="Second Site",
        html=SITE_HTML,
        status="ready",
        user_id="user-b",
    )
    store.add_watch(
        site_a["id"], "user-a", name="Bundle A", url="https://example.com/a"
    )
    store.add_watch(
        site_b["id"], "user-b", name="Bundle B", url="https://example.com/b"
    )
    monkeypatch.setattr(
        sale_watch,
        "fetch_product_page",
        lambda url, fetcher=None: ProductPrice(3000, "USD", "$30.00", False, "json-ld"),
    )

    def gateway_for_user(user_id: str):
        if user_id == "user-a":
            raise RuntimeError("gateway down")
        return FakeGateway()

    results = check_all_sites(store, gateway_for_user=gateway_for_user)
    assert len(results) == 1
    assert results[0]["site"]["id"] == site_b["id"]
