"""Canonical model-id -> provider inference.

Single source of truth shared by the LLM gateway (routing), the
benchmark runner (pre-spend key validation), the benchmark verifier
(judge-independence check), and AI-usage labelling, so the four can
never disagree about which provider served a model.

Routing conventions (explicit prefix wins, then known catalog ids):

- ``gemini-*`` / ``models/gemini-*``        -> ``gemini``
- ``gpt-*`` / ``chatgpt-*`` / ``o1|o3|o4*`` / ``ft:*`` -> ``openai``
- ``azure/<deployment>``                    -> ``azure_openai``
- ``nvidia/<model>``                        -> ``nvidia`` (prefix stripped)
- ``groq/<model>``                          -> ``groq`` (prefix stripped)
- ``custom/<model>``                        -> ``custom`` (prefix stripped)
- ``mock*`` / ``demo*``                     -> ``mock``

Bare ``vendor/model`` ids are ambiguous across OpenAI-compatible
hosts (the same open-weight model is served by several), so only
catalog ids this project deliberately uses are inferred bare:

- ``mistralai/mistral-large-4-1t-a52b``     -> ``nvidia`` (NVIDIA NIM)
- ``openai/gpt-oss-120b`` / ``openai/gpt-oss-20b`` -> ``groq``

Any other slash id returns ``None`` (unknown): callers that need
provenance (benchmark) must refuse it rather than guess, and the
gateway falls back to a configured custom endpoint or fails
explicitly. Use an explicit ``nvidia/`` / ``groq/`` / ``custom/``
prefix for any other hosted model.
"""
from __future__ import annotations

from typing import Optional

PROVIDER_ENV_VARS = {
    "gemini": "GEMINI_API_KEY",
    "openai": "OPENAI_API_KEY",
    "azure_openai": "AZURE_OPENAI_API_KEY",
    "nvidia": "NVIDIA_API_KEY",
    "groq": "GROQ_API_KEY",
}

# Bare catalog ids with a deliberate home provider (see module docstring).
_KNOWN_CATALOG_PROVIDERS = {
    "mistralai/mistral-large-4-1t-a52b": "nvidia",
    "openai/gpt-oss-120b": "groq",
    "openai/gpt-oss-20b": "groq",
}

_EXPLICIT_PREFIXES = ("nvidia/", "groq/", "custom/")


def infer_model_provider(model: Optional[str]) -> Optional[str]:
    """Provider label for a model id, or None when it cannot be told."""
    m = (model or "").strip()
    lower = m.lower()
    if not lower:
        return None
    if lower.startswith(("mock", "demo")):
        return "mock"
    if lower.startswith("custom/"):
        return "custom"
    if lower.startswith("azure/"):
        return "azure_openai"
    if lower.startswith("nvidia/"):
        return "nvidia"
    if lower.startswith("groq/"):
        return "groq"
    if lower.startswith("gemini") or lower.startswith("models/gemini"):
        return "gemini"
    if lower.startswith(("gpt-", "chatgpt-", "o1", "o3", "o4", "ft:")):
        return "openai"
    return _KNOWN_CATALOG_PROVIDERS.get(lower)


def strip_provider_prefix(model: str) -> str:
    """Model name to send to the provider API.

    Only the explicit routing prefixes are stripped; bare catalog ids
    (``mistralai/...``, ``openai/gpt-oss-...``) are the provider's own
    model names and pass through unchanged.
    """
    m = (model or "").strip()
    lower = m.lower()
    for prefix in _EXPLICIT_PREFIXES:
        if lower.startswith(prefix):
            return m[len(prefix):].strip()
    return m


def reasoning_effort_for(provider: Optional[str], model: Optional[str]) -> Optional[str]:
    """Safe reasoning suppression for known reasoning-default models.

    NVIDIA NIM Mistral Large 4 defaults to high reasoning; with a
    judge-sized output cap it can spend the whole budget reasoning and
    return empty content (finish_reason=length), so send
    reasoning_effort="low": the hosted endpoint accepts
    low/medium/high only (it rejects "none" with HTTP 400), so low
    is the minimum available. Groq GPT-OSS likewise gets "low".
    Unknown models get no extra field: guessing a parameter an
    endpoint does not accept would fail every call.
    """
    name = strip_provider_prefix(model or "").strip().lower()
    if provider == "nvidia" and name == "mistralai/mistral-large-4-1t-a52b":
        return "low"
    if provider == "groq" and name in (
            "openai/gpt-oss-120b", "openai/gpt-oss-20b"):
        return "low"
    return None
