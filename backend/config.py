"""PERJURY backend configuration.

Settings are read from ``backend/.env`` (optional) and process environment
variables. API keys default to ``""`` so offline unit tests can import this
module without any secrets present.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Literal, NamedTuple

from pydantic import field_validator
from pydantic_settings import (
    BaseSettings,
    DotEnvSettingsSource,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
)

BACKEND_DIR = Path(__file__).resolve().parent
ENV_FILE = BACKEND_DIR / ".env"
ROOT_ENV_FILE = BACKEND_DIR.parent / ".env"

# ---------------------------------------------------------------------------
# Provider base URLs
# ---------------------------------------------------------------------------
GROQ_BASE_URL = "https://api.groq.com/openai/v1"
OPENROUTER_BASE_URL = "https://openrouter.ai/api/v1"
JINA_READER_PREFIX = "https://r.jina.ai/"
WIKIPEDIA_API_URL = "https://en.wikipedia.org/w/api.php"

OPENROUTER_HEADERS: dict[str, str] = {
    "HTTP-Referer": "https://perjury.app",
    "X-Title": "PERJURY",
}


# ---------------------------------------------------------------------------
# Model roster
# ---------------------------------------------------------------------------
class ModelSpec(NamedTuple):
    provider: Literal["groq", "openrouter"]
    model_id: str
    model_family: str
    supports_reasoning_effort: bool


ROLE_MODELS: dict[str, tuple[ModelSpec, ...]] = {
    "lawyer": (
        ModelSpec("groq", "openai/gpt-oss-120b", "OpenAI GPT-OSS", True),
        ModelSpec("groq", "qwen/qwen3.8-27b", "Alibaba Qwen", True),
        ModelSpec("groq", "openai/gpt-oss-20b", "OpenAI GPT-OSS", True),
    ),
    "prosecution_lawyer": (
        ModelSpec("groq", "openai/gpt-oss-120b", "OpenAI GPT-OSS", True),
        ModelSpec("groq", "openai/gpt-oss-20b", "OpenAI GPT-OSS", True),
        ModelSpec("openrouter", "google/gemma-4-26b-a4b-it:free", "Google Gemma", False),
    ),
    "defence_lawyer": (
        ModelSpec("groq", "qwen/qwen3.8-27b", "Alibaba Qwen", True),
        ModelSpec("groq", "openai/gpt-oss-20b", "OpenAI GPT-OSS", True),
        ModelSpec("openrouter", "google/gemma-4-26b-a4b-it:free", "Google Gemma", False),
    ),
    "bailiff": (
        ModelSpec("groq", "openai/gpt-oss-20b", "OpenAI GPT-OSS", True),
        ModelSpec("groq", "qwen/qwen3.8-27b", "Alibaba Qwen", True),
        ModelSpec("groq", "openai/gpt-oss-120b", "OpenAI GPT-OSS", True),
    ),
    "juror_1": (
        ModelSpec("groq", "openai/gpt-oss-120b", "OpenAI GPT-OSS", True),
        ModelSpec("groq", "openai/gpt-oss-20b", "OpenAI GPT-OSS", True),
    ),
    "juror_2": (
        ModelSpec("groq", "qwen/qwen3.8-27b", "Alibaba Qwen", True),
        ModelSpec("groq", "openai/gpt-oss-20b", "OpenAI GPT-OSS", True),
        ModelSpec("openrouter", "openrouter/free", "OpenRouter Free", False),
    ),
    "juror_3": (
        ModelSpec("openrouter", "google/gemma-4-26b-a4b-it:free", "Google Gemma", False),
        ModelSpec("openrouter", "google/gemma-4-31b-it:free", "Google Gemma", False),
        ModelSpec("openrouter", "openrouter/free", "OpenRouter Free", False),
        ModelSpec("groq", "openai/gpt-oss-20b", "OpenAI GPT-OSS", True),
    ),
    "baseline": (
        ModelSpec("groq", "openai/gpt-oss-120b", "OpenAI GPT-OSS", True),
        ModelSpec("groq", "qwen/qwen3.8-27b", "Alibaba Qwen", True),
    ),
}

# ---------------------------------------------------------------------------
# Tuning constants
# ---------------------------------------------------------------------------
LLM_TIMEOUT_SECONDS = 20.0
FETCH_TIMEOUT_SECONDS = 6.0
JINA_TIMEOUT_SECONDS = 5.0
SEARCH_TIMEOUT_SECONDS = 8.0
MAX_DISCOVERY_SOURCES = 6
MAX_SOURCE_TEXT_CHARS = 25000  # kept in RAM for rapidfuzz + ±500-char slicing
LAWYER_PROMPT_CHARS_PER_SOURCE = 1300  # keeps concurrent prompts well below Groq 8K TPM
MAX_LAWYER_PROMPT_SOURCES = 5  # max ok sources formatted into lawyer prompt
FUZZY_MATCH_THRESHOLD = 82.0
CONTEXT_WINDOW_RADIUS = 500

# Thresholds used by discovery
MIN_RAW_CONTENT_CHARS = 600  # Tavily raw_content long enough to skip fetching
MIN_EXTRACTED_CHARS = 300  # below this, try the Jina reader fallback

# ---------------------------------------------------------------------------
# Credibility penalties (applied by the Bailiff in Phase 2)
# ---------------------------------------------------------------------------
PENALTY_FABRICATED = -25
PENALTY_CONTEXT_AMPUTATION = -20
PENALTY_OVERREACH = -10
PENALTY_UNREACHABLE = 0

CREDIBILITY_PENALTIES: dict[str, int] = {
    "FABRICATED": PENALTY_FABRICATED,
    "CONTEXT_AMPUTATION": PENALTY_CONTEXT_AMPUTATION,
    "OVERREACH": PENALTY_OVERREACH,
    "UNREACHABLE": PENALTY_UNREACHABLE,
}


# ---------------------------------------------------------------------------
# CORS defaults
# ---------------------------------------------------------------------------
DEFAULT_ALLOWED_ORIGINS = "https://perjury-nu.vercel.app,http://localhost:5173,http://127.0.0.1:5173"
DEFAULT_ALLOWED_ORIGIN_REGEX = r"^https://.*\.vercel\.app$"


# ---------------------------------------------------------------------------
# Runtime settings
# ---------------------------------------------------------------------------
class _NonEmptyDotEnvSource(DotEnvSettingsSource):
    """DotEnv source that ignores blank `KEY=` lines so fallback .env files work."""

    def __call__(self) -> dict[str, Any]:
        raw = super().__call__()
        return {
            k: v
            for k, v in raw.items()
            if v is not None and str(v).strip().strip("\"'").strip() != ""
        }


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(ROOT_ENV_FILE), str(ENV_FILE)),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    groq_api_key: str = ""
    openrouter_api_key: str = ""
    tavily_api_key: str = ""
    allowed_origins: str = DEFAULT_ALLOWED_ORIGINS
    allowed_origin_regex: str = DEFAULT_ALLOWED_ORIGIN_REGEX
    log_level: str = "INFO"

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        # Respect Settings(_env_file=None) in offline unit tests.
        if getattr(dotenv_settings, "env_file", None) is None:
            return (init_settings, env_settings, file_secret_settings)
        return (
            init_settings,
            env_settings,
            _NonEmptyDotEnvSource(settings_cls, env_file=ENV_FILE, env_file_encoding="utf-8"),
            _NonEmptyDotEnvSource(settings_cls, env_file=ROOT_ENV_FILE, env_file_encoding="utf-8"),
            file_secret_settings,
        )

    @field_validator("groq_api_key", "openrouter_api_key", "tavily_api_key", mode="before")
    @classmethod
    def _clean_api_key(cls, value: object) -> str:
        if value is None:
            return ""
        cleaned = str(value).strip().strip("\"'").strip()
        if cleaned.lower().startswith("your_") and cleaned.lower().endswith("_here"):
            return ""
        return cleaned

    @property
    def allowed_origins_list(self) -> list[str]:
        cleaned: list[str] = []
        for raw in self.allowed_origins.split(","):
            origin = raw.strip().rstrip("/")
            if origin and origin not in cleaned:
                cleaned.append(origin)
        return cleaned

    @property
    def effective_origin_regex(self) -> str | None:
        cleaned = self.allowed_origin_regex.strip().strip("\"'").strip()
        if cleaned:
            cleaned = cleaned.replace("\\\\.", "\\.")
        return cleaned or None

    def api_key_for(self, provider: str) -> str:
        if provider == "groq":
            return self.groq_api_key.strip()
        if provider == "openrouter":
            return self.openrouter_api_key.strip()
        raise ValueError(f"Unknown provider: {provider!r}")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
