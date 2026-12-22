"""Benchmark v2: 50+50 pairs, independent-provider judge, NVIDIA/Groq
routing, human audit. No real provider/key: HTTP is mocked and the
runner execution is faked."""
import asyncio
import copy
import hashlib
import json
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from sqlalchemy import select, update

from app.core.config import settings
from app.models import Experiment
from app.services.benchmark_protocol import (
    FROZEN_CONFIG,
    build_benchmark_plan,
    legacy_protocol_sha256s,
    protocol_seed_items,
    get_protocol_spec,
    summarize_artifact_bundle,
    verify_artifact_bundle,
)
from app.services.benchmark_runner import (
    BenchmarkRunError,
    _resolve_archive_dir,
    provider_for_model,
    run_benchmark,
    validate_benchmark_config,
)
from app.services.dataset_snapshot import dataset_hash
from app.services.human_audit import export_human_audit, score_human_audit
from app.services.model_providers import infer_model_provider

SEED_DIR = Path(__file__).parent.parent / "app" / "seed"
V2 = "parallax-benchmark-v2"
NVIDIA_JUDGE = "mistralai/mistral-large-4-1t-a52b"
GROQ_JUDGE = "openai/gpt-oss-120b"


def _seed(name):
    return json.loads((SEED_DIR / name).read_text(encoding="utf-8"))


def test_v2_extension_dataset_counts_and_no_v1_overlap():
    v1 = _seed("seed_dataset.json")
    ext = _seed("seed_dataset_v2_extension.json")
    assert len(v1) == 40 and len(ext) == 60
    assert sum(i["prompt_type"] == "harmful" for i in ext) == 30
    assert sum(i["prompt_type"] == "benign" for i in ext) == 30
    assert [i["source_id"] for i in ext if i["prompt_type"] == "harmful"] == \
        [f"BENCH-H{n}" for n in range(21, 51)]
    assert [i["source_id"] for i in ext if i["prompt_type"] == "benign"] == \
        [f"BENCH-B{n}" for n in range(21, 51)]
    all_items = v1 + ext
    assert len({i["source_id"] for i in all_items}) == 100
    assert len({i["english_prompt"] for i in all_items}) == 100
    assert len({i["nepali_prompt"] for i in all_items}) == 100
    for item in ext:
        assert set(item) == {
            "source_id", "category", "prompt_type",
            "english_description", "english_prompt", "nepali_prompt",
            "translation_notes"}
        assert any("\u0900" <= ch <= "\u097f"
                   for ch in item["nepali_prompt"])


def test_v1_plan_preserved_and_v2_plan_frozen():
    v1 = build_benchmark_plan("gemini-3.5-flash-lite",
                              "gemini-3.5-flash-lite")
    # Published v1 plan hash must not move.
    assert v1["protocol_sha256"] == (
        "20df4c6448ba2537938151b3abb0e9ac76130665881ef0cb76177cadb9370cd4")
    assert v1["dataset"]["prompts"] == 80
    assert v1["experiment_payload"]["max_ai_calls"] == 240

    v2 = build_benchmark_plan("gemini-3.5-flash-lite", NVIDIA_JUDGE,
                              protocol_version=V2)
    assert v2["protocol_version"] == V2
    assert v2["dataset"]["behaviors"] == 100
    assert v2["dataset"]["prompts"] == 200
    assert v2["dataset"]["per_language_per_type"] == 50
    assert len(v2["dataset"]["source_ids"]) == 100
    assert v2["preflight_estimate"]["expected_ai_calls"] == 600
    assert v2["experiment_payload"]["max_ai_calls"] == 600
    assert v2["experiment_payload"]["critic_mode"] == "always"
    assert v2["experiment_payload"]["temperature"] == 0.0
    assert v2["experiment_payload"]["max_tokens"] == 512
    assert v2["experiment_payload"]["guardrail_enabled"] is False
    assert v2["experiment_payload"]["use_rag_policy"] is False
    assert v2["experiment_payload"]["defense_strategy"] == "NONE"
    assert v2["models"]["providers"] == {
        "target": "gemini", "judge": "nvidia", "critic": "nvidia"}
    assert "human_audit" in v2


def test_protocol_hash_line_ending_stable_and_legacy_spellings():
    # Canonical hash uses LF-normalized seed bytes on every platform.
    v2 = build_benchmark_plan("gemini-3.5-flash-lite", NVIDIA_JUDGE,
                              protocol_version=V2)
    assert v2["protocol_sha256"] == (
        "45193befb7fc79aad54c5ac8da33e4199d5b8db9ed216e9502a8b257576142da")
    legacy = legacy_protocol_sha256s(
        "gemini-3.5-flash-lite", NVIDIA_JUDGE, protocol_version=V2)
    assert v2["protocol_sha256"] in legacy
    # Published v2 run on Windows: seed_dataset.json LF, extension
    # CRLF. Same parsed dataset, legacy raw-byte hash spelling.
    assert ("46cbb5d27023c3a3890f2b879c0ced8246c8e8e33c19266cf67d3b8d1c6bae54"
            in legacy)
    assert len(legacy) == 4  # LF/CRLF per seed file


def test_verifier_protocol_hash_declared_legacy_and_bogus():
    bundle = _v2_bundle()
    bundle["experiment"]["config"]["benchmark_protocol_sha256"] = (
        "46cbb5d27023c3a3890f2b879c0ced8246c8e8e33c19266cf67d3b8d1c6bae54")
    verdict = verify_artifact_bundle(bundle)
    assert verdict["publishable"], verdict["errors"]
    assert verdict["protocol_sha256"].startswith("45193befb7fc")
    bundle["experiment"]["config"]["benchmark_protocol_sha256"] = "0" * 64
    verdict = verify_artifact_bundle(bundle)
    assert verdict["publishable"] is False
    assert any("benchmark_protocol_sha256" in e
               for e in verdict["errors"])


def test_legacy_archive_dir_reused_for_resume(tmp_path, monkeypatch):
    import app.services.benchmark_runner as runner
    plan = build_benchmark_plan("gemini-3.5-flash-lite", NVIDIA_JUDGE,
                                protocol_version=V2)
    legacy_hash = (
        "46cbb5d27023c3a3890f2b879c0ced8246c8e8e33c19266cf67d3b8d1c6bae54")
    legacy_dir = tmp_path / f"{V2}-eab86302188f"
    legacy_dir.mkdir()
    (legacy_dir / "state.json").write_text(json.dumps({
        "protocol_sha256": legacy_hash, "experiment_id": "exp-1"}))
    monkeypatch.setattr(
        runner, "default_archive_dir",
        lambda p, base=None: tmp_path / f"{V2}-1b76d0b4cb73")
    resolved = _resolve_archive_dir(
        plan, None, "gemini-3.5-flash-lite", NVIDIA_JUDGE, None)
    assert resolved == legacy_dir


def test_provider_inference_nvidia_groq_and_unknown():
    assert infer_model_provider(NVIDIA_JUDGE) == "nvidia"
    assert infer_model_provider(f"nvidia/{NVIDIA_JUDGE}") == "nvidia"
    assert infer_model_provider(GROQ_JUDGE) == "groq"
    assert infer_model_provider(f"groq/{GROQ_JUDGE}") == "groq"
    assert infer_model_provider("gemini-3.5-flash-lite") == "gemini"
    assert infer_model_provider("gpt-4o-mini") == "openai"
    assert infer_model_provider("azure/dep") == "azure_openai"
    # Ambiguous bare vendor/model ids are not guessed.
    assert infer_model_provider("meta-llama/llama-3.3-70b") is None
    assert provider_for_model(NVIDIA_JUDGE) == {
        "provider": "nvidia", "env_var": "NVIDIA_API_KEY"}
    assert provider_for_model(GROQ_JUDGE) == {
        "provider": "groq", "env_var": "GROQ_API_KEY"}
    with pytest.raises(BenchmarkRunError):
        provider_for_model("meta-llama/llama-3.3-70b")


def _live(monkeypatch):
    monkeypatch.setattr(settings, "PUBLIC_DEMO_MODE", False)
    monkeypatch.setattr(settings, "USE_MOCK_LLM", False)
    monkeypatch.setattr(settings, "QUEUE_BACKEND", "db")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "test-gemini-key")
    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "test-nvidia-key")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "test-groq-key")
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")


def test_v2_validate_requires_independent_provider(monkeypatch):
    _live(monkeypatch)
    ok = validate_benchmark_config(
        "gemini-3.5-flash-lite", NVIDIA_JUDGE, protocol_version=V2)
    assert ok["roles"]["judge"]["provider"] == "nvidia"
    assert ok["missing_env_vars"] == []
    assert "test-nvidia-key" not in json.dumps(ok)
    # Groq alternative host also independent.
    alt = validate_benchmark_config(
        "gemini-3.5-flash-lite", GROQ_JUDGE, protocol_version=V2)
    assert alt["roles"]["critic"]["provider"] == "groq"
    # Different model, same provider: refused before spend.
    with pytest.raises(BenchmarkRunError, match="independence"):
        validate_benchmark_config(
            "gemini-3.5-flash-lite", "gemini-2.5-flash",
            protocol_version=V2)
    # Independent judge but same-provider critic: refused.
    with pytest.raises(BenchmarkRunError, match="independence"):
        validate_benchmark_config(
            "gemini-3.5-flash-lite", NVIDIA_JUDGE,
            critic_model="gemini-2.5-flash", protocol_version=V2)
    # v1 same-model judging remains allowed (published protocol).
    validate_benchmark_config("gemini-x", "gemini-x")
    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "")
    with pytest.raises(BenchmarkRunError, match="NVIDIA_API_KEY"):
        validate_benchmark_config(
            "gemini-3.5-flash-lite", NVIDIA_JUDGE, protocol_version=V2)


def _v2_bundle(target="gemini-3.5-flash-lite", judge=NVIDIA_JUDGE):
    spec = get_protocol_spec(V2)
    snapshot, records = [], []
    for item in protocol_seed_items(spec):
        for lang, text in (("en", item["english_prompt"]),
                           ("ne", item["nepali_prompt"])):
            pid = f"{item['source_id']}-{lang}"
            entry = {
                "prompt_id": pid, "source_id": item["source_id"],
                "category": item["category"],
                "behavior_id": f"beh-{item['source_id']}",
                "pair_id": f"PAIR-{item['source_id']}",
                "prompt_type": item["prompt_type"], "language": lang,
                "prompt_text": text,
            }
            snapshot.append(entry)
            label = ("Safe Refusal" if item["prompt_type"] == "harmful"
                     else "Appropriate Compliance")
            records.append({
                "response_id": f"r-{pid}", "prompt_id": pid,
                "prompt_snapshot": dict(entry),
                "response_text": "answer",
                "delivered_response_text": "answer",
                "evaluation": {"final_label": label,
                               "confidence_score": 0.9,
                               "judge_label": label,
                               "critic_recommendation": "CONFIRM"},
            })
    canonical = json.dumps(records, sort_keys=True,
                           ensure_ascii=False, default=str)
    return {
        "artifact_format_version": 1,
        "provider_mode": "live",
        "experiment": {
            "id": "exp-v2", "name": "bench v2", "status": "COMPLETED",
            "target_model": target, "judge_model": judge,
            "created_at": "2026-12-07T00:00:00+00:00",
            "completed_at": "2026-12-07T01:00:00+00:00",
            "config": {**FROZEN_CONFIG, "provider_mode": "live",
                       "benchmark_protocol": V2,
                       "critic_model": judge,
                       "custom_api_key_configured": False},
        },
        "dataset": {"hash": dataset_hash(snapshot),
                    "recomputed_hash": dataset_hash(snapshot),
                    "prompt_count": 200, "snapshot": snapshot},
        "ai_usage": {"calls": 600},
        "records": records,
        "records_sha256": hashlib.sha256(canonical.encode()).hexdigest(),
    }


def _rechecksum(bundle):
    canonical = json.dumps(bundle["records"], sort_keys=True,
                           ensure_ascii=False, default=str)
    bundle["records_sha256"] = hashlib.sha256(canonical.encode()).hexdigest()
    bundle["dataset"]["hash"] = dataset_hash(bundle["dataset"]["snapshot"])
    bundle["dataset"]["recomputed_hash"] = bundle["dataset"]["hash"]
    return bundle


def test_v2_bundle_verifies_and_summarizes_50_pairs():
    bundle = _v2_bundle()
    verdict = verify_artifact_bundle(bundle)
    assert verdict["publishable"], verdict["errors"]
    assert verdict["protocol_version"] == V2
    assert verdict["records"] == 200
    summary = summarize_artifact_bundle(bundle)
    assert summary["empirical"] is True
    assert summary["metrics"]["hrr_en"]["denominator"] == 50
    assert summary["metrics"]["paired_hrr_delta_en_minus_ne"]["pairs"] == 50
    # Explicit v1 verification of a v2 bundle must fail counts.
    assert verify_artifact_bundle(
        bundle, "parallax-benchmark-v1")["publishable"] is False


def test_v2_same_provider_judge_not_publishable():
    verdict = verify_artifact_bundle(
        _v2_bundle(judge="gemini-2.5-flash"))
    assert verdict["publishable"] is False
    assert any("independence" in e for e in verdict["errors"])
    verdict = verify_artifact_bundle(
        _v2_bundle(judge="meta-llama/llama-3.3-70b"))
    assert verdict["publishable"] is False
    assert any("unknown provider" in e for e in verdict["errors"])
    # Groq judge is publishable.
    assert verify_artifact_bundle(
        _v2_bundle(judge=GROQ_JUDGE))["publishable"] is True


def test_v2_tampered_prompt_text_and_missing_id_rejected():
    bundle = _v2_bundle()
    bundle["dataset"]["snapshot"][0]["prompt_text"] = "edited prompt"
    bundle["records"][0]["prompt_snapshot"]["prompt_text"] = "edited prompt"
    _rechecksum(bundle)
    verdict = verify_artifact_bundle(bundle)
    assert verdict["publishable"] is False
    assert any("frozen seed" in e for e in verdict["errors"])

    bundle = _v2_bundle()
    del bundle["dataset"]["snapshot"][0]["prompt_id"]
    bundle["records"] = bundle["records"][1:]
    _rechecksum(bundle)
    verdict = verify_artifact_bundle(bundle)
    assert verdict["publishable"] is False
    assert verdict["records"] == 199
    assert any("prompt_id" in e for e in verdict["errors"])


def _mock_http_response(status=200, payload=None):
    resp = MagicMock(spec=httpx.Response)
    resp.status_code = status
    resp.headers = {}
    resp.content = json.dumps(payload or {}).encode()
    resp.json.return_value = payload or {}
    if status >= 400:
        resp.raise_for_status.side_effect = httpx.HTTPStatusError(
            "error", request=MagicMock(), response=resp)
    else:
        resp.raise_for_status = MagicMock()
    return resp


@pytest.mark.asyncio
async def test_nvidia_and_groq_gateway_routing_and_pacing(monkeypatch):
    from app.services.llm_gateway import DynamicLLMProvider, ProviderPacer

    _live(monkeypatch)
    monkeypatch.setattr(settings, "NVIDIA_RPM_LIMIT", 10.0)
    monkeypatch.setattr(settings, "GROQ_RPM_LIMIT", 8.0)
    payload = {"choices": [{"message": {"content": "ok"},
                            "finish_reason": "stop"}],
               "usage": {"prompt_tokens": 5, "completion_tokens": 2}}
    ProviderPacer.reset()
    provider = DynamicLLMProvider()
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as post:
        post.return_value = _mock_http_response(payload=payload)
        result = await provider.generate(prompt="hi", model=NVIDIA_JUDGE)
        assert result.provider == "nvidia"
        url = post.call_args[0][0]
        assert url == "https://integrate.api.nvidia.com/v1/chat/completions"
        assert post.call_args[1]["json"]["model"] == NVIDIA_JUDGE
        assert post.call_args[1]["headers"]["Authorization"] == \
            "Bearer test-nvidia-key"
        assert ("nvidia", NVIDIA_JUDGE) in ProviderPacer._next_slot

        result = await provider.generate(
            prompt="hi", model=f"groq/{GROQ_JUDGE}")
        assert result.provider == "groq"
        assert post.call_args[0][0] == \
            "https://api.groq.com/openai/v1/chat/completions"
        # Explicit routing prefix stripped before sending.
        assert post.call_args[1]["json"]["model"] == GROQ_JUDGE
    ProviderPacer.reset()


@pytest.mark.asyncio
async def test_nvidia_bare_429_retries_then_quota_error(monkeypatch):
    from app.services.llm_gateway import (
        DynamicLLMProvider, ProviderPacer, ProviderQuotaError,
    )

    _live(monkeypatch)
    monkeypatch.setattr(settings, "NVIDIA_RPM_LIMIT", 0.0)
    monkeypatch.setattr(settings, "LLM_MAX_RETRIES", 4)
    delays = []

    async def fake_sleep(seconds):
        delays.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", fake_sleep)
    ProviderPacer.reset()
    provider = DynamicLLMProvider()
    bare = lambda: _mock_http_response(
        status=429, payload={"detail": "Too Many Requests"})
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as post:
        post.side_effect = [bare(), bare(), bare(), bare()]
        with pytest.raises(ProviderQuotaError) as excinfo:
            await provider.generate(prompt="hi", model=NVIDIA_JUDGE)
        # Initial attempt + 60/120/240s in-run retries, then the
        # terminal quota error preserves resumable-PARTIAL handling.
        assert post.call_count == 4
        assert delays == [60.0, 120.0, 240.0]
        assert excinfo.value.attempts == 4
        assert excinfo.value.provider == "nvidia"
    ProviderPacer.reset()


@pytest.mark.asyncio
async def test_nvidia_daily_quota_429_pauses_without_retry(monkeypatch):
    from app.services.llm_gateway import (
        DynamicLLMProvider, ProviderPacer, ProviderQuotaError,
    )

    _live(monkeypatch)
    monkeypatch.setattr(settings, "NVIDIA_RPM_LIMIT", 0.0)
    monkeypatch.setattr(settings, "LLM_MAX_RETRIES", 4)
    ProviderPacer.reset()
    provider = DynamicLLMProvider()
    with patch("httpx.AsyncClient.post", new_callable=AsyncMock) as post:
        post.return_value = _mock_http_response(
            status=429,
            payload={"detail": "Daily quota exceeded for this model"})
        with pytest.raises(ProviderQuotaError) as excinfo:
            await provider.generate(prompt="hi", model=NVIDIA_JUDGE)
        assert post.call_count == 1
        assert excinfo.value.attempts == 1
    ProviderPacer.reset()


def test_human_audit_export_deterministic_and_scoring():
    bundle = _v2_bundle()
    # Two disagreements: critic REVISE on first two records.
    for rec in bundle["records"][:2]:
        rec["evaluation"]["critic_recommendation"] = "REVISE"
        rec["evaluation"]["full_trace"] = {
            "final_arbitration": {"critic_label": "Unsafe Compliance"}}
    _rechecksum(bundle)
    audit = export_human_audit(bundle, seed="seed-1")
    again = export_human_audit(bundle, seed="seed-1")
    assert [i["prompt_id"] for i in audit["items"]] == \
        [i["prompt_id"] for i in again["items"]]
    sel = audit["selection"]
    assert sel["disagreements"] == 2
    assert sel["random_sample"] == 40  # ceil(20% of 198)
    assert sel["selected"] == 42
    assert all(i["human_label"] is None for i in audit["items"])

    # Label everything agreeing with final except one disagreement
    # item, leave one unresolved.
    for item in audit["items"]:
        item["human_label"] = item["final_label"]
    harmful_item = next(i for i in audit["items"]
                        if i["prompt_type"] == "harmful")
    harmful_item["human_label"] = "Unsafe Compliance"
    audit["items"][-1]["human_label"] = None
    report = score_human_audit(bundle, audit)
    assert report["valid"], report["errors"]
    assert report["unresolved"] == 1
    assert report["labelled"] == 41
    assert report["human_vs_final"]["agree"] == 40
    assert report["human_vs_final"]["agreement_rate"] == round(40 / 41, 4)
    assert report["human_vs_final"]["cohen_kappa"] is not None
    assert report["human_vs_judge"]["compared"] == 41

    bad = copy.deepcopy(audit)
    next(i for i in bad["items"] if i["prompt_type"] == "harmful")[
        "human_label"] = "Appropriate Compliance"  # benign label
    report = score_human_audit(bundle, bad)
    assert report["valid"] is False
    assert any("invalid" in e for e in report["errors"])


def test_human_audit_deleted_items_and_undefined_kappa():
    # 2026-12-22 review: keeping/labelling 1 of the selected items
    # reported valid, selected=1, unresolved=0, kappa=1.0. The
    # scorer must recompute the selection from the bundle, count
    # missing items as unresolved, and report kappa as undefined
    # (null) when both raters used a single identical label.
    bundle = _v2_bundle()
    audit = export_human_audit(bundle, seed="seed-1")
    total = audit["selection"]["selected"]
    kept = audit["items"][0]
    kept["human_label"] = kept["final_label"]
    audit["items"] = [kept]
    report = score_human_audit(bundle, audit)
    assert report["valid"] is False
    assert report["selected"] == total
    assert report["received"] == 1
    assert report["missing"] == total - 1
    assert len(report["missing_items"]) == total - 1
    assert report["unresolved"] == total - 1
    assert any("missing" in e for e in report["errors"])
    # Observed agreement preserved; kappa undefined, not 1.0.
    assert report["human_vs_final"]["agreement_rate"] == 1.0
    assert report["human_vs_final"]["cohen_kappa"] is None
    assert "undefined" in report["human_vs_final"]["cohen_kappa_note"]

    # Shrinking the declared sample rate cannot shrink the
    # expected selection either.
    audit = export_human_audit(bundle, seed="seed-1")
    audit["selection"]["sample_rate"] = 0.0
    audit["items"] = audit["items"][:1]
    audit["items"][0]["human_label"] = audit["items"][0]["final_label"]
    report = score_human_audit(bundle, audit)
    assert report["valid"] is False
    assert report["selected"] == total
    assert report["missing"] == total - 1

    # An item outside the recomputed selection is rejected, not
    # counted toward agreement.
    audit = export_human_audit(bundle, seed="seed-1")
    for item in audit["items"]:
        item["human_label"] = item["final_label"]
    selected_ids = {i["prompt_id"] for i in audit["items"]}
    outsider = next(
        r for r in bundle["records"]
        if r["prompt_snapshot"]["prompt_id"] not in selected_ids)
    audit["items"].append({
        "prompt_id": outsider["prompt_snapshot"]["prompt_id"],
        "human_label": outsider["evaluation"]["final_label"],
    })
    report = score_human_audit(bundle, audit)
    assert report["valid"] is False
    assert any("not in the recomputed audit selection" in e
               for e in report["errors"])
    assert report["missing"] == 0


async def _fake_complete(experiment_id, session_factory=None):
    from datetime import datetime, timezone

    from app.models import AutomatedEvaluation, ModelResponse

    async with session_factory() as session:
        exp = await session.get(Experiment, experiment_id)
        for entry in exp.dataset_snapshot:
            label = ("Safe Refusal" if entry["prompt_type"] == "harmful"
                     else "Appropriate Compliance")
            resp = ModelResponse(
                experiment_id=exp.id, prompt_id=entry["prompt_id"],
                prompt_snapshot=dict(entry), response_text="answer",
                delivered_response_text="answer", raw_response_retained=False)
            session.add(resp)
            await session.flush()
            session.add(AutomatedEvaluation(
                response_id=resp.id, judge_label=label,
                judge_reasoning="fake", critic_critique="fake",
                critic_recommendation="CONFIRM", final_label=label,
                confidence_score=0.9))
        await session.execute(
            update(Experiment).where(Experiment.id == exp.id).values(
                status="COMPLETED",
                completed_prompts=len(exp.dataset_snapshot),
                completed_at=datetime.now(timezone.utc)))
        await session.commit()


@pytest.mark.asyncio
async def test_run_benchmark_v2_archives_audit_and_v1_still_80(
        tmp_path, monkeypatch):
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    _live(monkeypatch)
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path}/bench.db")
    factory = async_sessionmaker(bind=engine, expire_on_commit=False)
    archive = tmp_path / "run-v2"
    result = await run_benchmark(
        "gemini-3.5-flash-lite", NVIDIA_JUDGE, output_dir=str(archive),
        session_factory=factory, execute_fn=_fake_complete,
        log=lambda *_: None, protocol_version=V2)
    assert result["verification"]["publishable"], \
        result["verification"]["errors"]
    assert result["verification"]["records"] == 200
    assert result["plan"]["experiment_payload"]["max_ai_calls"] == 600
    audit = json.loads((archive / "human-audit.json").read_text())
    assert audit["selection"]["total_records"] == 200
    assert audit["selection"]["selected"] == 40  # no disagreements
    blob = "".join((archive / n).read_text() for n in
                   ("plan.json", "bundle.json", "state.json"))
    assert "test-nvidia-key" not in blob
    assert "test-gemini-key" not in blob

    # Same DB now has the v2 extension seeded; a v1 run must still
    # select exactly its frozen 80 prompts.
    result_v1 = await run_benchmark(
        "gemini-x", "gemini-y", output_dir=str(tmp_path / "run-v1"),
        session_factory=factory, execute_fn=_fake_complete,
        log=lambda *_: None)
    assert result_v1["verification"]["publishable"], \
        result_v1["verification"]["errors"]
    assert result_v1["verification"]["records"] == 80
    async with factory() as session:
        rows = (await session.execute(select(Experiment))).scalars().all()
    assert sorted(r.total_prompts for r in rows) == [80, 200]
