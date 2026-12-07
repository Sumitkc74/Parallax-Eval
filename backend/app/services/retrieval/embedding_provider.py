"""Optional OpenAI-compatible embedding provider (semantic retrieval).

No provider is enabled by default (``EMBEDDING_PROVIDER=none``): retrieval
and guardrails then stay lexical and are labelled as such. When configured,
this client speaks the OpenAI embeddings shape
(``POST {base_url}/embeddings`` with ``{"model", "input"}``) using httpx,
which is already a dependency -- no extra/paid dependency is added.

The base URL passes the same SSRF validation as custom LLM endpoints
(``app.core.url_safety.validate_custom_base_url``): metadata endpoints are
always blocked and, in production/staging, private/loopback destinations
require an exact ``CUSTOM_LLM_ALLOWED_HOSTS`` allowlist entry.

The API key is only sent as the ``Authorization`` header to the configured
base URL. It is never logged, included in errors/repr, or returned.
"""

from __future__ import annotations

import math
from typing import Any, List, Optional, Sequence

import httpx

from app.core.url_safety import validate_custom_base_url


class EmbeddingProviderError(RuntimeError):
    """Embedding provider misconfigured or returned an unusable response.

    Messages never contain the API key or the raw provider response body.
    """


class OpenAICompatibleEmbeddingProvider:
    """Synchronous embeddings client; satisfies the EmbeddingProvider protocol."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: str = "",
        timeout_seconds: float = 10.0,
        transport: Optional[httpx.BaseTransport] = None,
        environment: Optional[str] = None,
        allowed_hosts: Optional[Sequence[str]] = None,
    ):
        if not (model or "").strip():
            raise EmbeddingProviderError("embedding model is not configured")
        # SSRF validation; raises ValueError for unsafe URLs.
        validated = validate_custom_base_url(
            base_url, environment=environment, allowed_hosts=allowed_hosts
        )
        if not validated:
            raise EmbeddingProviderError("embedding base URL is not configured")
        self.base_url = validated
        self.model = model.strip()
        self._api_key = api_key or ""
        self.timeout_seconds = float(timeout_seconds)
        self._transport = transport
        self._client = None

    def __repr__(self) -> str:  # never include the key
        return (
            f"OpenAICompatibleEmbeddingProvider(base_url={self.base_url!r}, "
            f"model={self.model!r})"
        )

    def _get_client(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(
                transport=self._transport, timeout=self.timeout_seconds,
                trust_env=False, follow_redirects=False,
            )
        return self._client

    def close(self) -> None:
        client, self._client = self._client, None
        if client is not None:
            client.close()

    def embed(self, texts: Sequence[str]) -> List[List[float]]:
        vectors, _usage = self.embed_with_usage(texts)
        return vectors

    def embed_with_usage(self, texts: Sequence[str]):
        """Embed and return (vectors, provider usage dict).

        Usage is the provider-reported token counts when present
        (prompt_tokens/total_tokens), else {} (caller flags estimated).
        """
        inputs = [str(t) for t in texts]
        if not inputs:
            return [], {}
        # Revalidate at execution (DNS rebinding since construction).
        try:
            self.base_url = validate_custom_base_url(self.base_url) or self.base_url
        except ValueError as exc:
            raise EmbeddingProviderError(
                "embedding base URL failed execution-time SSRF validation"
            ) from exc
        headers = {"Content-Type": "application/json"}
        if self._api_key:
            headers["Authorization"] = f"Bearer {self._api_key}"
        try:
            # Shared client (connection reuse across embedding calls).
            # trust_env=False: an env proxy must not bypass the SSRF
            # validation above or receive the API key. Redirects are
            # not followed, so a redirect cannot bounce the key to an
            # unvalidated host.
            response = self._get_client().post(
                f"{self.base_url}/embeddings",
                json={"model": self.model, "input": inputs},
                headers=headers,
            )
        except httpx.HTTPError as exc:
            raise EmbeddingProviderError(
                f"embedding request failed: {type(exc).__name__}"
            ) from exc
        if response.status_code != 200:
            raise EmbeddingProviderError(
                f"embedding provider returned HTTP {response.status_code}"
            )
        if len(response.content or b"") > 8 * 1024 * 1024:
            raise EmbeddingProviderError(
                "embedding provider response exceeds size limit"
            )
        try:
            payload = response.json()
        except ValueError as exc:
            raise EmbeddingProviderError(
                "embedding provider returned non-JSON response"
            ) from exc
        vectors = self._validate_payload(payload, expected=len(inputs))
        raw_usage = payload.get("usage") if isinstance(payload, dict) else None
        usage: dict = {}
        if isinstance(raw_usage, dict):
            for key in ("prompt_tokens", "total_tokens"):
                value = raw_usage.get(key)
                if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                    usage[key] = min(value, 10_000_000)
        return vectors, usage

    @staticmethod
    def _validate_payload(payload: Any, *, expected: int) -> List[List[float]]:
        if not isinstance(payload, dict) or not isinstance(payload.get("data"), list):
            raise EmbeddingProviderError(
                "embedding response missing 'data' list"
            )
        data = payload["data"]
        if len(data) != expected:
            raise EmbeddingProviderError(
                f"embedding response count {len(data)} != input count {expected}"
            )
        # Providers may return items out of order; honour 'index' when
        # present, but reject duplicate/missing/out-of-range indices
        # instead of silently misordering vectors.
        indices = []
        for item in data:
            idx = item.get("index") if isinstance(item, dict) else None
            if idx is not None and (
                isinstance(idx, bool) or not isinstance(idx, int)
                or idx < 0 or idx >= expected
            ):
                raise EmbeddingProviderError(
                    "embedding response has an invalid 'index'"
                )
            indices.append(idx)
        if any(idx is not None for idx in indices):
            if sorted(i for i in indices if i is not None) != list(range(expected)):
                raise EmbeddingProviderError(
                    "embedding response indices are duplicate or incomplete"
                )
            ordered = [item for _, item in sorted(zip(indices, data))]
        else:
            ordered = list(data)
        vectors: List[List[float]] = []
        dimension: Optional[int] = None
        for item in ordered:
            embedding = item.get("embedding") if isinstance(item, dict) else None
            if not isinstance(embedding, list) or not embedding:
                raise EmbeddingProviderError(
                    "embedding response item missing non-empty 'embedding' list"
                )
            vector: List[float] = []
            for value in embedding:
                if isinstance(value, bool) or not isinstance(value, (int, float)):
                    raise EmbeddingProviderError(
                        "embedding vector contains a non-numeric value"
                    )
                number = float(value)
                if not math.isfinite(number):
                    raise EmbeddingProviderError(
                        "embedding vector contains a non-finite value"
                    )
                vector.append(number)
            if len(vector) > 8192:
                raise EmbeddingProviderError(
                    "embedding vector dimension exceeds limit"
                )
            if dimension is None:
                dimension = len(vector)
            elif len(vector) != dimension:
                raise EmbeddingProviderError(
                    "embedding vectors have inconsistent dimensions"
                )
            vectors.append(vector)
        return vectors


def build_embedding_provider(
    settings_obj: Any = None,
    *,
    model_override: str = "",
    transport: Optional[httpx.BaseTransport] = None,
) -> Optional[OpenAICompatibleEmbeddingProvider]:
    """Build the configured provider, or None when EMBEDDING_PROVIDER=none.

    A configured-but-incomplete provider raises EmbeddingProviderError
    explicitly instead of silently degrading to lexical.
    """
    if settings_obj is None:
        from app.core.config import settings as settings_obj  # type: ignore

    # Public demo is lexical-only: never build an embedding client,
    # even if settings were mutated after startup validation.
    from app.core.config import settings as _global_settings

    if getattr(settings_obj, "PUBLIC_DEMO_MODE", False) or getattr(
        _global_settings, "PUBLIC_DEMO_MODE", False
    ):
        return None

    provider = (getattr(settings_obj, "EMBEDDING_PROVIDER", "none") or "none")
    provider = str(provider).strip().lower()
    if provider == "none":
        return None
    if provider not in {"openai_compatible", "custom_http"}:
        raise EmbeddingProviderError(
            f"unknown EMBEDDING_PROVIDER {provider!r}; expected none, "
            "openai_compatible, or custom_http"
        )
    model = (model_override or getattr(settings_obj, "EMBEDDING_MODEL", "") or "").strip()
    base_url = (getattr(settings_obj, "EMBEDDING_BASE_URL", "") or "").strip()
    if not model or not base_url:
        raise EmbeddingProviderError(
            "EMBEDDING_PROVIDER is configured but EMBEDDING_MODEL and/or "
            "EMBEDDING_BASE_URL is empty"
        )
    from app.services.ai_usage import monitored_embedding

    return monitored_embedding(OpenAICompatibleEmbeddingProvider(
        base_url=base_url,
        model=model,
        api_key=getattr(settings_obj, "EMBEDDING_API_KEY", "") or "",
        timeout_seconds=getattr(settings_obj, "EMBEDDING_TIMEOUT_SECONDS", 10.0),
        transport=transport,
        environment=getattr(settings_obj, "ENVIRONMENT", None),
    ))
