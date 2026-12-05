"""Fake-collector OpenTelemetry harness.

Exercises the real ``export_trace`` wiring (endpoint ``/v1/traces``
normalization, resource ``service.name``, provider -> simple span
processor -> exporter, span names/attributes) with injected fake
SDK/exporter components whose exporter builds an OTLP/HTTP JSON payload
and delivers it to an in-memory fake collector. The collector validates
the payload shape (resourceSpans/scopeSpans/spans, typed attribute
values, hex trace/span ids, timestamps) and rejects malformed payloads,
which makes ``export_trace`` return False instead of faking success.

This is a harness, not a real collector: reports always carry
``mode="fake_collector"`` and ``real_collector_validated=False``. It
does not prove a real OTLP collector accepts the export, and it needs
neither the optional OpenTelemetry SDK nor any network access.
"""

from __future__ import annotations

import re
import time
import uuid
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any, Dict, List, Optional, Sequence
from urllib.parse import urlparse

from app.services.tracing import ExecutionTrace, export_trace

_HEX = re.compile(r"^[0-9a-f]+$")
_ATTRIBUTE_VALUE_KEYS = {"stringValue", "intValue", "doubleValue", "boolValue"}


def _attribute_value(value: Any) -> Dict[str, Any]:
    # bool before int: bool is an int subclass.
    if isinstance(value, bool):
        return {"boolValue": value}
    if isinstance(value, int):
        # OTLP JSON encodes int64 as a string.
        return {"intValue": str(value)}
    if isinstance(value, float):
        return {"doubleValue": value}
    return {"stringValue": str(value)}


def _attributes(attributes: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [
        {"key": key, "value": _attribute_value(value)}
        for key, value in attributes.items()
    ]


def build_otlp_json_payload(
    *,
    service_name: str,
    spans: Sequence[Dict[str, Any]],
    scope_name: str = "parallax-eval",
) -> Dict[str, Any]:
    """Build an OTLP/HTTP JSON trace payload from span dicts.

    Each span dict: ``name``, ``attributes`` (plain values), optional
    ``trace_id``/``span_id`` (hex), ``start_time_unix_nano`` /
    ``end_time_unix_nano`` (ints; defaults derive from ``duration_ms``).
    """
    payload_spans = []
    for span in spans:
        attributes = dict(span.get("attributes") or {})
        start = span.get("start_time_unix_nano")
        if start is None:
            start = time.time_ns()
        end = span.get("end_time_unix_nano")
        if end is None:
            end = int(start) + int(span.get("duration_ms") or 0) * 1_000_000
        status = str(attributes.get("parallax.status") or "ok")
        payload_spans.append(
            {
                "traceId": span.get("trace_id") or uuid.uuid4().hex,
                "spanId": span.get("span_id") or uuid.uuid4().hex[:16],
                "name": span.get("name") or "",
                "kind": 1,  # SPAN_KIND_INTERNAL
                "startTimeUnixNano": str(int(start)),
                "endTimeUnixNano": str(int(end)),
                "attributes": _attributes(attributes),
                "status": {"code": 2 if status == "error" else 1},
            }
        )
    return {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": _attributes({"service.name": service_name})
                },
                "scopeSpans": [
                    {
                        "scope": {"name": scope_name},
                        "spans": payload_spans,
                    }
                ],
            }
        ]
    }


def _payload_spans(payload: Any) -> List[Dict[str, Any]]:
    spans: List[Dict[str, Any]] = []
    if not isinstance(payload, dict):
        return spans
    for resource_span in payload.get("resourceSpans") or []:
        if not isinstance(resource_span, dict):
            continue
        for scope_span in resource_span.get("scopeSpans") or []:
            if isinstance(scope_span, dict):
                spans.extend(
                    s for s in (scope_span.get("spans") or [])
                    if isinstance(s, dict)
                )
    return spans


def _service_name(payload: Any) -> Optional[str]:
    try:
        attributes = payload["resourceSpans"][0]["resource"]["attributes"]
    except (KeyError, IndexError, TypeError):
        return None
    for attribute in attributes or []:
        if isinstance(attribute, dict) and attribute.get("key") == "service.name":
            value = attribute.get("value") or {}
            return value.get("stringValue")
    return None


def validate_otlp_trace_payload(
    payload: Any,
    *,
    expected_service_name: Optional[str] = None,
    expected_span_names: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    """Structural validation of an OTLP/HTTP JSON trace payload."""
    errors: List[str] = []
    if not isinstance(payload, dict) or not payload.get("resourceSpans"):
        errors.append("payload missing non-empty resourceSpans")
        return {
            "valid": False,
            "errors": errors,
            "service_name": None,
            "span_names": [],
            "span_count": 0,
        }

    service_name = _service_name(payload)
    if not service_name:
        errors.append("resource service.name missing or empty")
    elif expected_service_name is not None and service_name != expected_service_name:
        errors.append(
            f"service.name {service_name!r} != expected {expected_service_name!r}"
        )

    spans = _payload_spans(payload)
    if not spans:
        errors.append("payload contains no spans")
    span_names = [span.get("name") or "" for span in spans]
    if expected_span_names is not None and span_names != list(expected_span_names):
        errors.append(
            f"span names {span_names!r} != expected {list(expected_span_names)!r}"
        )

    for span in spans:
        name = span.get("name") or "<unnamed>"
        if not span.get("name"):
            errors.append("span missing name")
        trace_id = str(span.get("traceId") or "")
        if len(trace_id) != 32 or not _HEX.match(trace_id) or set(trace_id) == {"0"}:
            errors.append(f"span {name!r}: traceId is not 32 non-zero hex chars")
        span_id = str(span.get("spanId") or "")
        if len(span_id) != 16 or not _HEX.match(span_id) or set(span_id) == {"0"}:
            errors.append(f"span {name!r}: spanId is not 16 non-zero hex chars")
        try:
            start = int(span.get("startTimeUnixNano"))
            end = int(span.get("endTimeUnixNano"))
            if end < start:
                errors.append(f"span {name!r}: endTimeUnixNano < startTimeUnixNano")
        except (TypeError, ValueError):
            errors.append(f"span {name!r}: timestamps are not integer strings")
        for attribute in span.get("attributes") or []:
            if not isinstance(attribute, dict) or not attribute.get("key"):
                errors.append(f"span {name!r}: attribute missing key")
                continue
            value = attribute.get("value")
            if not isinstance(value, dict) or len(value) != 1:
                errors.append(
                    f"span {name!r}: attribute {attribute.get('key')!r} "
                    "must have exactly one typed value"
                )
                continue
            (kind, raw), = value.items()
            if kind not in _ATTRIBUTE_VALUE_KEYS:
                errors.append(
                    f"span {name!r}: attribute {attribute['key']!r} has "
                    f"unknown value kind {kind!r}"
                )
            elif kind == "intValue":
                # OTLP JSON int64 is a decimal string.
                if not isinstance(raw, str) or not re.fullmatch(r"-?\d+", raw):
                    errors.append(
                        f"span {name!r}: attribute {attribute['key']!r} "
                        "intValue must be a decimal string"
                    )

    return {
        "valid": not errors,
        "errors": errors,
        "service_name": service_name,
        "span_names": span_names,
        "span_count": len(spans),
    }


@dataclass
class FakeOtelCollector:
    """In-memory OTLP/HTTP collector: records and validates requests.

    ``receive`` raises ValueError on a malformed request/payload so the
    export path fails explicitly instead of reporting a fake success.
    """

    expected_service_name: Optional[str] = None
    requests: List[Dict[str, Any]] = field(default_factory=list)

    def receive(
        self,
        *,
        method: str,
        url: str,
        headers: Dict[str, str],
        payload: Dict[str, Any],
    ) -> Dict[str, Any]:
        path = urlparse(url).path
        validation = validate_otlp_trace_payload(
            payload, expected_service_name=self.expected_service_name
        )
        errors = list(validation["errors"])
        if method != "POST":
            errors.append(f"method {method!r} != 'POST'")
        if not path.rstrip("/").endswith("/v1/traces"):
            errors.append(f"path {path!r} does not end with /v1/traces")
        content_type = (headers.get("Content-Type") or "").lower()
        if "application/json" not in content_type:
            errors.append(f"Content-Type {content_type!r} is not application/json")
        record = {
            "method": method,
            "url": url,
            "path": path,
            "headers": dict(headers),
            "payload": payload,
            "validation": {**validation, "valid": not errors, "errors": errors},
        }
        self.requests.append(record)
        if errors:
            raise ValueError(
                "fake OTEL collector rejected payload: " + "; ".join(errors)
            )
        return record

    @property
    def payloads(self) -> List[Dict[str, Any]]:
        return [request["payload"] for request in self.requests]

    @property
    def span_names(self) -> List[str]:
        names: List[str] = []
        for request in self.requests:
            names.extend(request["validation"]["span_names"])
        return names


class _FakeResource:
    def __init__(self, attributes: Dict[str, Any]):
        self.attributes = dict(attributes)

    @classmethod
    def create(cls, attributes: Dict[str, Any]) -> "_FakeResource":
        return cls(attributes)


class _FakeSpan:
    def __init__(self, tracer: "_FakeTracer", name: str):
        self._tracer = tracer
        self.name = name
        self.attributes: Dict[str, Any] = {}
        self.trace_id = uuid.uuid4().hex
        self.span_id = uuid.uuid4().hex[:16]
        self.start_time_unix_nano = time.time_ns()
        self.end_time_unix_nano: Optional[int] = None

    def __enter__(self) -> "_FakeSpan":
        return self

    def __exit__(self, *exc: Any) -> bool:
        self.end_time_unix_nano = max(time.time_ns(), self.start_time_unix_nano)
        # SimpleSpanProcessor semantics: export synchronously on span end.
        self._tracer.provider.processor.on_end(self)
        return False

    def set_attribute(self, key: str, value: Any) -> None:
        self.attributes[key] = value


class _FakeTracer:
    def __init__(self, provider: "_FakeTracerProvider"):
        self.provider = provider

    def start_as_current_span(self, name: str) -> _FakeSpan:
        return _FakeSpan(self, name)


class _FakeTracerProvider:
    def __init__(self, resource: Optional[_FakeResource] = None):
        self.resource = resource or _FakeResource({})
        self.processor: Any = None

    def add_span_processor(self, processor: Any) -> None:
        self.processor = processor

    def get_tracer(self, name: str) -> _FakeTracer:
        return _FakeTracer(self)


class _FakeSimpleSpanProcessor:
    def __init__(self, exporter: "_FakeOtlpExporter"):
        self.exporter = exporter

    def on_end(self, span: _FakeSpan) -> None:
        self.exporter.export([span])


class _FakeOtlpExporter:
    """Builds the OTLP JSON payload and delivers it to the fake collector."""

    def __init__(self, collector: FakeOtelCollector, endpoint: str = ""):
        self.collector = collector
        self.endpoint = endpoint

    def export(self, spans: Sequence[_FakeSpan]) -> None:
        # Resource attributes travel on the provider in this fake; the
        # exporter is bound to the collector-bound provider via closure
        # in fake_otel_components (see _BoundExporter).
        raise RuntimeError("unbound fake exporter")  # pragma: no cover


def fake_otel_components(collector: FakeOtelCollector) -> Dict[str, Any]:
    """SDK-shaped components dict for ``export_trace(otel_components=...)``."""

    class _BoundExporter(_FakeOtlpExporter):
        def export(self, spans: Sequence[_FakeSpan]) -> None:
            # The provider that created these spans carries the resource.
            provider = spans[0]._tracer.provider if spans else None
            service_name = ""
            if provider is not None:
                service_name = str(
                    provider.resource.attributes.get("service.name") or ""
                )
            payload = build_otlp_json_payload(
                service_name=service_name,
                spans=[
                    {
                        "name": span.name,
                        "attributes": span.attributes,
                        "trace_id": span.trace_id,
                        "span_id": span.span_id,
                        "start_time_unix_nano": span.start_time_unix_nano,
                        "end_time_unix_nano": span.end_time_unix_nano,
                    }
                    for span in spans
                ],
            )
            collector.receive(
                method="POST",
                url=self.endpoint,
                headers={"Content-Type": "application/json"},
                payload=payload,
            )

    return {
        "Resource": _FakeResource,
        "TracerProvider": _FakeTracerProvider,
        "SimpleSpanProcessor": _FakeSimpleSpanProcessor,
        "OTLPSpanExporter": lambda endpoint: _BoundExporter(
            collector, endpoint=endpoint
        ),
    }


def _sample_trace() -> ExecutionTrace:
    trace = ExecutionTrace(language="en")
    trace.add_span(
        "retrieval", 12, model="", attributes={"parallax.stage": "retrieval"}
    )
    trace.add_span(
        "judge", 34, prompt_tokens=100, completion_tokens=25,
        cost_usd=0.001, model="fake-model",
    )
    return trace


def run_fake_otel_harness(
    trace: Optional[ExecutionTrace] = None,
    *,
    collector: Optional[FakeOtelCollector] = None,
    service_name: str = "parallax-eval",
    endpoint: str = "http://fake-collector:4318",
) -> Dict[str, Any]:
    """Export ``trace`` through the fake collector and report the payload.

    Always ``real_collector_validated=False``: this validates payload
    shape and export wiring only, never a real collector.
    """
    trace = trace if trace is not None else _sample_trace()
    collector = collector if collector is not None else FakeOtelCollector(
        expected_service_name=service_name or None
    )
    settings_obj = SimpleNamespace(
        OTEL_ENABLED=True,
        OTEL_EXPORTER_OTLP_ENDPOINT=endpoint,
        OTEL_SERVICE_NAME=service_name,
    )
    exported = export_trace(
        trace,
        settings_obj=settings_obj,
        otel_components=fake_otel_components(collector),
    )
    errors: List[str] = []
    for request in collector.requests:
        errors.extend(request["validation"]["errors"])
    if not collector.requests:
        errors.append("fake collector received no requests")
    return {
        "mode": "fake_collector",
        "real_collector_validated": False,
        "exported": exported,
        "endpoint": endpoint,
        "service_name": service_name,
        "request_count": len(collector.requests),
        "span_names": collector.span_names,
        "requests": [
            {
                "method": request["method"],
                "path": request["path"],
                "content_type": request["headers"].get("Content-Type"),
            }
            for request in collector.requests
        ],
        "payloads": collector.payloads,
        "validation": {"valid": exported and not errors, "errors": errors},
        "limitations": [
            "Fake in-memory collector: validates OTLP JSON payload shape "
            "and export wiring only; a real collector was not contacted.",
        ],
    }
