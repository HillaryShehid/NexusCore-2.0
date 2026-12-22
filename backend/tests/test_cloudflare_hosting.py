"""Cloudflare Workers hosting and custom-domain flow for built sites."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient

from app.api.built_sites import get_built_site_store
from app.main import create_app
from app.services import cloudflare_service
from app.services.built_site_store import BuiltSiteStore
from app.services.cloudflare_service import CloudflareError, custom_domain_serves_site
from app.services.launch_checklist import enforce_launch_checklist
from tests.guide_fixture import decorate_with_guide

GOOD_HTML = decorate_with_guide(enforce_launch_checklist("""<!DOCTYPE html>
<html lang="en">
<head><meta charset="utf-8"><title>Maple Bean Cafe</title></head>
<body><h1>Maple Bean Cafe</h1><p>Fresh coffee and pastries.</p></body>
</html>
"""))


def make_store(tmp_path: Path) -> BuiltSiteStore:
    return BuiltSiteStore(tmp_path / "cloudflare-sites.db")


def make_app(tmp_path: Path, store: BuiltSiteStore):
    app = create_app([], auth_required=False)
    app.state.setup_token = ""
    app.state.database_path = str(tmp_path / "cloudflare-sites.db")
    app.dependency_overrides[get_built_site_store] = lambda: store
    return app


def client_for(app) -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


def create_site(store: BuiltSiteStore, title: str = "Maple Bean Cafe") -> dict:
    site = store.create(
        prompt="A warm cafe landing page",
        title=title,
        html=GOOD_HTML,
        model="test-model",
        provider="test-provider",
        status="ready",
    )
    approved = store.set_approval(site["id"], approved=True, approved_by="local-owner")
    return approved


def enable_cloudflare(monkeypatch, *, deploy=None, delete=None, exists=None):
    calls: dict[str, list] = {"deploy": [], "delete": []}

    def fake_deploy(worker_name, html, *, title=""):
        calls["deploy"].append((worker_name, html, title))
        if deploy is not None:
            return deploy(worker_name, html, title)
        return {
            "worker_name": worker_name,
            "worker_url": cloudflare_service.worker_url(worker_name),
            "result": {},
        }

    def fake_delete(worker_name):
        calls["delete"].append(worker_name)
        if delete is not None:
            return delete(worker_name)
        return None

    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "test-cloudflare-token")
    monkeypatch.setenv("NEXUS_CLOUDFLARE_TOKEN_FILE", "/nonexistent/token.txt")
    monkeypatch.setattr(cloudflare_service, "cloudflare_configured", lambda: True)
    monkeypatch.setattr(cloudflare_service, "deploy_site_worker", fake_deploy)
    monkeypatch.setattr(cloudflare_service, "delete_worker", fake_delete)
    monkeypatch.setattr(
        cloudflare_service,
        "worker_exists",
        exists if exists is not None else (lambda name: False),
    )
    return calls


def test_token_resolution_prefers_env_and_falls_back_to_file(
    tmp_path: Path, monkeypatch
) -> None:
    token_file = tmp_path / "cloudflare-workers-token.txt"
    token_file.write_text("# comment\nfile-token-value\n", encoding="utf-8")
    monkeypatch.setenv("NEXUS_CLOUDFLARE_TOKEN_FILE", str(token_file))
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "")
    assert cloudflare_service.cloudflare_api_token() == "file-token-value"
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "env-token-value")
    assert cloudflare_service.cloudflare_api_token() == "env-token-value"
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "")
    monkeypatch.setenv("NEXUS_CLOUDFLARE_TOKEN_FILE", str(tmp_path / "missing.txt"))
    assert cloudflare_service.cloudflare_api_token() == ""


def test_worker_name_validation_and_slug_generation() -> None:
    assert cloudflare_service.clean_worker_name("Maple-Bean-2") == "maple-bean-2"
    for bad in ("", "ab", "has space", "-start", "end-", "under_score", "nexuscore-2-0"):
        with pytest.raises(ValueError):
            cloudflare_service.clean_worker_name(bad)
    assert cloudflare_service.slugify_worker_name("Maple Bean Cafe") == "maple-bean-cafe"
    assert cloudflare_service.slugify_worker_name("NexusCore 2.0") == "nexuscore-2-0-site"
    assert cloudflare_service.slugify_worker_name("Café & Bakery!") == "cafe-bakery"
    assert cloudflare_service.slugify_worker_name("A", "abc123") == "site-abc123"
    assert cloudflare_service.worker_url("maple-bean-cafe") == (
        "https://maple-bean-cafe.hilalinventions.workers.dev"
    )


def test_domain_validation() -> None:
    assert cloudflare_service.clean_domain("ShopName.CA.") == "shopname.ca"
    assert cloudflare_service.clean_domain("www.shopname.co.uk") == "www.shopname.co.uk"
    for bad in (
        "",
        "localhost",
        "https://shopname.ca",
        "shopname.ca/path",
        "shopname.ca:8080",
        "shop name.ca",
        "shop_name.ca",
        "-shop.ca",
        "shop..ca",
        "123.456",
    ):
        with pytest.raises(ValueError):
            cloudflare_service.clean_domain(bad)


def test_worker_script_serves_html_with_security_headers() -> None:
    script = cloudflare_service.build_worker_script(GOOD_HTML, title="Maple Bean Cafe")
    assert "export default" in script
    assert "Maple Bean Cafe" in script
    assert "content-security-policy" in script
    assert "sandbox allow-scripts" in script
    assert "status: 405" in script
    assert "encodeURIComponent(SITE_TITLE)" in script
    assert json.dumps(GOOD_HTML, ensure_ascii=True) in script


def test_custom_domain_serves_site_requires_https_worker_header(monkeypatch) -> None:
    class FakeResponse:
        def __init__(self, status_code=200, header=""):
            self.status_code = status_code
            self.headers = {"x-nexus-site": header} if header else {}

    seen: list[str] = []

    def fake_get(url, **kwargs):
        seen.append(url)
        return FakeResponse(200, "Maple%20Bean%20Cafe")

    monkeypatch.setattr(cloudflare_service.httpx, "get", fake_get)
    assert custom_domain_serves_site("shopname.ca", "Maple Bean Cafe") is True
    assert seen == ["https://shopname.ca"]
    assert custom_domain_serves_site("shopname.ca", "Other Site") is False

    monkeypatch.setattr(
        cloudflare_service.httpx, "get", lambda url, **kwargs: FakeResponse(200, "")
    )
    assert custom_domain_serves_site("shopname.ca", "Maple Bean Cafe") is False
    monkeypatch.setattr(
        cloudflare_service.httpx, "get", lambda url, **kwargs: FakeResponse(403, "Maple%20Bean%20Cafe")
    )
    assert custom_domain_serves_site("shopname.ca", "Maple Bean Cafe") is False


def test_deploy_uploads_module_and_redacts_token_on_error(
    monkeypatch, caplog
) -> None:
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "super-secret-token")
    monkeypatch.setenv("NEXUS_CLOUDFLARE_TOKEN_FILE", "/nonexistent/token.txt")
    captured: list[dict] = []

    class FakeResponse:
        status_code = 200
        text = ""

        def json(self):
            return {"success": True, "result": {"id": "maple-bean-cafe"}}

    def fake_request(method, url, **kwargs):
        captured.append({"method": method, "url": url, **kwargs})
        return FakeResponse()

    monkeypatch.setattr(cloudflare_service.httpx, "request", fake_request)
    result = cloudflare_service.deploy_site_worker(
        "maple-bean-cafe", GOOD_HTML, title="Maple Bean Cafe"
    )
    assert result["worker_url"] == "https://maple-bean-cafe.hilalinventions.workers.dev"
    assert len(captured) == 2
    upload = captured[0]
    assert upload["method"] == "PUT"
    assert upload["url"].endswith(
        "/accounts/f4237d98e1afa793538c64605b9f0d72/workers/scripts/maple-bean-cafe"
    )
    assert upload["headers"]["Authorization"] == "Bearer super-secret-token"
    metadata = json.loads(upload["files"]["metadata"][1])
    assert metadata["main_module"] == "maple-bean-cafe.mjs"
    module_name, module_bytes, module_type = upload["files"]["maple-bean-cafe.mjs"]
    assert module_name == "maple-bean-cafe.mjs"
    assert module_type == "application/javascript+module"
    assert b"Maple Bean Cafe" in module_bytes
    subdomain = captured[1]
    assert subdomain["method"] == "POST"
    assert subdomain["url"].endswith(
        "/accounts/f4237d98e1afa793538c64605b9f0d72/workers/scripts/maple-bean-cafe/subdomain"
    )
    assert subdomain["json"] == {"enabled": True, "previews_enabled": False}

    class ErrorResponse:
        status_code = 403
        text = ""

        def json(self):
            return {
                "success": False,
                "errors": [
                    {
                        "code": 10000,
                        "message": "Authentication error super-secret-token",
                    }
                ],
            }

    monkeypatch.setattr(
        cloudflare_service.httpx, "request", lambda *a, **k: ErrorResponse()
    )
    with caplog.at_level(logging.WARNING):
        with pytest.raises(CloudflareError) as excinfo:
            cloudflare_service.deploy_site_worker("maple-bean-cafe", GOOD_HTML)
    assert "Cloudflare rejected the Worker upload for maple-bean-cafe" in str(
        excinfo.value
    )
    assert "10000: Authentication error" in str(excinfo.value)
    assert "super-secret-token" not in str(excinfo.value)
    assert "super-secret-token" not in caplog.text
    assert "[redacted]" in caplog.text


@pytest.mark.anyio
async def test_publish_deploys_worker_republish_updates_and_unpublish_removes(
    tmp_path, monkeypatch
) -> None:
    store = make_store(tmp_path)
    site = create_site(store)
    calls = enable_cloudflare(monkeypatch)
    app = make_app(tmp_path, store)

    async with client_for(app) as client:
        response = await client.post(f"/api/built-sites/{site['id']}/publish")
        assert response.status_code == 200, response.text
        published = response.json()
        assert published["published"] is True
        assert published["publish_provider"] == "cloudflare_worker"
        assert published["worker_name"] == "maple-bean-cafe"
        assert published["worker_url"] == (
            "https://maple-bean-cafe.hilalinventions.workers.dev"
        )
        assert published["publish_status"] == "live"
        assert published["last_published_at"]
        assert published["publish_error"] is None
        assert calls["deploy"][0][0] == "maple-bean-cafe"
        assert calls["deploy"][0][1].strip() == GOOD_HTML.strip()

        # The Render fallback URL still serves the same site.
        fallback = await client.get(f"/s/{published['slug']}")
        assert fallback.status_code == 200
        assert "Maple Bean Cafe" in fallback.text

        again = await client.post(f"/api/built-sites/{site['id']}/publish")
        assert again.status_code == 200
        assert again.json()["worker_name"] == "maple-bean-cafe"
        assert len(calls["deploy"]) == 2

        down = await client.post(f"/api/built-sites/{site['id']}/unpublish")
        assert down.status_code == 200
        body = down.json()
        assert body["published"] is False
        assert body["publish_status"] == "unpublished"
        assert calls["delete"] == ["maple-bean-cafe"]
        assert (await client.get(f"/s/{published['slug']}")).status_code == 404
        assert store.get(site["id"]) is not None

        back = await client.post(f"/api/built-sites/{site['id']}/publish")
        assert back.status_code == 200
        assert back.json()["worker_name"] == "maple-bean-cafe"
        assert len(calls["deploy"]) == 3


@pytest.mark.anyio
async def test_publish_failure_keeps_render_fallback_and_plain_error(
    tmp_path, monkeypatch
) -> None:
    store = make_store(tmp_path)
    site = create_site(store)

    def fail_deploy(worker_name, html, title):
        raise CloudflareError(
            "Cloudflare rejected the Worker upload for maple-bean-cafe: 10000: bad token"
        )

    enable_cloudflare(monkeypatch, deploy=fail_deploy)
    app = make_app(tmp_path, store)

    async with client_for(app) as client:
        response = await client.post(f"/api/built-sites/{site['id']}/publish")
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["published"] is True
        assert body["publish_provider"] == "cloudflare_worker"
        assert body["publish_status"] == "failed"
        assert body["publish_error"] == (
            "Cloudflare rejected the Worker upload for maple-bean-cafe: 10000: bad token"
        )
        assert body["worker_name"] == "maple-bean-cafe"
        fallback = await client.get(f"/s/{body['slug']}")
        assert fallback.status_code == 200


@pytest.mark.anyio
async def test_publish_without_cloudflare_token_uses_render_fallback(
    tmp_path, monkeypatch
) -> None:
    store = make_store(tmp_path)
    site = create_site(store)
    monkeypatch.setenv("CLOUDFLARE_API_TOKEN", "")
    monkeypatch.setenv("NEXUS_CLOUDFLARE_TOKEN_FILE", "/nonexistent/token.txt")
    app = make_app(tmp_path, store)

    async with client_for(app) as client:
        response = await client.post(f"/api/built-sites/{site['id']}/publish")
        assert response.status_code == 200
        body = response.json()
        assert body["published"] is True
        assert body["publish_provider"] == "render"
        assert body["publish_status"] == "fallback"
        assert body["worker_name"] == ""
        assert body["worker_url"] == ""
        assert (await client.get(f"/s/{body['slug']}")).status_code == 200


@pytest.mark.anyio
async def test_worker_names_are_unique_and_editable_with_redeploy(
    tmp_path, monkeypatch
) -> None:
    store = make_store(tmp_path)
    first = create_site(store, "Maple Bean Cafe")
    second = create_site(store, "Maple Bean Cafe")
    calls = enable_cloudflare(monkeypatch)
    app = make_app(tmp_path, store)

    async with client_for(app) as client:
        one = (await client.post(f"/api/built-sites/{first['id']}/publish")).json()
        two = (await client.post(f"/api/built-sites/{second['id']}/publish")).json()
        assert one["worker_name"] == "maple-bean-cafe"
        assert two["worker_name"] == "maple-bean-cafe-2"

        bad = await client.patch(
            f"/api/built-sites/{first['id']}/worker-name",
            json={"worker_name": "Bad Name!"},
        )
        assert bad.status_code == 422
        reserved = await client.patch(
            f"/api/built-sites/{first['id']}/worker-name",
            json={"worker_name": "nexuscore-2-0"},
        )
        assert reserved.status_code == 422
        duplicate = await client.patch(
            f"/api/built-sites/{first['id']}/worker-name",
            json={"worker_name": "maple-bean-cafe-2"},
        )
        assert duplicate.status_code == 409
        assert "already used" in duplicate.json()["detail"]

        renamed = await client.patch(
            f"/api/built-sites/{first['id']}/worker-name",
            json={"worker_name": "maple-bean-new"},
        )
        assert renamed.status_code == 200, renamed.text
        body = renamed.json()
        assert body["worker_name"] == "maple-bean-new"
        assert body["worker_url"] == (
            "https://maple-bean-new.hilalinventions.workers.dev"
        )
        assert calls["deploy"][-1][0] == "maple-bean-new"
        assert calls["delete"][-1] == "maple-bean-cafe"


@pytest.mark.anyio
async def test_worker_name_rejects_existing_cloudflare_script(
    tmp_path, monkeypatch
) -> None:
    store = make_store(tmp_path)
    site = create_site(store)
    enable_cloudflare(monkeypatch, exists=lambda name: name == "taken-worker")
    app = make_app(tmp_path, store)

    async with client_for(app) as client:
        response = await client.patch(
            f"/api/built-sites/{site['id']}/worker-name",
            json={"worker_name": "taken-worker"},
        )
        assert response.status_code == 409
        assert "already used by another Cloudflare Worker" in response.json()["detail"]


@pytest.mark.anyio
async def test_domain_in_cloudflare_account_attaches_and_removes(
    tmp_path, monkeypatch
) -> None:
    store = make_store(tmp_path)
    site = create_site(store)
    enable_cloudflare(monkeypatch)
    attached: list[tuple] = []
    detached: list[str] = []
    monkeypatch.setattr(
        cloudflare_service,
        "find_zone",
        lambda domain: {
            "id": "zone-1",
            "name": "shopname.ca",
            "name_servers": ["ns1.cloudflare.com", "ns2.cloudflare.com"],
        },
    )
    monkeypatch.setattr(cloudflare_service, "find_worker_domain", lambda host: None)

    def fake_attach(worker_name, hostname, zone_id, zone_name):
        attached.append((worker_name, hostname, zone_id, zone_name))
        return {"id": "domain-1", "hostname": hostname, "service": worker_name}

    monkeypatch.setattr(cloudflare_service, "attach_worker_domain", fake_attach)
    monkeypatch.setattr(
        cloudflare_service, "detach_worker_domain", lambda domain_id: detached.append(domain_id)
    )
    app = make_app(tmp_path, store)

    async with client_for(app) as client:
        published = (await client.post(f"/api/built-sites/{site['id']}/publish")).json()
        assert published["publish_status"] == "live"

        invalid = await client.post(
            f"/api/built-sites/{site['id']}/domain",
            json={"domain": "https://shopname.ca/path"},
        )
        assert invalid.status_code == 422
        own_worker = await client.post(
            f"/api/built-sites/{site['id']}/domain",
            json={"domain": "maple-bean-cafe.hilalinventions.workers.dev"},
        )
        assert own_worker.status_code == 422

        connected = await client.post(
            f"/api/built-sites/{site['id']}/domain",
            json={"domain": "ShopName.CA"},
        )
        assert connected.status_code == 200, connected.text
        body = connected.json()
        assert body["domain"] == "shopname.ca"
        assert body["status"] == "live"
        assert body["connected"] is True
        assert body["live_url"] == "https://shopname.ca"
        assert body["zone_in_account"] is True
        assert body["dns_records"] == []
        assert body["nameservers"] == ["ns1.cloudflare.com", "ns2.cloudflare.com"]
        assert attached == [("maple-bean-cafe", "shopname.ca", "zone-1", "shopname.ca")]

        status = await client.get(f"/api/built-sites/{site['id']}/domain/status")
        assert status.status_code == 200
        assert status.json()["status"] == "live"
        assert len(attached) == 1

        # A second site cannot claim the same domain.
        other = create_site(store, "Other Cafe")
        await client.post(f"/api/built-sites/{other['id']}/publish")
        conflict = await client.post(
            f"/api/built-sites/{other['id']}/domain",
            json={"domain": "shopname.ca"},
        )
        assert conflict.status_code == 409
        assert conflict.json()["detail"] == (
            "That domain is already connected to another site. Remove it there first."
        )

        removed = await client.delete(f"/api/built-sites/{site['id']}/domain")
        assert removed.status_code == 200
        assert removed.json()["status"] == "none"
        assert removed.json()["domain"] is None
        assert detached == ["domain-1"]
        assert store.get(site["id"])["custom_domain"] == ""


@pytest.mark.anyio
async def test_domain_outside_account_shows_dns_and_check_again_marks_live(
    tmp_path, monkeypatch
) -> None:
    store = make_store(tmp_path)
    site = create_site(store)
    enable_cloudflare(monkeypatch)
    monkeypatch.setattr(cloudflare_service, "find_zone", lambda domain: None)
    resolved = {"cname": False, "serves": False}
    monkeypatch.setattr(
        cloudflare_service,
        "dns_points_to_worker",
        lambda domain, worker_name: resolved["cname"],
    )
    monkeypatch.setattr(
        cloudflare_service,
        "custom_domain_serves_site",
        lambda domain, title="": resolved["serves"],
    )
    app = make_app(tmp_path, store)

    async with client_for(app) as client:
        await client.post(f"/api/built-sites/{site['id']}/publish")
        connected = await client.post(
            f"/api/built-sites/{site['id']}/domain",
            json={"domain": "shopname.ca"},
        )
        assert connected.status_code == 200, connected.text
        body = connected.json()
        assert body["status"] == "pending_dns"
        assert body["connected"] is False
        assert body["zone_in_account"] is False
        assert body["dns_records"] == [
            {
                "type": "CNAME",
                "name": "shopname.ca",
                "target": "maple-bean-cafe.hilalinventions.workers.dev",
                "proxied": None,
                "note": (
                    "Add this at the customer's domain registrar. Use @ if the "
                    "registrar asks for the root name."
                ),
            }
        ]
        assert "shopname.ca" in body["customer_message"]
        assert "maple-bean-cafe.hilalinventions.workers.dev" in body["customer_message"]
        assert "CNAME" in body["instructions"]
        assert "Cloudflare dashboard" in body["instructions"]

        still_pending = await client.get(
            f"/api/built-sites/{site['id']}/domain/status"
        )
        assert still_pending.status_code == 200
        assert still_pending.json()["status"] == "pending_dns"
        assert still_pending.json()["dns_records"][0]["target"] == (
            "maple-bean-cafe.hilalinventions.workers.dev"
        )

        # A CNAME to workers.dev alone does not serve a Worker custom domain;
        # keep it pending until the HTTPS probe actually reaches the Worker.
        resolved["cname"] = True
        cname_only = await client.get(f"/api/built-sites/{site['id']}/domain/status")
        assert cname_only.status_code == 200
        assert cname_only.json()["status"] == "pending_dns"
        assert cname_only.json()["connected"] is False
        assert "not serving the site over HTTPS yet" in cname_only.json()["message"]

        resolved["serves"] = True
        live = await client.get(f"/api/built-sites/{site['id']}/domain/status")
        assert live.status_code == 200
        live_body = live.json()
        assert live_body["status"] == "live"
        assert live_body["connected"] is True
        assert live_body["live_url"] == "https://shopname.ca"
        assert live_body["dns_records"] == []
        assert live_body["checked_at"]
        assert "HTTPS" in live_body["message"]

        removed = await client.delete(f"/api/built-sites/{site['id']}/domain")
        assert removed.status_code == 200
        assert removed.json()["status"] == "none"


@pytest.mark.anyio
async def test_domain_attach_rejection_returns_plain_502(
    tmp_path, monkeypatch
) -> None:
    store = make_store(tmp_path)
    site = create_site(store)
    enable_cloudflare(monkeypatch)
    monkeypatch.setattr(
        cloudflare_service,
        "find_zone",
        lambda domain: {"id": "zone-1", "name": "shopname.ca"},
    )
    monkeypatch.setattr(cloudflare_service, "find_worker_domain", lambda host: None)

    def reject(*args, **kwargs):
        raise CloudflareError(
            "Cloudflare rejected the custom domain attach for shopname.ca: "
            "1001: domain is already in use"
        )

    monkeypatch.setattr(cloudflare_service, "attach_worker_domain", reject)
    app = make_app(tmp_path, store)

    async with client_for(app) as client:
        await client.post(f"/api/built-sites/{site['id']}/publish")
        response = await client.post(
            f"/api/built-sites/{site['id']}/domain",
            json={"domain": "shopname.ca"},
        )
        assert response.status_code == 502
        assert response.json()["detail"] == (
            "Cloudflare rejected the custom domain attach for shopname.ca: "
            "1001: domain is already in use"
        )
        assert store.get(site["id"])["custom_domain"] == ""


@pytest.mark.anyio
async def test_domain_requires_published_worker_and_rejects_other_worker_binding(
    tmp_path, monkeypatch
) -> None:
    store = make_store(tmp_path)
    site = create_site(store)
    enable_cloudflare(monkeypatch)
    app = make_app(tmp_path, store)

    async with client_for(app) as client:
        before = await client.post(
            f"/api/built-sites/{site['id']}/domain",
            json={"domain": "shopname.ca"},
        )
        assert before.status_code == 409
        assert "Publish the site to Cloudflare Workers" in before.json()["detail"]

        await client.post(f"/api/built-sites/{site['id']}/publish")
        monkeypatch.setattr(
            cloudflare_service,
            "find_zone",
            lambda domain: {"id": "zone-1", "name": "shopname.ca"},
        )
        monkeypatch.setattr(
            cloudflare_service,
            "find_worker_domain",
            lambda host: {"id": "other-domain", "service": "other-worker"},
        )
        conflict = await client.post(
            f"/api/built-sites/{site['id']}/domain",
            json={"domain": "shopname.ca"},
        )
        assert conflict.status_code == 409
        assert "another Worker" in conflict.json()["detail"]


@pytest.mark.anyio
async def test_check_again_attach_failure_marks_domain_failed_with_error(
    tmp_path, monkeypatch
) -> None:
    store = make_store(tmp_path)
    site = create_site(store)
    enable_cloudflare(monkeypatch)
    monkeypatch.setattr(cloudflare_service, "find_zone", lambda domain: None)
    monkeypatch.setattr(
        cloudflare_service, "dns_points_to_worker", lambda domain, worker: False
    )
    app = make_app(tmp_path, store)

    async with client_for(app) as client:
        await client.post(f"/api/built-sites/{site['id']}/publish")
        await client.post(
            f"/api/built-sites/{site['id']}/domain",
            json={"domain": "shopname.ca"},
        )
        monkeypatch.setattr(
            cloudflare_service,
            "find_zone",
            lambda domain: {"id": "zone-1", "name": "shopname.ca"},
        )
        monkeypatch.setattr(cloudflare_service, "find_worker_domain", lambda host: None)

        def reject(*args, **kwargs):
            raise CloudflareError(
                "Cloudflare rejected the custom domain attach for shopname.ca: "
                "1001: domain is already in use"
            )

        monkeypatch.setattr(cloudflare_service, "attach_worker_domain", reject)
        response = await client.get(f"/api/built-sites/{site['id']}/domain/status")
        assert response.status_code == 200
        body = response.json()
        assert body["status"] == "failed"
        assert body["connected"] is False
        assert body["error"] == (
            "Cloudflare rejected the custom domain attach for shopname.ca: "
            "1001: domain is already in use"
        )
        assert body["message"] == "Cloudflare could not connect this domain yet."


@pytest.mark.anyio
async def test_unpublish_keeps_domain_saved_and_republish_reattaches(
    tmp_path, monkeypatch
) -> None:
    store = make_store(tmp_path)
    site = create_site(store)
    enable_cloudflare(monkeypatch)
    monkeypatch.setattr(
        cloudflare_service,
        "find_zone",
        lambda domain: {"id": "zone-1", "name": "shopname.ca"},
    )
    monkeypatch.setattr(cloudflare_service, "find_worker_domain", lambda host: None)
    attached: list[str] = []
    detached: list[str] = []

    def fake_attach(worker_name, hostname, zone_id, zone_name):
        attached.append(worker_name)
        return {"id": f"domain-{len(attached)}", "hostname": hostname, "service": worker_name}

    monkeypatch.setattr(cloudflare_service, "attach_worker_domain", fake_attach)
    monkeypatch.setattr(
        cloudflare_service, "detach_worker_domain", lambda domain_id: detached.append(domain_id)
    )
    app = make_app(tmp_path, store)

    async with client_for(app) as client:
        await client.post(f"/api/built-sites/{site['id']}/publish")
        connected = await client.post(
            f"/api/built-sites/{site['id']}/domain",
            json={"domain": "shopname.ca"},
        )
        assert connected.json()["status"] == "live"

        down = await client.post(f"/api/built-sites/{site['id']}/unpublish")
        assert down.status_code == 200
        down_body = down.json()
        assert down_body["published"] is False
        assert down_body["custom_domain"] == "shopname.ca"
        assert down_body["domain_status"] == "unpublished"
        assert detached == ["domain-1"]

        status = await client.get(f"/api/built-sites/{site['id']}/domain/status")
        assert status.status_code == 200
        assert status.json()["status"] == "unpublished"

        back = await client.post(f"/api/built-sites/{site['id']}/publish")
        assert back.status_code == 200
        back_body = back.json()
        assert back_body["publish_status"] == "live"
        assert back_body["domain_status"] == "live"
        assert back_body["domain_worker_domain_id"] == "domain-2"
        assert attached == ["maple-bean-cafe", "maple-bean-cafe"]


@pytest.mark.anyio
async def test_pending_cloudflare_zone_shows_nameservers_and_attaches_when_active(
    tmp_path, monkeypatch
) -> None:
    store = make_store(tmp_path)
    site = create_site(store)
    enable_cloudflare(monkeypatch)
    zone = {
        "id": "zone-1",
        "name": "shopname.ca",
        "status": "pending",
        "name_servers": ["anna.ns.cloudflare.com", "bob.ns.cloudflare.com"],
    }
    monkeypatch.setattr(cloudflare_service, "find_zone", lambda domain: zone)
    monkeypatch.setattr(cloudflare_service, "find_worker_domain", lambda host: None)
    attached: list[tuple] = []

    def fake_attach(worker_name, hostname, zone_id, zone_name):
        attached.append((worker_name, hostname, zone_id, zone_name))
        return {"id": "domain-1", "hostname": hostname, "service": worker_name}

    monkeypatch.setattr(cloudflare_service, "attach_worker_domain", fake_attach)
    app = make_app(tmp_path, store)

    async with client_for(app) as client:
        await client.post(f"/api/built-sites/{site['id']}/publish")
        response = await client.post(
            f"/api/built-sites/{site['id']}/domain",
            json={"domain": "shopname.ca"},
        )
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["status"] == "pending_dns"
        assert body["connected"] is False
        assert body["zone_in_account"] is True
        assert body["nameservers"] == [
            "anna.ns.cloudflare.com",
            "bob.ns.cloudflare.com",
        ]
        assert [record["type"] for record in body["dns_records"]] == ["NS", "NS"]
        assert [record["target"] for record in body["dns_records"]] == [
            "anna.ns.cloudflare.com",
            "bob.ns.cloudflare.com",
        ]
        assert "change the nameservers" in body["customer_message"]
        assert attached == []

        # Renaming the Worker while nameservers are pending keeps the NS route.
        renamed = await client.patch(
            f"/api/built-sites/{site['id']}/worker-name",
            json={"worker_name": "shopname-worker"},
        )
        assert renamed.status_code == 200, renamed.text
        renamed_body = renamed.json()
        assert renamed_body["domain_status"] == "pending_dns"
        assert [record["type"] for record in renamed_body["domain_dns_records"]] == [
            "NS",
            "NS",
        ]
        assert attached == []

        zone["status"] = "active"
        checked = await client.get(f"/api/built-sites/{site['id']}/domain/status")
        assert checked.status_code == 200, checked.text
        checked_body = checked.json()
        assert checked_body["status"] == "live"
        assert checked_body["connected"] is True
        assert checked_body["zone_in_account"] is True
        assert checked_body["dns_records"] == []
        assert attached == [("shopname-worker", "shopname.ca", "zone-1", "shopname.ca")]


@pytest.mark.anyio
async def test_pending_domain_survives_unpublish_and_rename_updates_target(
    tmp_path, monkeypatch
) -> None:
    store = make_store(tmp_path)
    site = create_site(store)
    enable_cloudflare(monkeypatch)
    monkeypatch.setattr(cloudflare_service, "find_zone", lambda domain: None)
    resolved = {"cname": False, "serves": False}
    monkeypatch.setattr(
        cloudflare_service,
        "dns_points_to_worker",
        lambda domain, worker_name: resolved["cname"],
    )
    monkeypatch.setattr(
        cloudflare_service,
        "custom_domain_serves_site",
        lambda domain, title="": resolved["serves"],
    )
    app = make_app(tmp_path, store)

    async with client_for(app) as client:
        await client.post(f"/api/built-sites/{site['id']}/publish")
        connected = await client.post(
            f"/api/built-sites/{site['id']}/domain",
            json={"domain": "shopname.ca"},
        )
        assert connected.json()["dns_records"][0]["target"] == (
            "maple-bean-cafe.hilalinventions.workers.dev"
        )

        await client.post(f"/api/built-sites/{site['id']}/unpublish")
        back = await client.post(f"/api/built-sites/{site['id']}/publish")
        back_body = back.json()
        assert back_body["domain_status"] == "pending_dns"
        assert back_body["domain_dns_records"][0]["target"] == (
            "maple-bean-cafe.hilalinventions.workers.dev"
        )

        await client.post(f"/api/built-sites/{site['id']}/unpublish")
        renamed = await client.patch(
            f"/api/built-sites/{site['id']}/worker-name",
            json={"worker_name": "maple-bean-new"},
        )
        assert renamed.status_code == 200, renamed.text
        renamed_body = renamed.json()
        assert renamed_body["published"] is False
        assert renamed_body["domain_status"] == "pending_dns"
        assert renamed_body["domain_dns_records"][0]["target"] == (
            "maple-bean-new.hilalinventions.workers.dev"
        )

        back_again = await client.post(f"/api/built-sites/{site['id']}/publish")
        back_again_body = back_again.json()
        assert back_again_body["worker_name"] == "maple-bean-new"
        assert back_again_body["domain_status"] == "pending_dns"
        assert back_again_body["domain_dns_records"][0]["target"] == (
            "maple-bean-new.hilalinventions.workers.dev"
        )

        resolved["cname"] = True
        pending = await client.get(f"/api/built-sites/{site['id']}/domain/status")
        assert pending.json()["status"] == "pending_dns"
        resolved["serves"] = True
        live = await client.get(f"/api/built-sites/{site['id']}/domain/status")
        assert live.json()["status"] == "live"


@pytest.mark.anyio
async def test_delete_site_removes_worker_and_detaches_domain(
    tmp_path, monkeypatch
) -> None:
    store = make_store(tmp_path)
    site = create_site(store)
    calls = enable_cloudflare(monkeypatch)
    monkeypatch.setattr(
        cloudflare_service,
        "find_zone",
        lambda domain: {"id": "zone-1", "name": "shopname.ca"},
    )
    monkeypatch.setattr(cloudflare_service, "find_worker_domain", lambda host: None)
    detached: list[str] = []
    monkeypatch.setattr(
        cloudflare_service,
        "attach_worker_domain",
        lambda worker_name, hostname, zone_id, zone_name: {
            "id": "domain-del",
            "hostname": hostname,
            "service": worker_name,
        },
    )
    monkeypatch.setattr(
        cloudflare_service,
        "detach_worker_domain",
        lambda domain_id: detached.append(domain_id),
    )
    app = make_app(tmp_path, store)

    async with client_for(app) as client:
        await client.post(f"/api/built-sites/{site['id']}/publish")
        connected = await client.post(
            f"/api/built-sites/{site['id']}/domain",
            json={"domain": "shopname.ca"},
        )
        assert connected.json()["status"] == "live"

        deleted = await client.delete(f"/api/built-sites/{site['id']}")
        assert deleted.status_code == 204
        assert detached == ["domain-del"]
        assert calls["delete"] == ["maple-bean-cafe"]
        assert store.get(site["id"]) is None


@pytest.mark.anyio
async def test_rename_after_failed_publish_marks_worker_live(tmp_path, monkeypatch) -> None:
    store = make_store(tmp_path)
    site = create_site(store)
    attempts = {"count": 0}

    def deploy(worker_name, html, title):
        attempts["count"] += 1
        if attempts["count"] == 1:
            raise CloudflareError(
                "Cloudflare rejected the Worker upload for maple-bean-cafe: 10000: bad token"
            )
        return {"worker_name": worker_name, "worker_url": "", "result": {}}

    enable_cloudflare(monkeypatch, deploy=deploy)
    app = make_app(tmp_path, store)

    async with client_for(app) as client:
        failed = await client.post(f"/api/built-sites/{site['id']}/publish")
        assert failed.json()["publish_status"] == "failed"
        renamed = await client.patch(
            f"/api/built-sites/{site['id']}/worker-name",
            json={"worker_name": "maple-bean-fixed"},
        )
        assert renamed.status_code == 200, renamed.text
        body = renamed.json()
        assert body["worker_name"] == "maple-bean-fixed"
        assert body["publish_status"] == "live"
        assert body["publish_error"] is None
        assert body["last_published_at"]
