import httpx
import pytest

from app.services import overpass
from app.services.overpass import (
    OverpassError,
    build_query,
    fetch_businesses,
    geocode_city,
    parse_businesses,
)

CALGARY = ("50.8423", "51.1836", "-114.3156", "-113.8592")


class FakeResponse:
    def __init__(self, status_code: int = 200, body=None, text: str = "") -> None:
        self.status_code = status_code
        self._body = body
        self.text = text

    def json(self):
        if self._body is None:
            raise ValueError("no json")
        return self._body

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPStatusError("bad status", request=None, response=None)


def stub_nominatim(monkeypatch, body) -> None:
    monkeypatch.setattr(overpass.httpx, "get", lambda *args, **kwargs: FakeResponse(200, body))


def test_geocoding_turns_a_place_into_an_overpass_bounding_box(monkeypatch):
    stub_nominatim(
        monkeypatch,
        [{"display_name": "Calgary, Alberta, Canada", "boundingbox": list(CALGARY)}],
    )

    area = geocode_city("Calgary")

    assert area.name == "Calgary, Alberta, Canada"
    # Nominatim sends south, north, west, east. Overpass wants south, west, north, east.
    assert area.bbox == (50.8423, -114.3156, 51.1836, -113.8592)


def test_an_unknown_place_says_so_clearly(monkeypatch):
    stub_nominatim(monkeypatch, [])

    with pytest.raises(OverpassError, match="Could not find a place"):
        geocode_city("Nowhere City")


def test_geocoding_failure_is_reported_not_swallowed(monkeypatch):
    def boom(*args, **kwargs):
        raise httpx.ConnectError("no network")

    monkeypatch.setattr(overpass.httpx, "get", boom)

    with pytest.raises(OverpassError, match="place lookup"):
        geocode_city("Calgary")


def test_the_query_searches_one_box_for_the_niche_case_insensitively():
    query = build_query((50.8423, -114.3156, 51.1836, -113.8592), "roofing")

    assert '["name"~"roofing",i](50.8423,-114.3156,51.1836,-113.8592)' in query
    assert "area[" not in query  # the slow area lookup must not come back
    assert query.startswith("[out:json][timeout:25];")
    assert "out tags center" in query


def test_the_query_cannot_be_broken_out_of_with_quotes():
    query = build_query((0.0, 0.0, 1.0, 1.0), 'roof"ing\\')

    assert 'roof"ing' not in query
    assert '["name"~"roofing",i]' in query


def test_the_query_matches_plural_niches_and_shop_tags():
    query = build_query((43.5796, -79.6393, 43.8554, -79.1132), "bakeries")

    assert '["shop"~"bakeries|bakery",i]' in query
    assert '["name"~"bakeries|bakery",i]' in query


def test_parsing_keeps_contact_details_and_fixes_bare_domains():
    payload = {
        "elements": [
            {
                "type": "node",
                "id": 42,
                "tags": {
                    "name": "  North  Roofing ",
                    "website": "northroofing.ca",
                    "phone": "+1 403 555 0100",
                    "addr:housenumber": "12",
                    "addr:street": "Main St",
                    "addr:city": "Calgary",
                },
            }
        ]
    }

    [business] = parse_businesses(payload)

    assert business.name == "North Roofing"
    assert business.website == "https://northroofing.ca"
    assert business.phone == "+1 403 555 0100"
    assert business.address == "12 Main St, Calgary"
    assert business.osm == "node/42"


def test_parsing_falls_back_to_contact_tags_and_drops_email_links():
    payload = {
        "elements": [
            {
                "type": "way",
                "id": 7,
                "tags": {
                    "name": "Plain Roofing",
                    "contact:website": "mailto:hi@plain.ca",
                    "contact:phone": "403-555-0199",
                },
            }
        ]
    }

    [business] = parse_businesses(payload)

    assert business.website is None
    assert business.phone == "403-555-0199"
    assert business.address is None
    assert business.osm == "way/7"


def test_parsing_ignores_unnamed_and_malformed_entries():
    payload = {
        "elements": [
            {"type": "node", "id": 1, "tags": {"shop": "hardware"}},
            {"type": "node", "id": 2},
            "not an element",
        ]
    }

    assert parse_businesses(payload) == []
    assert parse_businesses({"elements": "nonsense"}) == []
    assert parse_businesses(None) == []


def test_a_refusing_mirror_is_skipped_for_the_next_one(monkeypatch):
    stub_nominatim(
        monkeypatch,
        [{"display_name": "Calgary", "boundingbox": list(CALGARY)}],
    )
    payload = {"elements": [{"type": "node", "id": 5, "tags": {"name": "Second Mirror Roofing"}}]}

    def post(url, **kwargs):
        if "first" in url:
            raise httpx.ConnectError("refused")
        return FakeResponse(200, payload)

    monkeypatch.setattr(overpass.httpx, "post", post)

    businesses = fetch_businesses("Calgary", "roofing", urls=("https://first.example", "https://second.example"))

    assert [business.name for business in businesses] == ["Second Mirror Roofing"]


def test_a_mirror_that_timed_out_its_query_is_rejected(monkeypatch):
    stub_nominatim(
        monkeypatch,
        [{"display_name": "Calgary", "boundingbox": list(CALGARY)}],
    )
    timed_out = {"elements": [], "remark": "runtime error: Query timed out in area"}
    good = {"elements": [{"type": "node", "id": 6, "tags": {"name": "Working Mirror Roofing"}}]}

    def post(url, **kwargs):
        if "slow" in url:
            return FakeResponse(200, timed_out)
        return FakeResponse(200, good)

    monkeypatch.setattr(overpass.httpx, "post", post)

    businesses = fetch_businesses("Calgary", "roofing", urls=("https://slow.example", "https://ok.example"))

    assert [business.name for business in businesses] == ["Working Mirror Roofing"]


def test_when_every_mirror_fails_the_error_is_honest(monkeypatch):
    stub_nominatim(
        monkeypatch,
        [{"display_name": "Calgary", "boundingbox": list(CALGARY)}],
    )

    def post(url, **kwargs):
        return FakeResponse(503, text="busy")

    monkeypatch.setattr(overpass.httpx, "post", post)

    with pytest.raises(OverpassError, match="rate-limit"):
        fetch_businesses("Calgary", "roofing", urls=("https://busy.example",))


def test_when_every_mirror_fails_it_falls_back_to_public_nominatim_search(monkeypatch):
    def get(url, params=None, **kwargs):
        if params and params.get("format") == "jsonv2":
            return FakeResponse(
                200,
                [
                    {
                        "osm_type": "node",
                        "osm_id": 99,
                        "category": "shop",
                        "type": "roofing",
                        "name": "Fallback Roofing",
                        "display_name": "Fallback Roofing, Calgary",
                        "address": {"house_number": "5", "road": "Main St", "city": "Calgary"},
                        "extratags": {"phone": "+1 403 555 0111", "website": "fallbackroofing.ca"},
                    }
                ],
            )
        return FakeResponse(200, [{"display_name": "Calgary", "boundingbox": list(CALGARY)}])

    monkeypatch.setattr(overpass.httpx, "get", get)
    monkeypatch.setattr(overpass.httpx, "post", lambda *args, **kwargs: FakeResponse(503, text="busy"))

    [business] = fetch_businesses("Calgary", "roofing", urls=("https://busy.example",))

    assert business.name == "Fallback Roofing"
    assert business.website == "https://fallbackroofing.ca"
    assert business.phone == "+1 403 555 0111"
    assert business.address == "5 Main St, Calgary"
    assert business.source_url == "https://www.openstreetmap.org/node/99"
