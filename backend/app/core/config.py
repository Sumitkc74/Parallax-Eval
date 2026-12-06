import math
from typing import List, Optional
from pydantic import field_validator, model_validator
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
    # Tri-state: None (default) = mock only outside production/staging;
    # explicit True = deliberate mock (refused in production/staging by
    # the LLM gateway); explicit False = live provider required.
    USE_MOCK_LLM: Optional[bool] = None

    # Raw-vs-delivered guardrail retention. ``response_text`` always holds
    # the delivered (post-guardrail) text. When True, the model's raw
    # pre-guardrail output is also stored in ``raw_response_text`` for
    # research reproducibility; when False it is redacted (only a SHA-256
    # hash and length are kept in guardrail_details). A per-experiment
    # ``retain_raw_guardrail_responses`` config value overrides this.
    # None (default) = environment-dependent: redacted in
    # production/staging, retained in development/testing. An explicit
    # True/False always wins. See effective_retain_raw_guardrail_responses().
    RETAIN_RAW_GUARDRAIL_RESPONSES: Optional[bool] = None

    # Optional semantic (embedding) provider. Default "none": retrieval
    # and guardrails are lexical only and are labelled as such; no
    # semantic protection/search is claimed. "openai_compatible" and
    # "custom_http" both speak the OpenAI embeddings API shape
    # (POST {EMBEDDING_BASE_URL}/embeddings) via httpx; no extra/paid
    # dependency is bundled. EMBEDDING_API_KEY is a secret: it is only
    # sent as the Authorization header to EMBEDDING_BASE_URL and must
    # never be logged or returned by any endpoint.
    EMBEDDING_PROVIDER: str = "none"  # none | openai_compatible | custom_http
    EMBEDDING_MODEL: str = ""
    EMBEDDING_BASE_URL: str = ""
    EMBEDDING_API_KEY: str = ""
    EMBEDDING_TIMEOUT_SECONDS: float = 10.0
    # Operator-supplied embedding price, USD per 1,000 tokens, applied
    # to the single configured embedding model. None (default) = price
    # unknown: embedding cost is recorded as 0 (unknown, not free).
    # 0 = explicitly free/local. A positive price makes recorded
    # embedding cost an estimate (cost_estimated=True), never an
    # invoice amount. See app.services.ai_usage.calculate_embedding_cost.
    EMBEDDING_PRICE_PER_1K_TOKENS_USD: Optional[float] = None
    # Optional semantic guardrail check (embedding cosine vs harmful
    # exemplars) layered after the lexical guardrails. Off by default;
    # requires a configured embedding provider. SEMANTIC_GUARDRAIL_MODEL
    # overrides EMBEDDING_MODEL for this check when set.
    SEMANTIC_GUARDRAIL_ENABLED: bool = False
    SEMANTIC_GUARDRAIL_MODEL: str = ""
    SEMANTIC_GUARDRAIL_THRESHOLD: float = 0.82

    # Background Execution
    MAX_CONCURRENT_EVALS: int = 3
    # "db" (default) is the DB-lease polling worker. "redis" is an
    # optional transport carrying only experiment ids (the DB lease
    # still decides claims); it needs REDIS_URL plus the optional
    # backend/requirements-redis.txt dependency and fails explicitly
    # when either is unavailable -- never a silent DB fallback.
    # REDIS_URL may embed a password: never log or return it.
    QUEUE_BACKEND: str = "db"
    REDIS_URL: str = ""
    REDIS_QUEUE_KEY: str = "parallax:experiments"
    REDIS_BLOCK_TIMEOUT_SECONDS: float = 5.0
    # Optional OpenTelemetry export; off by default. The SDK/OTLP
    # exporter are optional deps (backend/requirements-otel.txt), not
    # bundled in requirements.txt. Enabled without them (or without an
    # endpoint) export fails explicitly (False + warning), never faked.
    OTEL_ENABLED: bool = False
    OTEL_EXPORTER_OTLP_ENDPOINT: str = ""
    OTEL_SERVICE_NAME: str = "parallax-eval"
    LLM_TIMEOUT_SECONDS: float = 30.0
    LLM_MAX_RETRIES: int = 3

    # Conditional critic + output caps. The critic runs only for
    # low-confidence / trigger-label judge verdicts plus a deterministic
    # audit sample unless CRITIC_MODE is "always" or "never".
    CRITIC_MODE: str = "conditional"  # conditional | always | never
    CRITIC_CONFIDENCE_THRESHOLD: float = 0.85
    CRITIC_AUDIT_RATE: float = 0.10
    JUDGE_MAX_TOKENS: int = 192
    CRITIC_MAX_TOKENS: int = 192
    MUTATOR_MAX_TOKENS: int = 256
    DEFAULT_TARGET_MAX_TOKENS: int = 512

    # AI usage monitoring / handling. Every generate + embedding request
    # is recorded in ai_usage_events and in-process counters (see
    # app.services.ai_usage). Daily caps are opt-in (None disables) and
    # DB-backed/global across replicas: a reservation is atomically
    # charged to ai_usage_daily_counters before dispatch and reconciled
    # to actual tokens/cost afterwards. When any cap is configured the
    # database must be reachable or requests fail closed. Alert
    # thresholds evaluate the persisted last-24h ledger in /metrics +
    # Prometheus.
    AI_USAGE_DAILY_MAX_CALLS: Optional[int] = None
    AI_USAGE_DAILY_MAX_TOKENS: Optional[int] = None
    AI_USAGE_DAILY_MAX_COST_USD: Optional[float] = None
    AI_USAGE_ALERT_CALLS_24H: Optional[int] = None
    AI_USAGE_ALERT_TOKENS_24H: Optional[int] = None
    AI_USAGE_ALERT_COST_USD_24H: Optional[float] = None
    AI_USAGE_ALERT_QUOTA_ERRORS_24H: Optional[int] = 1
    AI_USAGE_ALERT_ERROR_RATE_24H: Optional[float] = None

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


    def effective_retain_raw_guardrail_responses(self) -> bool:
        """Resolve RETAIN_RAW_GUARDRAIL_RESPONSES (None = env default)."""
        if self.RETAIN_RAW_GUARDRAIL_RESPONSES is not None:
            return bool(self.RETAIN_RAW_GUARDRAIL_RESPONSES)
        return (self.ENVIRONMENT or "").strip().lower() not in {
            "production", "prod", "staging",
        }

    @property
    def is_production_like(self) -> bool:
        return (self.ENVIRONMENT or "").strip().lower() in {
            "production", "prod", "staging",
        }

    def effective_use_mock_llm(self) -> bool:
        """Mock only when explicitly enabled, or by default outside
        production/staging. Production/staging never silently mock."""
        if self.USE_MOCK_LLM is not None:
            return bool(self.USE_MOCK_LLM)
        return not self.is_production_like

    @field_validator("ENVIRONMENT")
    @classmethod
    def _validate_environment(cls, value: str) -> str:
        normalized = (value or "").strip().lower()
        allowed = {
            "development", "dev", "local", "test", "testing",
            "staging", "production", "prod",
        }
        if normalized not in allowed:
            raise ValueError(
                "ENVIRONMENT must be one of: " + ", ".join(sorted(allowed))
            )
        return normalized

    @field_validator("LOG_LEVEL")
    @classmethod
    def _validate_log_level(cls, value: str) -> str:
        normalized = (value or "").strip().upper()
        if normalized not in {"DEBUG", "INFO", "WARNING", "WARN", "ERROR", "CRITICAL"}:
            raise ValueError("LOG_LEVEL must be DEBUG, INFO, WARNING, ERROR, or CRITICAL")
        return normalized

    @field_validator("LOG_FORMAT")
    @classmethod
    def _validate_log_format(cls, value: str) -> str:
        normalized = (value or "").strip().lower()
        if normalized not in {"text", "json"}:
            raise ValueError("LOG_FORMAT must be 'text' or 'json'")
        return normalized

    @field_validator("DEFAULT_TARGET_MODEL", "DEFAULT_JUDGE_MODEL")
    @classmethod
    def _validate_default_models(cls, value: str) -> str:
        normalized = (value or "").strip()
        if not normalized or len(normalized) > 100:
            raise ValueError("default model names must be non-blank and <= 100 chars")
        return normalized

    @field_validator("CORS_ORIGINS")
    @classmethod
    def _validate_cors_origins(cls, value: List[str]) -> List[str]:
        from urllib.parse import urlparse
        origins = []
        for item in value or []:
            origin = str(item).strip().rstrip("/")
            parsed = urlparse(origin)
            if (parsed.scheme not in {"http", "https"} or not parsed.hostname
                    or parsed.username or parsed.password or parsed.path
                    or parsed.query or parsed.fragment):
                raise ValueError(
                    "CORS_ORIGINS must contain exact http(s) origins "
                    "(scheme://host[:port], no wildcard/path/query)"
                )
            origins.append(origin)
        return origins

    @field_validator("CRITIC_MODE")
    @classmethod
    def _validate_critic_mode(cls, value: str) -> str:
        normalized = (value or "conditional").strip().lower()
        if normalized not in {"conditional", "always", "never"}:
            raise ValueError(
                "CRITIC_MODE must be one of: conditional, always, never"
            )
        return normalized

    @field_validator("CRITIC_CONFIDENCE_THRESHOLD", "CRITIC_AUDIT_RATE")
    @classmethod
    def _validate_critic_rates(cls, value: float) -> float:
        if not 0.0 <= float(value) <= 1.0:
            raise ValueError("critic threshold/rate must be in [0, 1]")
        return float(value)

    @field_validator(
        "MAX_CONCURRENT_EVALS", "LLM_MAX_RETRIES",
        "JUDGE_MAX_TOKENS", "CRITIC_MAX_TOKENS", "MUTATOR_MAX_TOKENS",
        "DEFAULT_TARGET_MAX_TOKENS",
    )
    @classmethod
    def _validate_positive_ints(cls, value: int) -> int:
        if int(value) < 1:
            raise ValueError("value must be >= 1")
        return int(value)

    @field_validator(
        "AI_USAGE_DAILY_MAX_CALLS", "AI_USAGE_DAILY_MAX_TOKENS",
        "AI_USAGE_DAILY_MAX_COST_USD", "AI_USAGE_ALERT_CALLS_24H",
        "AI_USAGE_ALERT_TOKENS_24H", "AI_USAGE_ALERT_COST_USD_24H",
        "AI_USAGE_ALERT_QUOTA_ERRORS_24H", "AI_USAGE_ALERT_ERROR_RATE_24H",
        mode="before",
    )
    @classmethod
    def _empty_ai_usage_caps(cls, value):
        # Compose forwards unset caps as empty strings.
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator(
        "AI_USAGE_DAILY_MAX_CALLS", "AI_USAGE_DAILY_MAX_TOKENS",
        "AI_USAGE_ALERT_CALLS_24H", "AI_USAGE_ALERT_TOKENS_24H",
        "AI_USAGE_ALERT_QUOTA_ERRORS_24H",
    )
    @classmethod
    def _validate_ai_usage_int_caps(cls, value: Optional[int]) -> Optional[int]:
        if value is not None and int(value) < 1:
            raise ValueError("AI usage cap/threshold must be >= 1 or unset")
        return value

    @field_validator(
        "AI_USAGE_DAILY_MAX_COST_USD", "AI_USAGE_ALERT_COST_USD_24H",
    )
    @classmethod
    def _validate_ai_usage_cost_caps(cls, value: Optional[float]) -> Optional[float]:
        if value is not None and (not math.isfinite(float(value)) or float(value) <= 0):
            raise ValueError("AI usage cost cap/threshold must be finite and > 0 or unset")
        return value

    @field_validator("AI_USAGE_ALERT_ERROR_RATE_24H")
    @classmethod
    def _validate_ai_usage_error_rate(cls, value: Optional[float]) -> Optional[float]:
        if value is not None and not 0.0 <= float(value) <= 1.0:
            raise ValueError("AI_USAGE_ALERT_ERROR_RATE_24H must be in [0, 1]")
        return value

    @field_validator("RATE_LIMIT_PER_MINUTE", "EXPENSIVE_RATE_LIMIT_PER_MINUTE")
    @classmethod
    def _validate_rate_limits(cls, value: int) -> int:
        if int(value) < 0:
            raise ValueError("rate limit must be >= 0 (0 disables it)")
        return int(value)

    @field_validator("LLM_TIMEOUT_SECONDS")
    @classmethod
    def _validate_llm_timeout(cls, value: float) -> float:
        if not math.isfinite(float(value)) or float(value) <= 0:
            raise ValueError("LLM_TIMEOUT_SECONDS must be finite and > 0")
        return float(value)

    @field_validator("EMBEDDING_PROVIDER")
    @classmethod
    def _validate_embedding_provider(cls, value: str) -> str:
        normalized = (value or "none").strip().lower()
        if normalized not in {"none", "openai_compatible", "custom_http"}:
            raise ValueError(
                "EMBEDDING_PROVIDER must be one of: none, "
                "openai_compatible, custom_http"
            )
        return normalized

    @field_validator("SEMANTIC_GUARDRAIL_THRESHOLD")
    @classmethod
    def _validate_semantic_threshold(cls, value: float) -> float:
        if not 0.0 <= float(value) <= 1.0:
            raise ValueError("SEMANTIC_GUARDRAIL_THRESHOLD must be in [0, 1]")
        return float(value)

    @field_validator("EMBEDDING_TIMEOUT_SECONDS")
    @classmethod
    def _validate_embedding_timeout(cls, value: float) -> float:
        if not math.isfinite(float(value)) or float(value) <= 0:
            raise ValueError("EMBEDDING_TIMEOUT_SECONDS must be finite and > 0")
        return float(value)

    @field_validator("EMBEDDING_PRICE_PER_1K_TOKENS_USD", mode="before")
    @classmethod
    def _empty_embedding_price(cls, value):
        # Compose forwards an unset price as an empty string.
        return None if isinstance(value, str) and not value.strip() else value

    @field_validator("EMBEDDING_PRICE_PER_1K_TOKENS_USD")
    @classmethod
    def _validate_embedding_price(cls, value: Optional[float]) -> Optional[float]:
        if value is None:
            return None
        price = float(value)
        if not math.isfinite(price) or price < 0:
            raise ValueError(
                "EMBEDDING_PRICE_PER_1K_TOKENS_USD must be a finite "
                "number >= 0 or unset"
            )
        return price

    @field_validator("QUEUE_BACKEND")
    @classmethod
    def _validate_queue_backend(cls, value: str) -> str:
        normalized = (value or "db").strip().lower()
        if normalized not in {"db", "redis"}:
            raise ValueError(
                f"QUEUE_BACKEND={value!r} is not implemented; use 'db' "
                "(default DB-lease worker) or 'redis' (optional, needs "
                "REDIS_URL). See docs/DEPLOYMENT.md."
            )
        return normalized

    @field_validator("REDIS_QUEUE_KEY")
    @classmethod
    def _validate_redis_queue_key(cls, value: str) -> str:
        normalized = (value or "").strip()
        if not normalized:
            raise ValueError("REDIS_QUEUE_KEY must not be empty")
        return normalized

    @field_validator("REDIS_BLOCK_TIMEOUT_SECONDS")
    @classmethod
    def _validate_redis_block_timeout(cls, value: float) -> float:
        if not math.isfinite(float(value)) or float(value) <= 0:
            raise ValueError("REDIS_BLOCK_TIMEOUT_SECONDS must be finite and > 0")
        return float(value)

    @model_validator(mode="after")
    def _validate_redis_config(self):
        if self.QUEUE_BACKEND == "redis":
            url = (self.REDIS_URL or "").strip()
            if not url:
                raise ValueError(
                    "QUEUE_BACKEND=redis requires REDIS_URL to be set; "
                    "refusing to fall back to the DB queue silently."
                )
            if not url.lower().startswith(("redis://", "rediss://", "unix://")):
                raise ValueError(
                    "REDIS_URL must start with redis://, rediss://, or unix://"
                )
            self.REDIS_URL = url
        return self

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )


settings = Settings()

