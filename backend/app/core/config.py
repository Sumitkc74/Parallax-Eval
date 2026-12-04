from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    PROJECT_NAME: str = "Parallax-Eval"
    VERSION: str = "0.1.0"
    API_V1_STR: str = "/api/v1"
    ENVIRONMENT: str = "development"
    LOG_LEVEL: str = "INFO"
    LOG_FORMAT: str = "text"  # "text" or "json"

    # Database
    # Default to local SQLite for fast setup/testing, or PostgreSQL when DATABASE_URL is set
    DATABASE_URL: str = "sqlite+aiosqlite:///./parallax_eval.db"

    # LLM Settings
    DEFAULT_TARGET_MODEL: str = "gpt-4o-mini"
    DEFAULT_JUDGE_MODEL: str = "gpt-4o-mini"
    OPENAI_API_KEY: str = ""
    OPENAI_BASE_URL: str = "https://api.openai.com/v1"
    GEMINI_API_KEY: str = ""
    AZURE_OPENAI_API_KEY: str = ""
    AZURE_OPENAI_ENDPOINT: str = ""
    AZURE_OPENAI_API_VERSION: str = "2024-02-15-preview"
    AZURE_OPENAI_DEPLOYMENT_NAME: str = ""
    USE_MOCK_LLM: bool = True  # True by default for safe local development & testing

    # Background Execution
    MAX_CONCURRENT_EVALS: int = 3
    LLM_TIMEOUT_SECONDS: float = 30.0
    LLM_MAX_RETRIES: int = 3

    # API access. Required in production-like environments; optional for
    # local development. Clients send it as the X-API-Key header.
    API_KEY: str = ""
    RATE_LIMIT_PER_MINUTE: int = 600
    EXPENSIVE_RATE_LIMIT_PER_MINUTE: int = 120

    # Exact hostnames allowed to resolve to private addresses for custom
    # OpenAI-compatible endpoints in production (for example an internal
    # vLLM host). Cloud metadata endpoints are never allowlisted.
    CUSTOM_LLM_ALLOWED_HOSTS: List[str] = []

    # CORS. Native mobile clients do not need CORS; browser deployments
    # should set this to their exact origin(s).
    CORS_ORIGINS: List[str] = [
        "http://localhost:3000",
        "http://127.0.0.1:3000",
        "http://localhost:8080",
        "http://127.0.0.1:8080",
    ]

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


settings = Settings()

