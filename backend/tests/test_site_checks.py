import httpx

from app.services.site_checks import check_site, is_stale, latest_copyright_year

MODERN_PAGE = """
<html><head><meta name="viewport" content="width=device-width">
<meta name="description" content="Roofing in Calgary"></head>
<body><footer>&copy; 2026 North Roofing</footer></body></html>
"""

OLD_PAGE = """
<html><head><title>North Roofing</title></head>
<body><p>Copyright 2009 North Roofing. All rights reserved.</p></body></html>
"""


def fake_fetch(status: int, html: str):
    def fetch(url: str, timeout: float) -> tuple[int, str]:
        return status, html

    return fetch


def test_a_modern_page_reports_secure_mobile_and_current():
    report = check_site("https://northroofing.ca", fetch=fake_fetch(200, MODERN_PAGE))

    assert report.reachable is True
    assert report.status_code == 200
    assert report.https is True
    assert report.mobile_viewport is True
    assert report.last_year == 2026
    assert is_stale(report.last_year, 2026) is False
    assert report.error is None


def test_an_old_page_is_flagged_for_a_missing_viewport_and_stale_year():
    report = check_site("http://northroofing.ca", fetch=fake_fetch(200, OLD_PAGE))

    assert report.https is False
    assert report.mobile_viewport is False
    assert report.last_year == 2009
    assert is_stale(report.last_year, 2026) is True


def test_a_site_that_does_not_answer_is_unreachable_rather_than_an_exception():
    def explode(url: str, timeout: float) -> tuple[int, str]:
        raise httpx.ConnectError("connection refused")

    report = check_site("https://gone.example", fetch=explode)

    assert report.reachable is False
    assert report.status_code is None
    assert report.https is True
    assert report.error == "connection refused"


def test_an_error_status_is_not_treated_as_a_working_site():
    report = check_site("https://broken.example", fetch=fake_fetch(503, "Service down"))

    assert report.reachable is False
    assert report.status_code == 503


def test_the_newest_copyright_year_wins():
    html = "<p>&copy; 2018 Old Co</p><p>&copy; 2024 New Co</p>"

    assert latest_copyright_year(html) == 2024
    assert latest_copyright_year("no year here") is None


def test_staleness_allows_the_previous_year():
    assert is_stale(2024, 2026) is True
    assert is_stale(2025, 2026) is False
    assert is_stale(None, 2026) is False
