"""Real-service integration tests: Redis, OTEL export, embedding HTTP.

These complement the fake-based unit tests (injected Redis client, fake
OTEL collector harness, mocked embedding transport) by exercising the
real wire paths:

* Redis queue transport against a real Redis server. Runs only when
  ``TEST_REDIS_URL`` (preferred) or ``REDIS_URL`` is set in the test
  environment and the optional ``redis`` package is installed;
  otherwise it skips cleanly. ``TEST_REDIS_URL`` exists because
  ``tests/conftest.py`` deliberately clears ``REDIS_URL`` for the
  hermetic unit suite, so CI sets ``TEST_REDIS_URL`` (and ``REDIS_URL``
  for completeness) pointing at its Redis service container.
* OTEL export through the real optional SDK/OTLP-HTTP exporter to a
  real local HTTP collector endpoint (a stdlib HTTP server on an
  ephemeral loopback port). Skips when the optional SDK is absent.
* Embedding provider against a local fake HTTP server over a real
  socket, verifying the request shape, response/usage parsing, and
  that the API key only ever travels in the Authorization header.

Set ``PARALLAX_REQUIRE_REAL_SERVICE_INTEGRATION=1`` (the CI
integration job does) to turn the Redis/OTEL skips into failures, so
a misconfigured CI job cannot silently skip the very services it
exists to verify. No test here talks to anything beyond loopback /
the configured test Redis.
"""
import asyncio
import importlib
import json
import os
import threading
import time
import uuid
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

import pytest

from app.services import tracing
from app.services.retrieval.embedding_provider import (
    EmbeddingProviderError,
    OpenAICompatibleEmbeddingProvider,
)
from app.services.tracing import ExecutionTrace, export_trace
from app.services.worker_supervisor import RedisQueueBackend, WorkerSupervisor


def _require_real_services() -> bool:
    return os.environ.get(
        "PARALLAX_REQUIRE_REAL_SERVICE_INTEGRATION", ""
    ).strip().lower() in {"1", "true", "yes"}


def _skip_or_fail(reason: str):
    """Skip locally; fail when CI promised the real service is present."""
    if _require_real_services():
        pytest.fail(
            f"{reason} (PARALLAX_REQUIRE_REAL_SERVICE_INTEGRATION is set, "
            "so this must not skip)"
        )
    pytest.skip(reason)


# --- local HTTP server helper ----------------------------------------------


class _RecordingHandler(BaseHTTPRequestHandler):
    """Records each POST and answers via ``server.responder(record)``.

    The responder returns ``(status, body_bytes, content_type)``.
    """

    def do_POST(self):  # noqa: N802 (stdlib handler naming)
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        record = {
            "method": "POST",
            "path": self.path,
            "headers": {k.lower(): v for k, v in self.headers.items()},
            "body": body,
        }
        self.server.records.append(record)
        status, payload, content_type = self.server.responder(record)
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        if payload:
            self.wfile.write(payload)

    def log_message(self, format, *args):  # keep test output clean
        pass


@contextmanager
def _local_http_server(responder):
    """Yield (base_url, records) for a loopback server on a free port."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _RecordingHandler)
    server.daemon_threads = True
    server.records = []
    server.responder = responder
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", server.records
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


# --- Redis queue transport (real server) ------------------------------------


@pytest.mark.asyncio
async def test_redis_queue_transport_against_real_redis():
    redis_url = (
        os.environ.get("TEST_REDIS_URL", "").strip()
        or os.environ.get("REDIS_URL", "").strip()
    )
    if not redis_url:
        _skip_or_fail(
            "TEST_REDIS_URL/REDIS_URL not set; real Redis integration "
            "test requires a test Redis (CI provides a service container)"
        )
    try:
        redis_asyncio = importlib.import_module("redis.asyncio")
    except ImportError:
        _skip_or_fail(
            "optional redis package not installed "
            "(backend/requirements-redis.txt)"
        )

    # Unique key/ids: never touch another run's or the app's queue.
    queue_key = f"parallax:test:integration:{uuid.uuid4().hex}"
    first_id = f"exp-integration-{uuid.uuid4().hex}"
    second_id = f"exp-integration-{uuid.uuid4().hex}"
    loop_id = f"exp-integration-{uuid.uuid4().hex}"
    transient_sentinel = "transient-key-must-not-enter-redis"

    supervisor = WorkerSupervisor()
    backend = RedisQueueBackend(
        redis_url,
        supervisor_instance=supervisor,
        queue_key=queue_key,
        block_timeout_seconds=1.0,
    )
    inspector = redis_asyncio.from_url(redis_url, decode_responses=True)
    try:
        # Real PING through the backend's own client construction.
        await asyncio.wait_for(backend.ensure_available(), timeout=10)

        supervisor.register_transient_key(first_id, transient_sentinel)
        await backend.enqueue(first_id)
        await backend.enqueue(second_id)

        # Only experiment ids travel through Redis -- never the key.
        queued = await inspector.lrange(queue_key, 0, -1)
        assert queued == [first_id, second_id]
        assert transient_sentinel not in repr(queued)

        calls = []

        async def runner(exp_id, session_factory=None,
                         custom_api_key=None, recovered=False):
            calls.append((exp_id, custom_api_key, recovered))

        started = await backend.run_once(object(), runner)
        assert started == 2
        # FIFO order; the transient key is handed over in-process only.
        assert calls == [
            (first_id, transient_sentinel, True),
            (second_id, None, True),
        ]
        assert await backend.run_once(object(), runner) == 0
        assert await inspector.lrange(queue_key, 0, -1) == []

        # The blocking BLPOP worker loop against the real server.
        await backend.enqueue(loop_id)
        done = asyncio.Event()
        loop_calls = []

        async def loop_runner(exp_id, **kwargs):
            loop_calls.append(exp_id)
            done.set()

        backend.start_loop(object(), loop_runner)
        try:
            await asyncio.wait_for(done.wait(), timeout=10)
        finally:
            await backend.stop_loop()
        assert loop_calls == [loop_id]
    finally:
        try:
            await inspector.delete(queue_key)
        finally:
            aclose = getattr(inspector, "aclose", None) or inspector.close
            result = aclose()
            if asyncio.iscoroutine(result):
                await result
            await backend.stop_loop()


# --- OTEL export (real SDK -> local HTTP collector) -------------------------


def test_otel_export_to_local_http_collector(monkeypatch):
    for module in (
        "opentelemetry.sdk.trace",
        "opentelemetry.exporter.otlp.proto.http.trace_exporter",
    ):
        try:
            importlib.import_module(module)
        except ImportError:
            _skip_or_fail(
                "optional OpenTelemetry SDK/OTLP exporter not installed "
                "(backend/requirements-otel.txt)"
            )

    # Hermetic exporter env: no ambient endpoint/headers/proxy may
    # redirect or authenticate this loopback export.
    for var in (
        "OTEL_EXPORTER_OTLP_ENDPOINT",
        "OTEL_EXPORTER_OTLP_TRACES_ENDPOINT",
        "OTEL_EXPORTER_OTLP_HEADERS",
        "OTEL_EXPORTER_OTLP_TRACES_HEADERS",
        "http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY",
        "all_proxy", "ALL_PROXY",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")

    def collector(record):
        # OTLP/HTTP success: 200 with an (empty) partial-success body.
        return 200, b"", "application/x-protobuf"

    service_name = "parallax-eval-integration-test"
    trace = ExecutionTrace(language="en")
    trace.add_span(
        "integration-judge", 34,
        prompt_tokens=100, completion_tokens=25,
        cost_usd=0.001, model="integration-model",
    )

    with _local_http_server(collector) as (base_url, records):
        settings_obj = SimpleNamespace(
            OTEL_ENABLED=True,
            # App wiring appends /v1/traces to the collector base URL.
            OTEL_EXPORTER_OTLP_ENDPOINT=base_url,
            OTEL_SERVICE_NAME=service_name,
        )
        # The real tracer is cached process-wide; never let this
        # loopback endpoint leak into other tests (or vice versa).
        tracing._reset_otel_state()
        try:
            exported = export_trace(trace, settings_obj=settings_obj)
        finally:
            tracing._reset_otel_state()

        # SimpleSpanProcessor exports synchronously on span end, but
        # allow a brief settle window for the server thread.
        deadline = time.monotonic() + 5
        while not records and time.monotonic() < deadline:
            time.sleep(0.05)

    assert exported is True
    # export_trace's boolean alone does not prove delivery (the SDK
    # swallows exporter HTTP failures); the collector request does.
    assert len(records) == 1
    record = records[0]
    assert record["method"] == "POST"
    assert record["path"] == "/v1/traces"
    assert record["headers"].get("content-type", "").startswith(
        "application/x-protobuf"
    )
    assert "authorization" not in record["headers"]
    # Protobuf payload carries the resource/span/attribute strings.
    assert service_name.encode() in record["body"]
    assert b"integration-judge" in record["body"]
    assert b"integration-model" in record["body"]
    assert trace.trace_id.encode() in record["body"]


# --- Embedding provider (local fake HTTP server, real socket) ---------------


def test_embedding_provider_against_local_http_server():
    sentinel_key = "test-embedding-key-sentinel"
    state = {"fail": False}

    def embeddings_endpoint(record):
        if state["fail"]:
            # Even a provider body echoing the key must not leak into
            # the raised error.
            body = json.dumps(
                {"error": f"bad key {sentinel_key}"}
            ).encode()
            return 500, body, "application/json"
        payload = {
            "object": "list",
            "model": "integration-embed-model",
            # Deliberately out of order: provider must honour index.
            "data": [
                {"object": "embedding", "index": 1,
                 "embedding": [0.0, 1.0]},
                {"object": "embedding", "index": 0,
                 "embedding": [1.0, 0.0]},
            ],
            "usage": {
                "prompt_tokens": 7,
                "total_tokens": 7,
                "completion_tokens": 0,
            },
        }
        return 200, json.dumps(payload).encode(), "application/json"

    with _local_http_server(embeddings_endpoint) as (base_url, records):
        provider = OpenAICompatibleEmbeddingProvider(
            base_url=f"{base_url}/v1",
            model="integration-embed-model",
            api_key=sentinel_key,
            timeout_seconds=5.0,
            environment="development",
        )
        try:
            vectors, usage = provider.embed_with_usage(["alpha", "beta"])

            assert vectors == [[1.0, 0.0], [0.0, 1.0]]
            assert usage == {"prompt_tokens": 7, "total_tokens": 7}
            assert sentinel_key not in repr(provider)
            assert sentinel_key not in repr((vectors, usage))

            assert len(records) == 1
            request = records[0]
            assert request["method"] == "POST"
            assert request["path"] == "/v1/embeddings"
            assert request["headers"].get("authorization") == (
                f"Bearer {sentinel_key}"
            )
            assert request["headers"].get("content-type", "").startswith(
                "application/json"
            )
            # The key travels only in the header, never in the body.
            assert sentinel_key.encode() not in request["body"]
            assert json.loads(request["body"]) == {
                "model": "integration-embed-model",
                "input": ["alpha", "beta"],
            }

            state["fail"] = True
            with pytest.raises(EmbeddingProviderError) as excinfo:
                provider.embed(["alpha"])
            assert "HTTP 500" in str(excinfo.value)
            assert sentinel_key not in str(excinfo.value)
            assert sentinel_key not in repr(excinfo.value)
        finally:
            provider.close()
