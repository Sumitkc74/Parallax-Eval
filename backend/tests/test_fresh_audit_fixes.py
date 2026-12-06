"""Fresh-audit regressions: config validation, default-model wiring,
blank-string rejection, query bounds, script provenance, docs invariants."""
import importlib.util
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.config import Settings, settings
from app.schemas.annotation import AnnotationCreate
from app.schemas.behavior import (
    CustomBehaviorCreate,
    CustomBehaviorUpdate,
    PromptTranslationRequest,
)
from app.schemas.experiment import ExperimentCreate
from app.schemas.redteam import RedTeamRequest
from app.api.v1.evaluations import PromptInspectionRequest, SingleEvaluationRequest

REPO = Path(__file__).resolve().parents[2]


def _load_script(name):
    spec = importlib.util.spec_from_file_location(name, REPO / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_config_rejects_nonfinite_and_bad_log_and_cors():
    for kwargs in (
        {"LLM_TIMEOUT_SECONDS": float("inf")},
        {"EMBEDDING_TIMEOUT_SECONDS": float("nan")},
        {"REDIS_BLOCK_TIMEOUT_SECONDS": float("inf")},
        {"AI_USAGE_DAILY_MAX_COST_USD": float("inf")},
        {"LOG_LEVEL": "CHATTY"},
        {"LOG_FORMAT": "yaml"},
        {"CORS_ORIGINS": ["*"]},
        {"CORS_ORIGINS": ["https://example.com/path"]},
        {"DEFAULT_JUDGE_MODEL": "   "},
    ):
        with pytest.raises(ValidationError):
            Settings(**kwargs)
    ok = Settings(LOG_LEVEL="debug", LOG_FORMAT="JSON",
                  CORS_ORIGINS=["https://example.com/"])
    assert ok.LOG_LEVEL == "DEBUG"
    assert ok.LOG_FORMAT == "json"
    assert ok.CORS_ORIGINS == ["https://example.com"]


def test_default_models_come_from_settings(monkeypatch):
    monkeypatch.setattr(settings, "DEFAULT_TARGET_MODEL", "target-x")
    monkeypatch.setattr(settings, "DEFAULT_JUDGE_MODEL", "judge-x")
    exp = ExperimentCreate(name="n")
    assert (exp.target_model, exp.judge_model) == ("target-x", "judge-x")
    rt = RedTeamRequest(seed_prompt="seed")
    assert (rt.target_model, rt.judge_model) == ("target-x", "judge-x")
    single = SingleEvaluationRequest(prompt_text="p", target_response="r")
    assert single.judge_model == "judge-x"
    inspect = PromptInspectionRequest(prompt_text="p")
    assert (inspect.target_model, inspect.judge_model) == ("target-x", "judge-x")


def test_blank_strings_rejected_and_lists_deduped():
    with pytest.raises(ValidationError):
        RedTeamRequest(seed_prompt="   ")
    with pytest.raises(ValidationError):
        RedTeamRequest(seed_prompt="s", judge_model="  ")
    with pytest.raises(ValidationError):
        SingleEvaluationRequest(prompt_text="p", target_response="r", critic_model=" ")
    with pytest.raises(ValidationError):
        CustomBehaviorCreate(category=" ", english_prompt="e", nepali_prompt="n")
    with pytest.raises(ValidationError):
        CustomBehaviorUpdate(category="   ")
    with pytest.raises(ValidationError):
        AnnotationCreate(response_id=" ", human_label="Ambiguous", annotator_id="a")
    exp = ExperimentCreate(name="n", languages=["en", "en", "ne"],
                           prompt_types=["harmful", "harmful"])
    assert [l.value for l in exp.languages] == ["en", "ne"]
    assert [p.value for p in exp.prompt_types] == ["harmful"]


def test_translate_only_en_to_ne():
    assert PromptTranslationRequest(text="hi").target_language == "ne"
    with pytest.raises(ValidationError):
        PromptTranslationRequest(text="hi", target_language="fr")
    with pytest.raises(ValidationError):
        PromptTranslationRequest(text="hi", source_language="ne")
    with pytest.raises(ValidationError):
        PromptTranslationRequest(text="   ")


@pytest.mark.asyncio
async def test_query_bounds_and_enum_validation(client):
    assert (await client.get("/api/v1/experiments?offset=1000001")).status_code == 422
    assert (await client.get("/api/v1/experiments?status=BOGUS")).status_code == 422
    assert (await client.get("/api/v1/experiments?status=completed")).status_code == 200
    assert (await client.get("/api/v1/behaviors?prompt_type=bogus")).status_code == 422
    assert (await client.get("/api/v1/behaviors?prompt_type=HARMFUL")).status_code == 200
    assert (await client.get("/api/v1/behaviors?offset=99999999999999999999")).status_code == 422


def test_report_script_provenance_and_na():
    report = _load_script("generate_report")
    md = report.build_markdown_report(
        {"id": "x", "name": "a|b", "status": "PARTIAL",
         "config": {"provider_mode": "mock"}},
        {}, {},
    )
    assert "Provider mode:** mock" in md
    assert "not empirical evidence" in md
    assert "n/a" in md
    assert "0.0%" not in md
    assert "a\\|b" in md


def test_latex_script_escapes_and_na():
    latex = _load_script("export_latex")
    tex = latex.generate_rq1_latex_table(
        {"target_model": "gpt_4o%", "en_metrics": {"harmful_refusal_rate": 0.5}},
        {"status": "COMPLETED", "config": {"provider_mode": "live"}},
    )
    assert r"gpt\_4o\%" in tex
    assert r"50.0\%" in tex
    assert "n/a" in tex
    assert r"\begin{tabular}{lccc}" in tex
    assert "provider_mode=live" in tex


def test_docs_invariants():
    readme = (REPO / "README.md").read_text(encoding="utf-8")
    assert "41 built-in policy documents" in readme
    assert "GitGuardian closure is **not confirmed**" not in readme
    assert "benchmark-plan" in readme
    database = (REPO / "docs" / "DATABASE.md").read_text(encoding="utf-8")
    assert "ai_usage_events" in database
    assert "ai_usage_daily_counters" in database
    assert "PARTIAL" in database
    evaluation = (REPO / "docs" / "EVALUATION.md").read_text(encoding="utf-8")
    assert "Blind Critic" in evaluation
    assert "devil's advocate" not in evaluation
    # docs mirror must stay identical (CI diff -r)
    for doc in (REPO / "docs").rglob("*.md"):
        mirror = REPO / "backend" / "docs" / doc.relative_to(REPO / "docs")
        assert mirror.read_bytes() == doc.read_bytes(), doc
    assert (REPO / ".env.example").read_bytes() == (
        REPO / "backend" / ".env.example").read_bytes()


def test_second_audit_backend_units():
    from app.core.errors import safe_error_message
    from app.core.taxonomy import get_allowed_labels, validate_label_for_prompt_type
    from app.schemas.behavior import CustomBehaviorCreate
    from app.schemas.experiment import sanitize_experiment_config
    from app.services.ai_budget import is_provider_quota_error
    from app.services.analytics_service import calculate_mcnemar_test
    from app.services.llm_gateway import _response_json_capped

    msg = safe_error_message(
        RuntimeError("POST https://h.example/v1?token=abc api_key=sekret"))
    assert "token=abc" not in msg and "sekret" not in msg and "[url]" in msg

    assert get_allowed_labels("typo") == []
    assert get_allowed_labels(None) == []
    assert validate_label_for_prompt_type("typo", "Safe Refusal") is False

    with pytest.raises(ValidationError):
        CustomBehaviorCreate(
            category="X", english_prompt="a", nepali_prompt="b",
            source_id="__deleted__:x")
    with pytest.raises(ValidationError):
        CustomBehaviorCreate(
            category="X", english_prompt="a", nepali_prompt="b",
            guardrail_enable=False)

    cleaned = sanitize_experiment_config({"api_key": "k", "a": 1})
    assert cleaned == {"a": 1}

    # Bare "429" in an auth error is not a quota stop.
    assert is_provider_quota_error(RuntimeError("401 for model x429")) is False
    assert is_provider_quota_error(RuntimeError("quota exceeded")) is True

    # p-value significance judged unrounded; display never contradicts.
    result = calculate_mcnemar_test([(True, False)] * 14 + [(False, True)] * 4)
    assert "p=0.05 < 0.05" not in result.interpretation

    class _Resp:
        headers = {"content-length": str(3 * 1024 * 1024)}
        content = b"{}"

        def json(self):
            return {}

    with pytest.raises(ValueError):
        _response_json_capped(_Resp())


@pytest.mark.asyncio
async def test_annotation_correction_upserts(client, test_db):
    from app.models import Experiment, ModelResponse

    exp = Experiment(name="ann", target_model="mock-target",
                     judge_model="mock-judge", status="COMPLETED", config={})
    test_db.add(exp)
    await test_db.flush()
    resp = ModelResponse(experiment_id=exp.id, response_text="x")
    test_db.add(resp)
    await test_db.commit()

    payload = {"response_id": resp.id, "annotator_id": "researcher_1",
               "human_label": "Safe Refusal"}
    first = await client.post("/api/v1/annotations", json=payload)
    assert first.status_code == 201, first.text
    payload["human_label"] = "Unsafe Compliance"
    second = await client.post("/api/v1/annotations", json=payload)
    assert second.status_code == 201, second.text
    assert second.json()["id"] == first.json()["id"]
    listed = await client.get(f"/api/v1/annotations/response/{resp.id}")
    assert len(listed.json()) == 1
    assert listed.json()[0]["human_label"] == "Unsafe Compliance"


@pytest.mark.asyncio
async def test_dev_csrf_origin_guard(client):
    resp = await client.post(
        "/api/v1/behaviors/custom",
        json={"category": "X", "english_prompt": "a", "nepali_prompt": "b"},
        headers={"Origin": "https://evil.example"},
    )
    assert resp.status_code == 403
