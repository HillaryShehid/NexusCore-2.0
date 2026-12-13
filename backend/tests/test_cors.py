from fastapi.testclient import TestClient

from app.core.config import load_allowed_origins
from app.main import create_app


def test_allowed_origins_default_to_local(monkeypatch) -> None:
    monkeypatch.delenv("NEXUS_ALLOWED_ORIGINS", raising=False)

    origins = load_allowed_origins(env_file=None)

    assert "http://localhost:3000" in origins
    assert "http://127.0.0.1:5173" in origins


def test_allowed_origins_are_read_from_the_environment(monkeypatch) -> None:
    monkeypatch.setenv(
        "NEXUS_ALLOWED_ORIGINS",
        "https://nexus.pages.example, https://www.example.test/ ",
    )

    assert load_allowed_origins(env_file=None) == [
        "https://nexus.pages.example",
        "https://www.example.test",
    ]


def test_empty_allowed_origins_keep_local_defaults(monkeypatch) -> None:
    monkeypatch.setenv("NEXUS_ALLOWED_ORIGINS", "  ,  ")

    origins = load_allowed_origins(env_file=None)

    assert "http://localhost:3000" in origins


def test_cors_allows_a_configured_origin() -> None:
    client = TestClient(create_app(["https://nexus.pages.example"]))

    response = client.get(
        "/api/health", headers={"Origin": "https://nexus.pages.example"}
    )

    assert response.status_code == 200
    assert (
        response.headers["access-control-allow-origin"]
        == "https://nexus.pages.example"
    )


def test_cors_rejects_an_unknown_origin() -> None:
    client = TestClient(create_app(["https://nexus.pages.example"]))

    response = client.get(
        "/api/health", headers={"Origin": "https://other.example.test"}
    )

    assert "access-control-allow-origin" not in response.headers


def test_cors_answers_a_preflight() -> None:
    client = TestClient(create_app(["https://nexus.pages.example"]))

    response = client.options(
        "/api/chat",
        headers={
            "Origin": "https://nexus.pages.example",
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type",
        },
    )

    assert response.status_code == 200
    assert (
        response.headers["access-control-allow-origin"]
        == "https://nexus.pages.example"
    )
