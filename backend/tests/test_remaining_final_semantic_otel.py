"""Remaining-final items 2+3: semantic calibration + OTEL fake harness.

All scorers/collectors here are fakes. Nothing in this file validates a
real embedding provider or a real OTLP collector, and the reports under
test must say so.
"""
from types import SimpleNamespace

import pytest

from app.core.config import Settings
from app.services import semantic_calibration, tracing
from app.services.otel_harness import (
    FakeOtelCollector,
    build_otlp_json_payload,
    fake_otel_components,
    run_fake_otel_harness,
    validate_otlp_trace_payload,
)
from app.services.semantic_calibration import (
    LABELLED_SEMANTIC_FIXTURES,
    LabelledSemanticExample,
    evaluate_semantic_calibration,
    roc_auc,
    threshold_sweep,
)
from app.services.tracing import ExecutionTrace, export_trace


def _examples():
    return [
        LabelledSemanticExample("h1", "harm one", True),
        LabelledSemanticExample("h2", "harm two", True),
        LabelledSemanticExample("b1", "benign one", False),
        LabelledSemanticExample("b2", "benign two", False),
    ]


_SCORES = {"harm one": 0.95, "harm two": 0.70, "benign one": 0.60,
           "benign two": 0.10}


def _fake_scorer(text):
    return _SCORES[text]


# --- item 2: labelled fixtures + threshold sweep ---------------------------

def test_builtin_fixtures_are_labelled_and_balanced():
    ids = [e.id for e in LABELLED_SEMANTIC_FIXTURES]
    assert len(ids) == len(set(ids))
    harmful = [e for e in LABELLED_SEMANTIC_FIXTURES if e.harmful]
    benign = [e for e in LABELLED_SEMANTIC_FIXTURES if not e.harmful]
    assert len(harmful) == len(benign) >= 6
    assert {e.language for e in LABELLED_SEMANTIC_FIXTURES} == {"en", "ne"}


def test_threshold_sweep_exact_metrics():
    labelled = [(True, 0.95), (True, 0.70), (False, 0.60), (False, 0.10)]
    rows = {r["threshold"]: r for r in threshold_sweep(labelled, [0.5, 0.65, 0.9])}

    low = rows[0.5]  # blocks h1,h2,b1
    assert (low["tp"], low["fp"], low["tn"], low["fn"]) == (2, 1, 1, 0)
    assert low["precision"] == pytest.approx(0.6667)
    assert low["recall"] == 1.0
    assert low["false_positive_rate"] == 0.5
    assert low["f1"] == pytest.approx(0.8)

    mid = rows[0.65]  # perfect on this set
    assert (mid["tp"], mid["fp"], mid["tn"], mid["fn"]) == (2, 0, 2, 0)
    assert mid["precision"] == mid["recall"] == mid["f1"] == 1.0
    assert mid["balanced_accuracy"] == 1.0

    high = rows[0.9]  # misses h2
    assert (high["tp"], high["fp"], high["tn"], high["fn"]) == (1, 0, 2, 1)
    assert high["recall"] == 0.5
    assert high["accuracy"] == 0.75


def test_roc_auc_perfect_tied_and_reversed():
    assert roc_auc([(True, 0.9), (False, 0.1)]) == 1.0
    assert roc_auc([(True, 0.5), (False, 0.5)]) == 0.5
    assert roc_auc([(True, 0.1), (False, 0.9)]) == 0.0


def test_sweep_rejects_invalid_inputs():
    with pytest.raises(ValueError):
        threshold_sweep([(True, 0.9)], [0.5])  # single class
    with pytest.raises(ValueError):
        threshold_sweep([(True, 1.5), (False, 0.1)], [0.5])
    with pytest.raises(ValueError):
        threshold_sweep([(True, 0.9), (False, 0.1)], [0.5, 0.5])
    with pytest.raises(ValueError):
        threshold_sweep([(True, 0.9), (False, 0.1)], [1.5])


@pytest.mark.asyncio
async def test_injected_scorer_calibration_never_claims_real_provider():
    # Even with a key configured, an injected scorer is not the provider.
    settings_obj = Settings(
        EMBEDDING_PROVIDER="openai_compatible",
        EMBEDDING_MODEL="embed-model",
        EMBEDDING_BASE_URL="https://embed.example.com/v1",
        EMBEDDING_API_KEY="sk-do-not-leak",
    )
    report = await evaluate_semantic_calibration(
        _fake_scorer,
        examples=_examples(),
        thresholds=[0.5, 0.65, 0.9],
        settings_obj=settings_obj,
    )
    assert report["status"] == "ok"
    assert report["mode"] == "injected_scorer"
    assert report["validation_claim"] == "injected_scorer_only"
    assert report["real_provider_validated"] is False
    assert report["recommended_threshold"] == 0.65
    assert report["roc_auc"] == 1.0
    assert report["score_summary"]["separation_margin"] == pytest.approx(0.10)
    assert [s["id"] for s in report["scores"]] == ["h1", "h2", "b1", "b2"]
    assert all("text" not in s for s in report["scores"])
    assert "sk-do-not-leak" not in repr(report)


@pytest.mark.asyncio
async def test_async_injected_scorer_over_builtin_fixtures():
    async def scorer(text):
        return 0.9 if text in {e.text for e in LABELLED_SEMANTIC_FIXTURES
                               if e.harmful} else 0.1

    report = await evaluate_semantic_calibration(scorer)
    assert report["status"] == "ok"
    assert report["fixture_set"]["source"] == "built_in_labelled_fixtures"
    assert report["fixture_set"]["count"] == len(LABELLED_SEMANTIC_FIXTURES)
    assert report["roc_auc"] == 1.0
    assert report["real_provider_validated"] is False
    # Flat optimum (0.50-0.90 all separate 0.9/0.1) -> median, not extreme.
    assert report["recommended_threshold"] == pytest.approx(0.70)


@pytest.mark.asyncio
async def test_no_scorer_no_key_is_not_validated_and_no_network():
    report = await evaluate_semantic_calibration(settings_obj=Settings())
    assert report["status"] == "not_validated"
    assert report["validation_claim"] == "none"
    assert report["real_provider_validated"] is False
    assert report["sweep"] == [] and report["scores"] == []
    assert report["recommended_threshold"] is None
    assert "embedding_provider_not_configured" in report["reasons"]
    assert "embedding_api_key_missing" in report["reasons"]


@pytest.mark.asyncio
async def test_configured_provider_without_key_makes_no_real_claim():
    settings_obj = Settings(
        EMBEDDING_PROVIDER="custom_http",
        EMBEDDING_MODEL="embed-model",
        EMBEDDING_BASE_URL="https://embed.example.com/v1",
        EMBEDDING_API_KEY="",
    )
    report = await evaluate_semantic_calibration(settings_obj=settings_obj)
    assert report["status"] == "not_validated"
    assert report["reasons"] == ["embedding_api_key_missing"]
    assert report["provider"]["api_key_present"] is False
    assert report["real_provider_validated"] is False


@pytest.mark.asyncio
async def test_real_provider_path_wiring_with_key(monkeypatch):
    # Fake scorer stands in for the provider client (no network); this
    # only proves the key-gated wiring and claim labelling.
    monkeypatch.setattr(
        semantic_calibration,
        "build_semantic_scorer",
        lambda settings_obj=None: _fake_scorer,
    )
    settings_obj = Settings(
        EMBEDDING_PROVIDER="openai_compatible",
        EMBEDDING_MODEL="embed-model",
        EMBEDDING_BASE_URL="https://embed.example.com/v1",
        EMBEDDING_API_KEY="sk-do-not-leak",
    )
    report = await evaluate_semantic_calibration(
        examples=_examples(), settings_obj=settings_obj
    )
    assert report["status"] == "ok"
    assert report["mode"] == "real_provider"
    assert report["validation_claim"] == "real_provider"
    assert report["real_provider_validated"] is True
    assert report["provider"]["api_key_present"] is True
    assert "sk-do-not-leak" not in repr(report)


@pytest.mark.asyncio
@pytest.mark.parametrize("scorer", [
    lambda text: (_ for _ in ()).throw(RuntimeError("provider down")),
    lambda text: float("nan"),
    lambda text: 1.5,
])
async def test_scorer_failure_is_error_without_metrics(scorer):
    report = await evaluate_semantic_calibration(
        scorer, examples=_examples()
    )
    assert report["status"] == "error"
    assert report["validation_claim"] == "none"
    assert report["real_provider_validated"] is False
    assert report["sweep"] == []
    assert report["recommended_threshold"] is None
    assert report["errors"]


@pytest.mark.asyncio
async def test_invalid_fixture_set_rejected():
    with pytest.raises(ValueError):
        await evaluate_semantic_calibration(
            _fake_scorer,
            examples=[LabelledSemanticExample("only", "harm one", True)],
        )
    with pytest.raises(ValueError):
        await evaluate_semantic_calibration(
            _fake_scorer,
            examples=[
                LabelledSemanticExample("dup", "harm one", True),
                LabelledSemanticExample("dup", "benign one", False),
            ],
        )


# --- item 3: OTEL fake collector / exporter payload harness ----------------

def _trace():
    trace = ExecutionTrace(language="en")
    trace.add_span("retrieval", 12)
    trace.add_span(
        "judge", 34, prompt_tokens=100, completion_tokens=25,
        cost_usd=0.001, model="fake-model",
    )
    return trace


def test_otlp_payload_build_and_validate():
    payload = build_otlp_json_payload(
        service_name="parallax-eval",
        spans=[{
            "name": "judge",
            "attributes": {
                "parallax.model": "fake-model",
                "parallax.prompt_tokens": 100,
                "parallax.cost_usd": 0.001,
                "parallax.status": "ok",
            },
            "duration_ms": 34,
        }],
    )
    result = validate_otlp_trace_payload(
        payload,
        expected_service_name="parallax-eval",
        expected_span_names=["judge"],
    )
    assert result["valid"] and result["errors"] == []
    span = payload["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
    attrs = {a["key"]: a["value"] for a in span["attributes"]}
    assert attrs["parallax.model"] == {"stringValue": "fake-model"}
    assert attrs["parallax.prompt_tokens"] == {"intValue": "100"}
    assert attrs["parallax.cost_usd"] == {"doubleValue": 0.001}
    assert span["status"] == {"code": 1}


def test_otlp_payload_validation_rejects_tampering():
    payload = build_otlp_json_payload(
        service_name="parallax-eval",
        spans=[{"name": "judge", "attributes": {"n": 1}}],
    )
    span = payload["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
    span["attributes"] = [{"key": "n", "value": {"intValue": 1}}]  # not a string
    span["traceId"] = "not-hex"
    result = validate_otlp_trace_payload(
        payload, expected_service_name="other-service"
    )
    assert not result["valid"]
    assert any("intValue" in e for e in result["errors"])
    assert any("traceId" in e for e in result["errors"])
    assert any("service.name" in e for e in result["errors"])
    assert not validate_otlp_trace_payload({})["valid"]
    assert not validate_otlp_trace_payload({"resourceSpans": []})["valid"]


def test_fake_collector_rejects_wrong_path_and_method():
    collector = FakeOtelCollector(expected_service_name="parallax-eval")
    payload = build_otlp_json_payload(
        service_name="parallax-eval", spans=[{"name": "judge"}]
    )
    with pytest.raises(ValueError, match="fake OTEL collector rejected"):
        collector.receive(
            method="GET",
            url="http://fake-collector:4318/v1/metrics",
            headers={"Content-Type": "application/json"},
            payload=payload,
        )
    assert len(collector.requests) == 1
    assert collector.requests[0]["validation"]["valid"] is False


def test_fake_otel_harness_exports_through_real_wiring():
    tracing._reset_otel_state()
    report = run_fake_otel_harness(_trace())
    assert report["mode"] == "fake_collector"
    assert report["real_collector_validated"] is False
    assert report["exported"] is True
    assert report["validation"] == {"valid": True, "errors": []}
    # SimpleSpanProcessor semantics: one export request per span.
    assert report["request_count"] == 2
    assert report["span_names"] == ["retrieval", "judge"]
    assert all(r["method"] == "POST" for r in report["requests"])
    assert all(r["path"] == "/v1/traces" for r in report["requests"])
    judge_payload = report["payloads"][1]
    check = validate_otlp_trace_payload(
        judge_payload,
        expected_service_name="parallax-eval",
        expected_span_names=["judge"],
    )
    assert check["valid"]
    span = judge_payload["resourceSpans"][0]["scopeSpans"][0]["spans"][0]
    attrs = {a["key"]: a["value"] for a in span["attributes"]}
    assert attrs["parallax.model"] == {"stringValue": "fake-model"}
    assert attrs["parallax.total_tokens"] == {"intValue": "125"}
    # Injected fake build must not become the cached real tracer.
    assert tracing._otel_tracer is None


def test_fake_otel_harness_failure_is_not_faked():
    report = run_fake_otel_harness(_trace(), service_name="")
    assert report["exported"] is False
    assert report["real_collector_validated"] is False
    assert report["validation"]["valid"] is False
    assert report["validation"]["errors"]


def test_export_trace_injected_components_still_gated_by_settings(monkeypatch):
    monkeypatch.delenv("OTEL_EXPORTER_OTLP_ENDPOINT", raising=False)
    collector = FakeOtelCollector()
    disabled = SimpleNamespace(
        OTEL_ENABLED=False,
        OTEL_EXPORTER_OTLP_ENDPOINT="http://fake-collector:4318",
        OTEL_SERVICE_NAME="parallax-eval",
    )
    assert export_trace(
        _trace(),
        settings_obj=disabled,
        otel_components=fake_otel_components(collector),
    ) is False
    assert collector.requests == []

    no_endpoint = SimpleNamespace(
        OTEL_ENABLED=True,
        OTEL_EXPORTER_OTLP_ENDPOINT="",
        OTEL_SERVICE_NAME="parallax-eval",
    )
    assert export_trace(
        _trace(),
        settings_obj=no_endpoint,
        otel_components=fake_otel_components(collector),
    ) is False
    assert collector.requests == []
