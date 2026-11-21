import pytest

from app.services.memory_store import MemoryStore, extract_facts


@pytest.fixture
def store(tmp_path) -> MemoryStore:
    return MemoryStore(tmp_path / "memory.db")


def test_remember_persists_and_dedupes(store) -> None:
    first = store.remember("Hilal runs True North Web.")
    again = store.remember("  hilal   RUNS True North Web.  ")

    assert first is not None
    assert again is not None
    assert first["id"] == again["id"]
    assert store.count() == 1
    assert store.all()[0]["fact"] == "hilal RUNS True North Web."


def test_search_returns_only_the_matching_fact(store) -> None:
    store.remember("Owns True North Web, a website business.")
    store.remember("Prefers concise answers.")

    results = store.search("what is my website business called?")

    assert results
    assert "True North Web" in results[0]["fact"]


def test_search_returns_nothing_without_shared_words(store) -> None:
    store.remember("Prefers concise answers.")
    store.remember("Works from Toronto.")

    assert store.search("a question with no shared words? zzz") == []


def test_search_never_pads_with_unrelated_facts(store) -> None:
    store.remember("Hilal runs True North Web, a website business for local companies.")
    store.remember("Nexus should prefer free and open-source tools.")

    assert store.search("what is the capital of France") == []


def test_search_ranks_higher_overlap_first(store) -> None:
    store.remember("Prefers website work to phone calls.")
    store.remember("Runs a website business called True North Web.")

    results = store.search("website business True North")

    assert "True North Web" in results[0]["fact"]


def test_forget_removes_a_fact(store) -> None:
    memory = store.remember("Likes dark mode.")
    assert memory is not None

    assert store.forget(memory["id"]) is True
    assert store.count() == 0
    assert store.forget(memory["id"]) is False


def test_extract_facts_strips_markers_and_limits_count() -> None:
    reply = (
        "Noted.\n\n"
        "[[remember: Runs True North Web.]]\n"
        "[[remember: Prefers morning calls.]]\n"
        "[[remember: Uses CAD pricing.]]\n"
        "[[remember: Has a small team.]]"
    )

    cleaned, facts = extract_facts(reply, limit=3)

    assert cleaned == "Noted."
    assert "remember" not in cleaned
    assert facts == [
        "Runs True North Web.",
        "Prefers morning calls.",
        "Uses CAD pricing.",
    ]


def test_extract_facts_ignores_an_empty_marker() -> None:
    cleaned, facts = extract_facts("Hi[[remember:    ]]")

    assert facts == []
    assert "remember" not in cleaned
