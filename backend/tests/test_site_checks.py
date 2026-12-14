import socket

import httpx
import pytest

from app.services import site_checks
from app.services.site_checks import (
    check_site,
    is_stale,
    latest_copyright_year,
    validate_public_url,
)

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


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:8000",
        "http://127.0.0.1",
        "http://[::1]",
        "http://192.168.1.4",
        "http://169.254.169.254/latest/meta-data",
    ],
)
def test_private_targets_are_refused_before_any_transport(url):
    with pytest.raises(ValueError, match="local or private"):
        validate_public_url(url, resolve=False)


def test_a_hostname_that_resolves_private_is_refused(monkeypatch):
    monkeypatch.setattr(
        site_checks.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 80))
        ],
    )

    with pytest.raises(ValueError, match="local or private"):
        validate_public_url("http://internal.example")


def test_a_redirect_to_a_private_address_is_refused(monkeypatch):
    monkeypatch.setattr(
        site_checks.socket,
        "getaddrinfo",
        lambda *args, **kwargs: [
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 80))
        ],
    )

    class Redirect:
        status_code = 302
        headers = {"location": "http://169.254.169.254/latest/meta-data"}
        text = ""

    monkeypatch.setattr(site_checks.httpx, "get", lambda *args, **kwargs: Redirect())

    with pytest.raises(ValueError, match="local or private"):
        site_checks._http_get("http://public.example", 1)


def test_check_site_reports_a_local_target_as_down_without_calling_fetch():
    called = False

    def fetch(url: str, timeout: float) -> tuple[int, str]:
        nonlocal called
        called = True
        return 200, ""

    report = check_site("http://127.0.0.1", fetch=fetch)

    assert report.reachable is False
    assert "local or private" in (report.error or "")
    assert called is False
