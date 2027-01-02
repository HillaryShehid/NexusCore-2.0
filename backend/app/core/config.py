from pathlib import Path

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SECRET_KEY_PATH = str(BACKEND_ROOT / "data" / "secret_key")
DEFAULT_GATEWAY_URL = "http://127.0.0.1:20128/v1"
DEFAULT_ALLOWED_ORIGINS = (
    "http://localhost:3000,"
    "http://127.0.0.1:3000,"
    "http://localhost:5173,"
    "http://127.0.0.1:5173"
)


class Settings(BaseSettings):
    api_title: str = "NexusCore API"

    # Local SQLite database. Holds accounts, chats and encrypted key pools when
    # the Turso variables are absent.
    database_path: str = str(BACKEND_ROOT / "data" / "nexuscore.db")

    # Remote libSQL. Both must be set together to use Turso; otherwise the
    # local file above is used. The driver needs a libsql:// URL.
    turso_database_url: str = Field(
        default="", validation_alias="TURSO_DATABASE_URL"
    )
    turso_auth_token: str = Field(default="", validation_alias="TURSO_AUTH_TOKEN")

    # Legacy single-person provider keys. Imported once into the database.
    keys_path: str = str(BACKEND_ROOT / "keys.json")

    # Legacy per-person encrypted key files. Imported once into the database;
    # new keys are never written here.
    keys_dir: str = str(BACKEND_ROOT / "data" / "keys")

    # Public catalog shared by every pool. It contains model metadata only.
    catalog_path: str = str(BACKEND_ROOT / "free_catalog.json")

    # Optional. Derives the provider-key encryption key. When unset, a strong
    # value is generated once and stored in the database or secret_key_path.
    # Never committed.
    secret_key: str = Field(default="", validation_alias="NEXUS_SECRET_KEY")

    # Where a generated secret is kept when NEXUS_SECRET_KEY is unset and Turso
    # is not configured. Never commit this file.
    secret_key_path: str = Field(
        default=DEFAULT_SECRET_KEY_PATH,
        validation_alias="NEXUSCORE_SECRET_KEY_PATH",
    )

    # Hosted installs require a session; local installs use the local owner.
    # A known hosting variable or a public origin also turns it on.
    auth_required: bool = Field(default=False, validation_alias="NEXUS_AUTH_REQUIRED")

    # Optional. When set, the first hosted account must enter it. When unset,
    # the first account is created without a code, so a bare deploy works.
    setup_token: str = Field(default="", validation_alias="NEXUS_SETUP_TOKEN")

    # Force Secure cookies when a TLS proxy does not send X-Forwarded-Proto.
    auth_cookie_secure: bool = Field(
        default=False, validation_alias="NEXUS_AUTH_COOKIE_SECURE"
    )

    # Public backend origin used for OAuth callbacks. When empty, the request
    # origin is used. Set this if the hosting proxy origin differs.
    public_backend_url: str = Field(
        default="", validation_alias="NEXUS_PUBLIC_BACKEND_URL"
    )

    # Public web origin that OAuth returns to. The callback always lands on
    # this origin's root so static hosts serve index.html; the app then routes
    # to /router and reads the Link all query params. Set NEXUS_PUBLIC_WEB_URL
    # if the web app is hosted on a different origin.
    public_web_url: str = Field(
        default="https://nexuscore-2-0.hilalinventions.workers.dev",
        validation_alias="NEXUS_PUBLIC_WEB_URL",
    )

    # Web Push. All three are needed; without them phone ringing is off.
    vapid_public_key: str = Field(default="", validation_alias="VAPID_PUBLIC_KEY")
    vapid_private_key: str = Field(default="", validation_alias="VAPID_PRIVATE_KEY")
    vapid_subject: str = Field(default="", validation_alias="VAPID_SUBJECT")

    # Shared secret for the external scheduler (Cloudflare Worker cron).
    # When blank, only a signed-in owner can trigger a pass.
    nexus_cron_secret: str = Field(default="", validation_alias="NEXUS_CRON_SECRET")

    # Google sign-in. Both come from the Google Cloud OAuth client. When
    # either is empty, the Google routes answer 503 and email sign-in stays.
    google_client_id: str = Field(default="", validation_alias="GOOGLE_CLIENT_ID")
    google_client_secret: str = Field(
        default="", validation_alias="GOOGLE_CLIENT_SECRET"
    )

    # Cloudflare and GitHub connections. These read from .env as well as the
    # process environment. A local gitignored secret file is also accepted.
    cloudflare_api_token: str = Field(
        default="", validation_alias="CLOUDFLARE_API_TOKEN"
    )
    cloudflare_account_id: str = Field(
        default="", validation_alias="CLOUDFLARE_ACCOUNT_ID"
    )
    github_token: str = Field(default="", validation_alias="GITHUB_TOKEN")
    github_repo: str = Field(
        default="HillaryShehid/NexusCore-2.0", validation_alias="GITHUB_REPO"
    )

    @field_validator("auth_required", "auth_cookie_secure", mode="before")
    @classmethod
    def _blank_flag_is_off(cls, value: object) -> object:
        """An empty dashboard value means unset, not invalid."""
        if isinstance(value, str) and not value.strip():
            return False
        return value

    @field_validator("secret_key_path", mode="before")
    @classmethod
    def _blank_path_is_default(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return DEFAULT_SECRET_KEY_PATH
        return value

    model_config = SettingsConfigDict(
        env_prefix="NEXUSCORE_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


class GatewaySettings(BaseSettings):
    """NexusRoute gateway configuration.

    NexusRoute's own variable names are canonical so a single .env can serve both
    NexusCore and the NexusRoute project. The earlier NEXUSCORE_LLM_* names keep
    working as a fallback so existing local configs do not break.
    """

    base_url: str = Field(
        default=DEFAULT_GATEWAY_URL,
        validation_alias=AliasChoices("OMNIROUTE_BASE_URL", "NEXUSCORE_LLM_BASE_URL"),
    )
    api_key: str = Field(
        default="",
        validation_alias=AliasChoices("OMNIROUTE_API_KEY", "NEXUSCORE_LLM_API_KEY"),
    )
    model: str = Field(
        default="auto",
        validation_alias=AliasChoices("NEXUS_OMNIROUTE_MODEL", "NEXUSCORE_LLM_MODEL"),
    )
    timeout_seconds: float = Field(
        default=30.0,
        validation_alias=AliasChoices(
            "NEXUS_MODEL_TIMEOUT_SECONDS", "NEXUSCORE_LLM_TIMEOUT_SECONDS"
        ),
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


class WebToolsSettings(BaseSettings):
    """Optional web-tool keys. Both may be empty; DuckDuckGo still works."""

    tavily_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("TAVILY_API_KEY", "NEXUSCORE_TAVILY_API_KEY"),
    )
    jina_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("JINA_API_KEY", "NEXUSCORE_JINA_API_KEY"),
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


class CorsSettings(BaseSettings):
    """Browser origins allowed to call the API from another host."""

    allowed_origins: str = Field(
        default=DEFAULT_ALLOWED_ORIGINS,
        validation_alias="NEXUS_ALLOWED_ORIGINS",
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


def load_web_tools_settings(env_file: str | None = ".env") -> WebToolsSettings:
    """Read optional Tavily and Jina keys fresh so a restart picks them up."""
    return WebToolsSettings(_env_file=env_file)


def load_allowed_origins(env_file: str | None = ".env") -> list[str]:
    """Parse NEXUS_ALLOWED_ORIGINS as a comma-separated list of origins.

    Browsers send an Origin without a trailing slash, so remove one if it was
    typed. An unset or empty variable keeps the local development origins.
    """
    raw = CorsSettings(_env_file=env_file).allowed_origins
    origins = [value.strip().rstrip("/") for value in raw.split(",") if value.strip()]
    if origins:
        return validate_allowed_origins(origins)
    return [value for value in DEFAULT_ALLOWED_ORIGINS.split(",") if value]


def validate_allowed_origins(origins: list[str]) -> list[str]:
    """Allow only exact http(s) origins. Never a wildcard with credentials."""
    clean: list[str] = []
    for value in origins:
        origin = str(value or "").strip().rstrip("/")
        if not origin:
            continue
        if "*" in origin:
            raise ValueError(
                "NEXUS_ALLOWED_ORIGINS must list exact origins, for example "
                "https://nexuscore-2-0.hilalinventions.workers.dev. Wildcards are not allowed."
            )
        if not (origin.startswith("https://") or origin.startswith("http://")) or " " in origin:
            raise ValueError(f"Allowed origin must be an http(s) origin: {origin!r}")
        if origin not in clean:
            clean.append(origin)
    return clean


settings = Settings()


def load_gateway_settings(env_file: str | None = ".env") -> GatewaySettings:
    """Read gateway configuration fresh so a changed .env takes effect on restart.

    Tests pass env_file=None so a developer's local .env cannot change results.
    """
    return GatewaySettings(_env_file=env_file)
