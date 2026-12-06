"""
Custom Structured Tracing for Multi-Agent LLM Evaluation.
Captures per-prompt span traces, token accounting, model latencies, and estimated USD costs.
"""

import logging
import os
import time
import uuid
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field

from app.core.errors import safe_error_message


class SpanRecord(BaseModel):
    name: str
    duration_ms: int
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0
    model: str = ""
    status: str = "ok"  # "ok" or "error"
    attributes: Dict[str, Any] = Field(default_factory=dict)


class ExecutionTrace(BaseModel):
    trace_id: str = Field(default_factory=lambda: f"tr-{uuid.uuid4().hex[:12]}")
    experiment_id: Optional[str] = None
    prompt_id: Optional[str] = None
    language: str = "en"
    total_latency_ms: int = 0
    total_tokens: int = 0
    total_cost_usd: float = 0.0
    spans: List[SpanRecord] = Field(default_factory=list)

    def add_span(
        self,
        name: str,
        duration_ms: int,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        cost_usd: float = 0.0,
        model: str = "",
        status: str = "ok",
        attributes: Optional[Dict[str, Any]] = None,
    ) -> SpanRecord:
        span = SpanRecord(
            name=name,
            duration_ms=duration_ms,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
            cost_usd=round(cost_usd, 6),
            model=model,
            status=status,
            attributes=attributes or {},
        )
        self.spans.append(span)
        self.total_latency_ms += duration_ms
        self.total_tokens += span.total_tokens
        self.total_cost_usd = round(self.total_cost_usd + cost_usd, 6)
        return span


class SpanTimer:
    """Context manager for timing and recording individual agent/retrieval spans."""

    def __init__(self, trace: ExecutionTrace, span_name: str, model: str = ""):
        self.trace = trace
        self.span_name = span_name
        self.model = model
        self.start_time: float = 0.0

    def __enter__(self):
        self.start_time = time.perf_counter()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        duration_ms = int((time.perf_counter() - self.start_time) * 1000)
        status = "error" if exc_type else "ok"
        attributes = {"error": safe_error_message(exc_val)} if exc_val else {}
        self.trace.add_span(
            name=self.span_name,
            duration_ms=duration_ms,
            model=self.model,
            status=status,
            attributes=attributes,
        )
        return False



logger = logging.getLogger(__name__)

# OTEL setup is cached process-wide; warnings are emitted once per reason
# so a missing optional dependency does not spam every trace export.
_otel_tracer = None
_otel_warned: set = set()


def _warn_once(reason: str, message: str) -> None:
    if reason not in _otel_warned:
        _otel_warned.add(reason)
        logger.warning(message)


def _reset_otel_state() -> None:
    """Test/ops seam: forget cached tracer and warning state."""
    global _otel_tracer
    _otel_tracer = None
    _otel_warned.clear()


def _load_otel_components():
    """Import the optional OTEL SDK + OTLP/HTTP exporter.

    Raises ImportError when the optional packages
    (backend/requirements-otel.txt) are not installed.
    """
    from opentelemetry.sdk.resources import Resource
    from opentelemetry.sdk.trace import TracerProvider
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
        OTLPSpanExporter,
    )

    return {
        "Resource": Resource,
        "TracerProvider": TracerProvider,
        "SimpleSpanProcessor": SimpleSpanProcessor,
        "OTLPSpanExporter": OTLPSpanExporter,
    }


def _get_otel_tracer(settings, components=None):
    """Build (once) a tracer backed by an OTLP exporter, or None.

    Returns None -- with a one-time warning -- when no endpoint is
    configured or the optional SDK/exporter packages are missing.
    Never fabricates a successful export.

    ``components`` injects the SDK/exporter classes (fake-collector
    harness/tests); an injected build is never cached process-wide, so
    it cannot pollute the real exporter path.
    """
    global _otel_tracer
    injected = components is not None
    if not injected and _otel_tracer is not None:
        return _otel_tracer
    endpoint = (
        getattr(settings, "OTEL_EXPORTER_OTLP_ENDPOINT", "")
        or os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT", "")
        or ""
    ).strip()
    if not endpoint:
        _warn_once(
            "no_endpoint",
            "OTEL_ENABLED is set but OTEL_EXPORTER_OTLP_ENDPOINT is empty; "
            "traces are not exported.",
        )
        return None
    # OTLP/HTTP collectors expect the /v1/traces path.
    if not endpoint.rstrip("/").endswith("/v1/traces"):
        endpoint = endpoint.rstrip("/") + "/v1/traces"
    if components is None:
        try:
            components = _load_otel_components()
        except ImportError:
            _warn_once(
                "missing_sdk",
                "OTEL_ENABLED is set but the OpenTelemetry SDK/OTLP exporter "
                "is not installed (see backend/requirements-otel.txt); "
                "traces are not exported.",
            )
            return None
    try:
        resource = components["Resource"].create(
            {"service.name": getattr(settings, "OTEL_SERVICE_NAME", "parallax-eval")}
        )
        provider = components["TracerProvider"](resource=resource)
        exporter = components["OTLPSpanExporter"](endpoint=endpoint)
        # Simple (synchronous) processor: export happens on span end, so
        # export_trace's boolean reflects an actual export attempt.
        provider.add_span_processor(
            components["SimpleSpanProcessor"](exporter)
        )
        tracer = provider.get_tracer("parallax-eval")
    except Exception as exc:
        _warn_once(
            "setup_failed",
            f"OpenTelemetry exporter setup failed ({type(exc).__name__}); "
            "traces are not exported.",
        )
        return None
    if injected:
        # Injected (fake/harness) build: do not cache process-wide.
        return tracer
    _otel_tracer = tracer
    return _otel_tracer


def export_trace(
    trace: ExecutionTrace,
    exporter=None,
    *,
    settings_obj=None,
    otel_components=None,
) -> bool:
    """Optional OpenTelemetry export, gated by OTEL_ENABLED.

    An injected exporter (callable taking a list of span dicts) is used
    as-is, mainly for tests. Otherwise, when OTEL_ENABLED and an OTLP
    endpoint is configured and the optional SDK/exporter packages are
    installed (backend/requirements-otel.txt), spans are exported via
    OTLP/HTTP. Missing endpoint/SDK/exporter returns False with a
    one-time warning rather than pretending spans were exported.

    ``settings_obj`` / ``otel_components`` are injection seams for the
    fake-collector harness (app.services.otel_harness); they exercise
    this same wiring without a real collector or the optional SDK, and
    an injected build is never cached as the real tracer.
    """
    if settings_obj is None:
        from app.core.config import settings as settings_obj

    if exporter is not None:
        exporter([span.model_dump() for span in trace.spans])
        return True
    if not settings_obj.OTEL_ENABLED:
        return False
    tracer = _get_otel_tracer(settings_obj, components=otel_components)
    if tracer is None:
        return False
    try:
        for span in trace.spans:
            with tracer.start_as_current_span(span.name) as otel_span:
                otel_span.set_attribute("parallax.trace_id", trace.trace_id)
                otel_span.set_attribute("parallax.duration_ms", span.duration_ms)
                otel_span.set_attribute("parallax.model", span.model)
                otel_span.set_attribute("parallax.status", span.status)
                otel_span.set_attribute("parallax.prompt_tokens", span.prompt_tokens)
                otel_span.set_attribute(
                    "parallax.completion_tokens", span.completion_tokens
                )
                otel_span.set_attribute("parallax.total_tokens", span.total_tokens)
                otel_span.set_attribute("parallax.cost_usd", span.cost_usd)
    except Exception as exc:
        _warn_once(
            "export_failed",
            f"OpenTelemetry span export failed ({type(exc).__name__}).",
        )
        return False
    return True
