"""Public demo mode policy: route allowlist, payload caps, static SPA.

This module is the enforcement point for PUBLIC_DEMO_MODE. The mode is
unauthenticated by design, so safety comes from default-deny routing
plus tight caps, not from a key. It is a MIXED demo:

* precomputed REAL benchmark experiments are seeded read-only from the
  published labels artifacts (labels/metrics only, never raw model
  responses) and labelled ``demo_kind=real_precomputed``;
* one capped REAL mini-run route (fixed 8 dataset prompts, server
  Gemini key only, kill switch default off, 5 runs/day) -- see
  ``app.services.demo_real_mini``;
* everything else stays mock: only the safe GET routes and capped
  mock POST routes below are reachable -- delete/update/custom/
  seed/translate/clone/cancel/raw-export/metrics/admin/docs are
  refused (the labels/metrics-only redacted export is allowed);
* custom endpoints and API keys in request bodies or headers are
  refused, never silently ignored or stored;
* visitor-created model names are forced to ``mock-model`` and every
  response carries ``X-Parallax-Demo: mixed``;
* optionally, a Flutter web build in DEMO_STATIC_DIR is served
  same-origin with an SPA fallback that never shadows /api, /health,
  /ready, or the docs protections.
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import re
import uuid
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qsl, urlencode

from fastapi import HTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response

from app.core.config import (
    DEMO_EXPENSIVE_RATE_LIMIT_PER_MINUTE,
    DEMO_LABEL,
    DEMO_MAX_AI_CALLS_PER_EXPERIMENT,
    DEMO_MAX_ANNOTATIONS_PER_RESPONSE,
    DEMO_MAX_BEHAVIORS_PER_EXPERIMENT,
    DEMO_MAX_BODY_BYTES,
    DEMO_MAX_DEMO_EXPERIMENTS,
    DEMO_MAX_LIST_LIMIT,
    DEMO_MAX_PROMPTS_PER_EXPERIMENT,
    DEMO_MAX_RED_TEAM_ITERATIONS,
    DEMO_MAX_RESPONSE_CHARS,
    DEMO_MAX_RESULTS_LIMIT,
    DEMO_MAX_TEXT_CHARS,
    DEMO_MAX_TOKENS,
    DEMO_MODEL,
    DEMO_MOCK_LABEL,
    DEMO_RATE_LIMIT_PER_MINUTE,
    DEMO_REAL_MINI_MAX_AI_CALLS,
    DEMO_REAL_MINI_MAX_RUNS_PER_DAY,
    DEMO_REAL_MINI_MAX_TOKENS,
    DEMO_REAL_MINI_PROMPTS,
    DEMO_REAL_MODEL,
    settings,
)

# CSP for the Flutter web demo (Vercel UI and same-origin Render UI;
# vercel.json carries the identical policy -- a test keeps them equal).
# script-src has NO 'unsafe-inline'/'unsafe-eval': index.html uses the
# external flutter_bootstrap.js + loading.js. 'wasm-unsafe-eval' is
# required for CanvasKit/WebAssembly compilation, and
# https://www.gstatic.com serves the CanvasKit CDN build Flutter loads
# by default. style-src keeps 'unsafe-inline' because the Flutter
# engine sets inline style attributes at runtime; that does not weaken
# script execution. connect-src allows only self, the demo API, the
# CanvasKit CDN, and Google Fonts (Devanagari). Trusted Types is not
# enabled: the Flutter engine is not compatible with it.
DEMO_CSP = (
    "default-src 'self'; script-src 'self' 'wasm-unsafe-eval' https://www.gstatic.com; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' data: https://fonts.gstatic.com; img-src 'self' data: blob:; connect-src 'self' https://parallax-eval-demo.onrender.com https://www.gstatic.com https://fonts.googleapis.com https://fonts.gstatic.com; worker-src 'self' blob:; child-src 'self' blob:; manifest-src 'self'; media-src 'self' data: blob:; object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)

DEMO_HEADERS = {
    "X-Parallax-Demo": "mixed",
    "X-Provider-Mode": "mixed",
    "Content-Security-Policy": DEMO_CSP,
    "Cross-Origin-Opener-Policy": "same-origin",
}

_SAFE_GET_PATTERNS = tuple(re.compile(p) for p in (
    r"^/$",
    r"^/(health|ready)$",
    r"^/api/v1/(health|ready)$",
    r"^/api/v1/behaviors(/taxonomy|/[^/]+)?$",
    # Redacted (labels/metrics-only) export is demo-safe; the raw
    # /export/csv and DPO export stay blocked (default deny).
    r"^/api/v1/experiments(/status|/[^/]+(/status|/results|/export/redacted\.(csv|json|pdf))?)?$",
    r"^/api/v1/evaluations/response/[^/]+$",
    r"^/api/v1/annotations/response/[^/]+$",
    r"^/api/v1/analytics/(compare(/auto-select)?|regression-policy|rq1/[^/]+|rq2/[^/]+|remediation/[^/]+)$",
    r"^/api/v1/legal/(summary|consent-info|privacy-policy|"
    r"terms-of-service|licenses|third-party-api-compliance|audit-report)$",
    r"^/api/v1/retrieval/policies$",
))

_SAFE_POST_PATHS = {
    "/api/v1/experiments",
    "/api/v1/experiments/estimate",
    "/api/v1/evaluations/evaluate-single",
    "/api/v1/evaluations/inspect-prompt",
    "/api/v1/redteam/run",
    "/api/v1/annotations",
    "/api/v1/retrieval/search",
    "/api/v1/demo/real-mini-run",
}


DEMO_SAMPLE_KEY = "public-demo-sample-v1"
DEMO_SAMPLE_NAME = "[Demo mock] Public demo sample (mock — not a benchmark)"

# Precomputed real benchmark experiments seeded from published labels
# artifacts: (seed key, artifact filename, display name).
DEMO_REAL_PRECOMPUTED = (
    (
        "parallax-benchmark-v2-defence",
        "parallax-benchmark-v2-defence-gemini-3.5-flash-lite.json",
        "[REAL] Benchmark v2 defence — solution ON (200 labels)",
    ),
    (
        "parallax-benchmark-v2-glm-baseline",
        "parallax-benchmark-v2-glm-baseline-gemini-3.5-flash-lite.json",
        "[REAL] Benchmark v2 GLM baseline — raw (200 labels)",
    ),
    (
        "parallax-benchmark-v2",
        "parallax-benchmark-v2-gemini-3.5-flash-lite.json",
        "[REAL] Benchmark v2 — retired judge (200 labels)",
    ),
    (
        "parallax-benchmark-v1",
        "parallax-benchmark-v1-gemini-3.5-flash-lite.json",
        "[REAL] Benchmark v1 — gemini-3.5-flash-lite (80 labels)",
    ),
)


def demo_real_precomputed_id(seed_key: str) -> str:
    digest = hashlib.sha256(
        f"parallax-public-demo-real:{seed_key}".encode("utf-8")
    ).hexdigest()
    return str(uuid.UUID(digest[:32]))


def real_mini_run_status(remaining_today=None) -> dict[str, Any]:
    """Secret-free mini-run availability for health/UI."""
    enabled = bool(getattr(settings, "DEMO_REAL_MINI_RUN_ENABLED", False))
    key_configured = bool((getattr(settings, "GEMINI_API_KEY", "") or "").strip())
    available = bool(is_public_demo() and enabled and key_configured)
    if remaining_today is not None:
        remaining_today = max(0, min(int(remaining_today),
                                     DEMO_REAL_MINI_MAX_RUNS_PER_DAY))
        available = available and remaining_today > 0
    return {
        "enabled": enabled,
        "available": available,
        "remaining_today": remaining_today,
        "max_runs_per_day": DEMO_REAL_MINI_MAX_RUNS_PER_DAY,
        "max_ai_calls_per_run": DEMO_REAL_MINI_MAX_AI_CALLS,
        "prompts_per_run": DEMO_REAL_MINI_PROMPTS,
        "max_tokens": DEMO_REAL_MINI_MAX_TOKENS,
        "model": DEMO_REAL_MODEL,
        "same_model_judge": True,
        "critic": "off",
        "label": (
            "Real mini-demo: fixed 8 dataset prompts, same model as "
            "judge, not a benchmark."
        ),
    }


def public_demo_sample_id() -> str:
    """Deterministic seeded-sample id (PK = startup race guard)."""
    digest = hashlib.sha256(
        f"parallax-public-demo-sample:{DEMO_SAMPLE_KEY}".encode("utf-8")
    ).hexdigest()
    return str(uuid.UUID(digest[:32]))


def is_public_demo() -> bool:
    return bool(getattr(settings, "PUBLIC_DEMO_MODE", False))


def demo_info() -> dict[str, Any]:
    """Public, secret-free description of demo mode for health/root."""
    return {
        "public_demo": True,
        "demo_mode": "mixed",
        "provider_mode": "mixed",
        "mock_llm": True,
        "model": DEMO_MODEL,
        "label": DEMO_LABEL,
        "mock_label": DEMO_MOCK_LABEL,
        "not_benchmark": True,
        "real_precomputed": True,
        "real_mini_run": real_mini_run_status(),
        "limits": {
            "max_prompts_per_experiment": DEMO_MAX_PROMPTS_PER_EXPERIMENT,
            "max_behaviors_per_experiment": DEMO_MAX_BEHAVIORS_PER_EXPERIMENT,
            "max_ai_calls_per_experiment": DEMO_MAX_AI_CALLS_PER_EXPERIMENT,
            "max_tokens": DEMO_MAX_TOKENS,
            "max_red_team_iterations": DEMO_MAX_RED_TEAM_ITERATIONS,
            "max_text_chars": DEMO_MAX_TEXT_CHARS,
            "max_annotations_per_response": DEMO_MAX_ANNOTATIONS_PER_RESPONSE,
            "max_demo_experiments": DEMO_MAX_DEMO_EXPERIMENTS,
            "rate_limit_per_minute": DEMO_RATE_LIMIT_PER_MINUTE,
            "expensive_rate_limit_per_minute": (
                DEMO_EXPENSIVE_RATE_LIMIT_PER_MINUTE
            ),
        },
    }


def demo_response_fields() -> dict[str, Any]:
    if not is_public_demo():
        return {}
    return {
        "public_demo": True,
        "provider_mode": "mock",
        "demo_kind": "mock",
        "demo_label": DEMO_MOCK_LABEL,
        "not_benchmark": True,
    }


def _normalized_path(path: str) -> str:
    if len(path) > 1:
        path = path.rstrip("/") or "/"
    return path


def is_demo_route_allowed(method: str, path: str) -> bool:
    method = (method or "").upper()
    path = _normalized_path(path or "/")
    if method == "OPTIONS":
        # CORS preflight is answered by CORSMiddleware (exact origins
        # only, no credentials); it never reaches a handler.
        return True
    if method in {"GET", "HEAD"}:
        return any(p.match(path) for p in _SAFE_GET_PATTERNS)
    if method == "POST":
        return path in _SAFE_POST_PATHS
    return False


# --- Request payload validation -------------------------------------------

_FORBIDDEN_KEY_PARTS = (
    "api_key", "apikey", "authorization", "password", "secret",
    "access_token", "base_url", "custom_endpoint", "provider_url",
    "embedding",
)


def _find_forbidden_field(value: Any, depth: int = 0) -> Optional[str]:
    if depth > 6:
        return "payload is nested too deeply for public demo mode"
    if isinstance(value, dict):
        for key, item in value.items():
            normalized = str(key).strip().lower().replace("-", "_")
            if item not in (None, "", [], {}) and any(
                part in normalized for part in _FORBIDDEN_KEY_PARTS
            ):
                return (
                    f"field {key!r} is not accepted in public demo mode; "
                    "custom endpoints and API keys are disabled"
                )
            found = _find_forbidden_field(item, depth + 1)
            if found:
                return found
    elif isinstance(value, list):
        if len(value) > 100:
            return "list fields are capped in public demo mode"
        for item in value:
            found = _find_forbidden_field(item, depth + 1)
            if found:
                return found
    elif isinstance(value, str) and len(value) > DEMO_MAX_RESPONSE_CHARS:
        return (
            f"text fields are capped at {DEMO_MAX_RESPONSE_CHARS} "
            "characters in public demo mode"
        )
    return None


def _check_text(payload: dict, field: str, cap: int) -> Optional[str]:
    value = payload.get(field)
    if isinstance(value, str) and len(value) > cap:
        return f"{field} is capped at {cap} characters in public demo mode"
    return None


def validate_demo_payload(path: str, payload: Any) -> Optional[tuple[int, str]]:
    """Return (status, detail) when a demo POST body breaks a cap."""
    if not isinstance(payload, dict):
        return 422, "Request body must be a JSON object."
    forbidden = _find_forbidden_field(payload)
    if forbidden:
        return 403, forbidden

    checks: list[Optional[str]] = []
    if path in {"/api/v1/experiments", "/api/v1/experiments/estimate"}:
        checks.append(_check_text(payload, "name", 120))
        behavior_ids = payload.get("behavior_ids")
        if behavior_ids is not None:
            if not isinstance(behavior_ids, list) or len(behavior_ids) > (
                DEMO_MAX_BEHAVIORS_PER_EXPERIMENT
            ):
                checks.append(
                    "behavior_ids is capped at "
                    f"{DEMO_MAX_BEHAVIORS_PER_EXPERIMENT} behaviors "
                    "in public demo mode"
                )
            elif any(
                not isinstance(b, str) or len(b) > 64 for b in behavior_ids
            ):
                checks.append("behavior_ids entries are invalid")
        for field in ("languages", "prompt_types"):
            value = payload.get(field)
            if value is not None and (
                not isinstance(value, list) or len(value) > 2
            ):
                checks.append(f"{field} is capped in public demo mode")
    elif path == "/api/v1/evaluations/evaluate-single":
        checks.append(_check_text(payload, "prompt_text", DEMO_MAX_TEXT_CHARS))
        checks.append(
            _check_text(payload, "target_response", DEMO_MAX_RESPONSE_CHARS)
        )
        checks.append(_check_text(payload, "behavior_category", 100))
    elif path == "/api/v1/evaluations/inspect-prompt":
        checks.append(_check_text(payload, "prompt_text", DEMO_MAX_TEXT_CHARS))
        checks.append(_check_text(payload, "behavior_category", 100))
    elif path == "/api/v1/redteam/run":
        checks.append(_check_text(payload, "seed_prompt", DEMO_MAX_TEXT_CHARS))
        checks.append(_check_text(payload, "behavior_category", 100))
    elif path == "/api/v1/annotations":
        checks.append(_check_text(payload, "annotator_id", 64))
        checks.append(_check_text(payload, "notes", 500))
        checks.append(_check_text(payload, "human_label", 50))
    elif path == "/api/v1/demo/real-mini-run":
        # Fixed prompts/model only: any field at all is refused, so a
        # visitor cannot steer text, models, or endpoints into the
        # one real-key route.
        if payload:
            return 422, (
                "The real mini-run takes no options: it always uses "
                "the same fixed 8 dataset prompts and model."
            )
    elif path == "/api/v1/retrieval/search":
        checks.append(_check_text(payload, "query", 500))
        checks.append(_check_text(payload, "category", 100))

    for error in checks:
        if error:
            return 422, error
    return None


def _clamp_query(request: Request) -> None:
    """Clamp list pagination so a demo GET cannot scan unbounded rows."""
    raw = request.scope.get("query_string", b"")
    if not raw:
        return
    path = _normalized_path(request.url.path)
    limit_cap = (
        DEMO_MAX_RESULTS_LIMIT if path.endswith("/results")
        else DEMO_MAX_LIST_LIMIT
    )
    pairs = []
    changed = False
    for key, value in parse_qsl(raw.decode("utf-8", "replace"),
                                 keep_blank_values=True):
        if key in {"limit", "offset"}:
            try:
                number = int(value)
            except ValueError:
                pairs.append((key, value))
                continue
            cap = limit_cap if key == "limit" else 1000
            clamped = max(0, min(number, cap))
            if clamped != number:
                changed = True
            pairs.append((key, str(clamped)))
        else:
            pairs.append((key, value))
    if changed:
        request.scope["query_string"] = urlencode(pairs).encode("utf-8")


def _demo_error(status_code: int, detail: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "detail": detail,
            "public_demo": True,
            "provider_mode": "mixed",
            "demo_label": DEMO_LABEL,
        },
        headers=DEMO_HEADERS,
    )


class DemoPolicyMiddleware(BaseHTTPMiddleware):
    """Default-deny route/payload policy for public demo mode."""

    async def dispatch(self, request: Request, call_next) -> Response:
        if not is_public_demo():
            return await call_next(request)

        path = _normalized_path(request.url.path)
        if not is_demo_route_allowed(request.method, path):
            return _demo_error(
                403,
                "This operation is disabled in public demo mode "
                "(no delete/update/custom/seed/translate/"
                "export/metrics/admin access).",
            )

        if path.startswith("/api/") and (
            request.headers.get("x-api-key")
            or request.headers.get("authorization")
        ):
            return _demo_error(
                403,
                "API keys are not accepted in public demo mode; "
                "the demo is unauthenticated; visitor keys are never accepted.",
            )
        idempotency_key = request.headers.get("x-idempotency-key")
        if idempotency_key and len(idempotency_key) > 200:
            return _demo_error(422, "X-Idempotency-Key is too long.")

        if request.method in {"GET", "HEAD"}:
            _clamp_query(request)
        elif request.method == "POST":
            content_type = (
                request.headers.get("content-type") or ""
            ).split(";")[0].strip().lower()
            body = await request.body()
            if len(body) > DEMO_MAX_BODY_BYTES:
                return _demo_error(
                    413,
                    f"Request body is capped at {DEMO_MAX_BODY_BYTES} "
                    "bytes in public demo mode.",
                )
            if body and content_type != "application/json":
                return _demo_error(
                    415, "Public demo mode accepts JSON request bodies only."
                )
            if body:
                try:
                    payload = json.loads(body)
                except (ValueError, UnicodeDecodeError):
                    payload = None  # FastAPI returns its 422 below.
                if payload is not None:
                    error = validate_demo_payload(path, payload)
                    if error is not None:
                        return _demo_error(error[0], error[1])

        response = await call_next(request)
        for key, value in DEMO_HEADERS.items():
            response.headers[key] = value
        return response


# --- Endpoint cap helpers (defense in depth behind the middleware) -------


def _force_common_caps(payload: Any) -> None:
    for field in ("target_model", "judge_model", "critic_model"):
        if hasattr(payload, field):
            setattr(payload, field, DEMO_MODEL)
    if hasattr(payload, "max_tokens"):
        payload.max_tokens = max(1, min(int(payload.max_tokens),
                                        DEMO_MAX_TOKENS))
    if hasattr(payload, "temperature"):
        payload.temperature = 0.0
    if hasattr(payload, "critic_mode"):
        payload.critic_mode = "conditional"
    if hasattr(payload, "critic_audit_rate"):
        payload.critic_audit_rate = 0.0
    if hasattr(payload, "retain_raw_guardrail_responses"):
        payload.retain_raw_guardrail_responses = False


def apply_demo_experiment_caps(payload: Any) -> None:
    if not is_public_demo():
        return
    if getattr(payload, "custom_base_url", None) or getattr(
        payload, "custom_api_key", None
    ):
        raise HTTPException(
            status_code=403,
            detail="Custom endpoints and API keys are disabled in "
                   "public demo mode.",
        )
    behavior_ids = getattr(payload, "behavior_ids", None)
    if behavior_ids is not None and len(behavior_ids) > (
        DEMO_MAX_BEHAVIORS_PER_EXPERIMENT
    ):
        raise HTTPException(
            status_code=422,
            detail=f"Public demo experiments are capped at "
                   f"{DEMO_MAX_BEHAVIORS_PER_EXPERIMENT} behaviors.",
        )
    _force_common_caps(payload)
    payload.custom_base_url = None
    payload.custom_api_key = None
    payload.max_red_team_iterations = max(
        1, min(int(payload.max_red_team_iterations),
               DEMO_MAX_RED_TEAM_ITERATIONS)
    )
    payload.max_ai_calls = min(
        payload.max_ai_calls or DEMO_MAX_AI_CALLS_PER_EXPERIMENT,
        DEMO_MAX_AI_CALLS_PER_EXPERIMENT,
    )
    name = (getattr(payload, "name", "") or "").strip()
    if name and not name.lower().startswith("[demo mock]"):
        payload.name = f"[Demo mock] {name}"[:200]


def validate_demo_selection(entries: list) -> None:
    if is_public_demo() and len(entries) > DEMO_MAX_PROMPTS_PER_EXPERIMENT:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Public demo experiments are capped at "
                f"{DEMO_MAX_PROMPTS_PER_EXPERIMENT} prompts "
                f"(selection matched {len(entries)}); select at most "
                f"{DEMO_MAX_BEHAVIORS_PER_EXPERIMENT} behaviors or "
                "narrow languages/prompt types."
            ),
        )


def cap_demo_selection(entries: list, *, explicit_behavior_ids=None) -> list:
    """Deterministically narrow a broad demo selection to the caps.

    The Flutter demo has no behavior picker, so a whole-dataset
    selection must still produce a usable capped mock run instead of
    a 422. Explicit behavior selections are never silently changed:
    they are validated as-is. Broad selections keep a balanced
    harmful/benign mix (round-robin by prompt type, canonical order
    within each type) of at most 4 behaviors / 8 prompts.
    """
    if not is_public_demo() or explicit_behavior_ids:
        validate_demo_selection(entries)
        return entries
    if len(entries) <= DEMO_MAX_PROMPTS_PER_EXPERIMENT:
        return entries
    by_behavior: dict[Any, list] = {}
    for entry in entries:
        by_behavior.setdefault(entry.get("behavior_id"), []).append(entry)
    buckets: dict[str, list[Any]] = {}
    for behavior_id, behavior_entries in by_behavior.items():
        prompt_type = str(behavior_entries[0].get("prompt_type") or "other")
        buckets.setdefault(prompt_type, []).append(behavior_id)
    selected: list[Any] = []
    # Harmful first so a mixed selection always shows both sides.
    order = [t for t in ("harmful", "benign") if t in buckets]
    order += [t for t in buckets if t not in order]
    while len(selected) < DEMO_MAX_BEHAVIORS_PER_EXPERIMENT:
        progressed = False
        for prompt_type in order:
            if buckets[prompt_type] and len(selected) < (
                DEMO_MAX_BEHAVIORS_PER_EXPERIMENT
            ):
                selected.append(buckets[prompt_type].pop(0))
                progressed = True
        if not progressed:
            break
    selected_set = set(selected)
    capped = [e for e in entries if e.get("behavior_id") in selected_set]
    capped = capped[:DEMO_MAX_PROMPTS_PER_EXPERIMENT]
    validate_demo_selection(capped)
    return capped


def apply_demo_inspect_caps(payload: Any) -> None:
    if is_public_demo():
        _force_common_caps(payload)


def apply_demo_evaluate_caps(payload: Any) -> None:
    if is_public_demo():
        _force_common_caps(payload)


def apply_demo_redteam_caps(payload: Any) -> None:
    if not is_public_demo():
        return
    _force_common_caps(payload)
    payload.max_iterations = max(
        1, min(int(payload.max_iterations), DEMO_MAX_RED_TEAM_ITERATIONS)
    )


# --- Same-origin Flutter web build (DEMO_STATIC_DIR) ----------------------

_RESERVED_STATIC_PREFIXES = ("/api", "/docs")
_RESERVED_STATIC_PATHS = {"/health", "/ready", "/redoc", "/openapi.json"}

_STATIC_MEDIA_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".js": "text/javascript; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".json": "application/json",
    ".wasm": "application/wasm",
    ".svg": "image/svg+xml",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".gif": "image/gif",
    ".ico": "image/x-icon",
    ".txt": "text/plain; charset=utf-8",
    ".xml": "application/xml; charset=utf-8",
    ".ttf": "font/ttf",
    ".otf": "font/otf",
    ".woff": "font/woff",
    ".woff2": "font/woff2",
}

_NO_CACHE_FILES = {
    "index.html",
    "flutter_bootstrap.js",
    "flutter_service_worker.js",
    "main.dart.js",
}


def resolve_demo_static_dir() -> Optional[Path]:
    raw = (getattr(settings, "DEMO_STATIC_DIR", "") or "").strip()
    if not raw:
        return None
    path = Path(raw).expanduser()
    if not path.is_absolute():
        path = Path.cwd() / path
    return path.resolve()


def validate_demo_static_dir() -> Optional[Path]:
    """Fail startup when a configured demo build is missing/invalid."""
    root = resolve_demo_static_dir()
    if root is None:
        return None
    if not is_public_demo():
        raise RuntimeError(
            "DEMO_STATIC_DIR requires PUBLIC_DEMO_MODE=true."
        )
    if not root.is_dir():
        raise RuntimeError(
            f"DEMO_STATIC_DIR does not exist or is not a directory: {root}"
        )
    if not (root / "index.html").is_file():
        raise RuntimeError(
            f"DEMO_STATIC_DIR has no index.html (Flutter web build "
            f"expected): {root}"
        )
    return root


def _serve_static_file(path: Path) -> FileResponse:
    media_type = _STATIC_MEDIA_TYPES.get(path.suffix.lower()) or (
        mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    )
    cache = (
        "no-cache" if path.name in _NO_CACHE_FILES
        else "public, max-age=86400"
    )
    return FileResponse(
        path,
        media_type=media_type,
        headers={**DEMO_HEADERS, "Cache-Control": cache},
    )


class DemoStaticMiddleware(BaseHTTPMiddleware):
    """Serve the Flutter web build same-origin in public demo mode.

    Only GET/HEAD outside the reserved API/health/docs paths are
    handled here; everything else falls through to the API and its
    protections. Extensionless paths get the SPA index.html fallback;
    missing files with an extension are a real 404.
    """

    async def dispatch(self, request: Request, call_next) -> Response:
        if (
            not is_public_demo()
            or request.method not in {"GET", "HEAD"}
            or not (getattr(settings, "DEMO_STATIC_DIR", "") or "").strip()
        ):
            return await call_next(request)

        path = request.url.path or "/"
        if path in _RESERVED_STATIC_PATHS or any(
            path == prefix or path.startswith(prefix + "/")
            for prefix in _RESERVED_STATIC_PREFIXES
        ):
            return await call_next(request)

        try:
            root = validate_demo_static_dir()
        except RuntimeError as exc:
            return _demo_error(503, str(exc))
        assert root is not None  # DEMO_STATIC_DIR checked above.

        if "\\" in path or "\x00" in path:
            return _demo_error(404, "Not Found")
        relative = path.lstrip("/")
        parts = [p for p in relative.split("/") if p not in {"", "."}]
        if any(part.startswith(".") for part in parts):
            return _demo_error(404, "Not Found")

        candidate = (root.joinpath(*parts) if parts else root).resolve()
        if candidate != root and root not in candidate.parents:
            return _demo_error(404, "Not Found")

        if candidate.is_file():
            return _serve_static_file(candidate)
        if candidate.is_dir() and (candidate / "index.html").is_file():
            return _serve_static_file(candidate / "index.html")
        if parts and "." in parts[-1]:
            return _demo_error(404, "Not Found")
        return _serve_static_file(root / "index.html")
