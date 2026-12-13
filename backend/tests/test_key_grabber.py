"""Tests for the key grabber: pattern detection, clean capture and no leaks."""

from __future__ import annotations

from app.services import key_grabber
from app.services.key_grabber import detect_provider, watch_and_capture
from app.services.nexus_router import NexusRouter

GEMINI = "AIza" + "a" * 35
GROQ = "gsk_" + "b" * 40
CEREBRAS = "csk-" + "c" * 40
OPENROUTER = "sk-or-v1-" + "d" * 64


class FakeClock:
    """Moves the deadline forward without making the test wait."""

    def __init__(self) -> None:
        self.now = 0.0

    def time(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += max(0.75, seconds)


def test_key_prefixes_map_to_the_right_provider() -> None:
    assert detect_provider(GEMINI) == "gemini"
    assert detect_provider(GROQ) == "groq"
    assert detect_provider(CEREBRAS) == "cerebras"
    assert detect_provider(OPENROUTER) == "openrouter"


def test_plain_text_and_partial_keys_are_ignored() -> None:
    assert detect_provider("") is None
    assert detect_provider("hello world") is None
    assert detect_provider("AIza short") is None
    assert detect_provider("gsk_" + "a" * 10) is None
    assert detect_provider("some gsk_key_inside_a_sentence_1234567890") is None


def test_watcher_saves_only_a_verified_key(tmp_path, monkeypatch) -> None:
    pool = NexusRouter(tmp_path / "keys.json", env={})
    messages: list[str] = []
    copies = iter([GROQ, None, None])

    def clipboard():
        return next(copies, None)

    monkeypatch.setattr(
        key_grabber, "probe_key", lambda provider, key, timeout=15.0: (True, None)
    )

    clock = FakeClock()
    result = watch_and_capture(
        pool,
        duration_seconds=0.06,
        clipboard=clipboard,
        notify=messages.append,
        open_portals=False,
        sleep=clock.sleep,
        clock=clock.time,
    )

    assert [key["provider"] for key in result["captured"]] == ["groq"]
    assert any("Captured & verified new Groq key!" in message for message in messages)
    keys = pool.list_keys()
    assert len(keys) == 1
    assert keys[0]["provider"] == "groq"
    assert GROQ not in str(keys)


def test_watcher_drops_a_key_the_provider_rejects(tmp_path, monkeypatch) -> None:
    pool = NexusRouter(tmp_path / "keys.json", env={})

    monkeypatch.setattr(
        key_grabber,
        "probe_key",
        lambda provider, key, timeout=15.0: (False, "Groq rejected the key."),
    )

    clock = FakeClock()
    result = watch_and_capture(
        pool,
        duration_seconds=0.04,
        clipboard=lambda: GROQ,
        notify=lambda message: None,
        open_portals=False,
        sleep=clock.sleep,
        clock=clock.time,
    )

    assert result["captured"] == []
    assert "Groq rejected the key." in result["errors"]
    assert pool.list_keys() == []


def test_watcher_does_not_add_the_same_key_twice(tmp_path, monkeypatch) -> None:
    pool = NexusRouter(tmp_path / "keys.json", env={})
    monkeypatch.setattr(
        key_grabber, "probe_key", lambda provider, key, timeout=15.0: (True, None)
    )

    clock = FakeClock()
    result = watch_and_capture(
        pool,
        duration_seconds=0.05,
        clipboard=lambda: GROQ,
        notify=lambda message: None,
        open_portals=False,
        sleep=clock.sleep,
        clock=clock.time,
    )

    assert len(result["captured"]) == 1
    assert len(pool.list_keys()) == 1


def test_open_portals_reports_each_page(tmp_path) -> None:
    pool = NexusRouter(tmp_path / "keys.json", env={})
    opened: list[str] = []

    clock = FakeClock()
    result = watch_and_capture(
        pool,
        duration_seconds=0.01,
        clipboard=lambda: None,
        notify=lambda message: None,
        opener=lambda url: opened.append(url) or True,
        sleep=clock.sleep,
        clock=clock.time,
    )

    assert len(result["portals"]) == 5
    assert "https://aistudio.google.com/apikey" in opened
    assert "https://openrouter.ai/keys" in opened
    assert all(portal["opened"] for portal in result["portals"])
