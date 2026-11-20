from app.core.config import DEFAULT_GATEWAY_URL, load_gateway_settings

GATEWAY_VARS = (
    "OMNIROUTE_BASE_URL",
    "OMNIROUTE_API_KEY",
    "NEXUS_OMNIROUTE_MODEL",
    "NEXUS_MODEL_TIMEOUT_SECONDS",
    "NEXUSCORE_LLM_BASE_URL",
    "NEXUSCORE_LLM_API_KEY",
    "NEXUSCORE_LLM_MODEL",
    "NEXUSCORE_LLM_TIMEOUT_SECONDS",
)


def clear_gateway_vars(monkeypatch) -> None:
    for name in GATEWAY_VARS:
        monkeypatch.delenv(name, raising=False)


def test_defaults_target_omniroute(monkeypatch) -> None:
    clear_gateway_vars(monkeypatch)

    config = load_gateway_settings(env_file=None)

    assert config.base_url == DEFAULT_GATEWAY_URL
    assert config.model == "auto"
    assert config.api_key == ""
    assert config.timeout_seconds == 30.0


def test_omniroute_variable_names_are_read(monkeypatch) -> None:
    clear_gateway_vars(monkeypatch)
    monkeypatch.setenv("OMNIROUTE_BASE_URL", "http://127.0.0.1:9999/v1")
    monkeypatch.setenv("OMNIROUTE_API_KEY", "sk_omniroute")
    monkeypatch.setenv("NEXUS_OMNIROUTE_MODEL", "auto")
    monkeypatch.setenv("NEXUS_MODEL_TIMEOUT_SECONDS", "12")

    config = load_gateway_settings(env_file=None)

    assert config.base_url == "http://127.0.0.1:9999/v1"
    assert config.api_key == "sk_omniroute"
    assert config.model == "auto"
    assert config.timeout_seconds == 12.0


def test_omniroute_names_win_over_legacy_names(monkeypatch) -> None:
    clear_gateway_vars(monkeypatch)
    monkeypatch.setenv("OMNIROUTE_BASE_URL", "http://omniroute.local/v1")
    monkeypatch.setenv("NEXUSCORE_LLM_BASE_URL", "http://legacy.local/v1")

    assert load_gateway_settings(env_file=None).base_url == "http://omniroute.local/v1"


def test_legacy_names_still_work_as_a_fallback(monkeypatch) -> None:
    clear_gateway_vars(monkeypatch)
    monkeypatch.setenv("NEXUSCORE_LLM_BASE_URL", "http://legacy.local/v1")
    monkeypatch.setenv("NEXUSCORE_LLM_API_KEY", "legacy-key")
    monkeypatch.setenv("NEXUSCORE_LLM_MODEL", "legacy-model")

    config = load_gateway_settings(env_file=None)

    assert config.base_url == "http://legacy.local/v1"
    assert config.api_key == "legacy-key"
    assert config.model == "legacy-model"
