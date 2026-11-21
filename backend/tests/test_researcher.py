from fastapi.testclient import TestClient

from app.main import app
from app.services import researcher
from app.services.overpass import Business, OverpassError
from app.services.researcher import score_lead
from app.services.site_checks import SiteReport

client = TestClient(app)


def business(name: str, website: str | None) -> Business:
    return Business(name=name, website=website, phone=None, address=None, osm="node/1")


def working_site(url: str, *, https: bool = True, mobile: bool = True, year: int | None = 2026):
    return SiteReport(
        url=url,
        reachable=True,
        status_code=200,
        https=https,
        mobile_viewport=mobile,
        last_year=year,
    )


def test_a_business_with_no_website_is_the_strongest_lead():
    score, problems = score_lead(business("No Site", None), None, 2026)

    assert score == 90
    assert problems == ["No website listed"]


def test_a_site_that_does_not_load_ranks_below_a_missing_one():
    report = SiteReport(url="https://broken.ca", reachable=False, https=True, error="refused")

    score, problems = score_lead(business("Broken", "https://broken.ca"), report, 2026)

    assert score == 85
    assert problems == ["Website does not load"]


def test_problems_add_up_on_a_site_that_loads():
    report = working_site("http://old.ca", https=False, mobile=False, year=2015)

    score, problems = score_lead(business("Old", "http://old.ca"), report, 2026)

    assert score == 60 + 50 + 30
    assert problems == [
        "No secure (https) address",
        "Not built for phones",
        "Looks unchanged since 2015",
    ]


def test_a_current_site_scores_low_and_has_no_problems():
    report = working_site("https://modern.ca")

    score, problems = score_lead(business("Modern", "https://modern.ca"), report, 2026)

    assert score == 5
    assert problems == []


def test_research_ranks_no_website_first_then_broken_then_current(monkeypatch):
    def fake_businesses(city: str, niche: str) -> list[Business]:
        assert (city, niche) == ("Calgary", "roofing")
        return [
            business("Modern Roofing", "https://modern.ca"),
            business("No Site Roofing", None),
            business("Broken Roofing", "https://broken.ca"),
        ]

    def fake_check(url: str) -> SiteReport:
        if "broken" in url:
            return SiteReport(url=url, reachable=False, https=True, error="refused")
        return working_site(url)

    monkeypatch.setattr(researcher, "fetch_businesses", fake_businesses)
    monkeypatch.setattr(researcher, "check_site", fake_check)

    leads, found = researcher.research_leads("Calgary", "roofing", current_year=2026)

    assert found == 3
    assert [lead.name for lead in leads] == [
        "No Site Roofing",
        "Broken Roofing",
        "Modern Roofing",
    ]
    assert leads[0].problems == ("No website listed",)
    assert leads[2].score == 5


def test_duplicate_businesses_are_only_reported_once(monkeypatch):
    def fake_businesses(city: str, niche: str) -> list[Business]:
        return [business("Same Roofing", None), business("same roofing", None)]

    monkeypatch.setattr(researcher, "fetch_businesses", fake_businesses)

    leads, found = researcher.research_leads("Calgary", "roofing", current_year=2026)

    assert found == 1
    assert len(leads) == 1


def test_the_result_count_can_be_limited(monkeypatch):
    def fake_businesses(city: str, niche: str) -> list[Business]:
        return [business(f"Roofing {index}", None) for index in range(5)]

    monkeypatch.setattr(researcher, "fetch_businesses", fake_businesses)

    leads, found = researcher.research_leads("Calgary", "roofing", limit=2)

    assert found == 5
    assert len(leads) == 2


def test_endpoint_returns_ranked_leads(monkeypatch):
    def fake_businesses(city: str, niche: str) -> list[Business]:
        return [
            Business(
                name="No Site Roofing",
                website=None,
                phone="403-555-0100",
                address="12 Main St, Calgary",
                osm="node/9",
            )
        ]

    monkeypatch.setattr(researcher, "fetch_businesses", fake_businesses)

    response = client.post("/api/research", json={"city": "Calgary", "niche": "roofing"})

    assert response.status_code == 200
    body = response.json()
    assert body["found"] == 1
    assert body["leads"][0] == {
        "name": "No Site Roofing",
        "website": None,
        "phone": "403-555-0100",
        "address": "12 Main St, Calgary",
        "score": 90,
        "problems": ["No website listed"],
        "source": "node/9",
    }


def test_endpoint_reports_an_unreachable_data_source(monkeypatch):
    def boom(city: str, niche: str) -> list[Business]:
        raise OverpassError("Could not reach the free OpenStreetMap (Overpass) service.")

    monkeypatch.setattr(researcher, "fetch_businesses", boom)

    response = client.post("/api/research", json={"city": "Calgary", "niche": "roofing"})

    assert response.status_code == 502
    assert "OpenStreetMap" in response.json()["detail"]


def test_endpoint_rejects_a_nonsense_limit():
    response = client.post(
        "/api/research", json={"city": "Calgary", "niche": "roofing", "limit": 0}
    )

    assert response.status_code == 422
