from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    api_title: str = "NexusCore API"

    # SQLite database used for conversation persistence.
    database_path: str = str(BACKEND_ROOT / "data" / "nexuscore.db")

    # OmniRoute is the model gateway. It exposes an OpenAI-compatible endpoint,
    # so any other OpenAI-compatible provider works by changing these values.
    # An empty or placeholder key keeps Nexus in its labelled mock mode.
    llm_base_url: str = "http://127.0.0.1:20128/v1"
    llm_api_key: str = ""
    llm_model: str = "auto"
    llm_timeout_seconds: float = 30.0

    model_config = SettingsConfigDict(
        env_prefix="NEXUSCORE_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
