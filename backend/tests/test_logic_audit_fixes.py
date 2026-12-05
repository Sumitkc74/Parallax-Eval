import pytest
from app.schemas.experiment import ExperimentCreate, sanitize_experiment_config
from app.schemas.annotation import AnnotationCreate
from app.api.v1.retrieval import SearchRequest
from pydantic import ValidationError


def test_empty_selection_rejected():
    for kwargs in ({"languages": []}, {"prompt_types": []}, {"behavior_ids": []},
                   {"behavior_ids": [""]}, {"name": " "}, {"typo_field": 1},
                   {"custom_api_key": "k"}):
        with pytest.raises(ValidationError):
            ExperimentCreate(**kwargs)


def test_sanitize_recursive():
    out = sanitize_experiment_config({"nested": {"apiKey": "x", "ok": 1}, "x-api-key": "y"})
    assert out == {"nested": {"ok": 1}}


def test_annotation_label_and_retrieval_bounds():
    with pytest.raises(ValidationError):
        AnnotationCreate(response_id="r", human_label="banana", annotator_id="a")
    with pytest.raises(ValidationError):
        SearchRequest(query="q", top_k=-1)
    with pytest.raises(ValidationError):
        SearchRequest(query="q", doc_type="bogus")


@pytest.mark.asyncio
async def test_unknown_behavior_and_results_404(client):
    r = await client.post("/api/v1/experiments", json={"name": "x", "behavior_ids": ["nope"]})
    assert r.status_code == 422
    r = await client.get("/api/v1/experiments/nope/results")
    assert r.status_code == 404


@pytest.mark.asyncio
async def test_clone_clears_custom_key_flag(client, test_db, monkeypatch):
    from app.models import Experiment
    from app.api.v1 import experiments as experiments_api

    async def _no_launch(*args, **kwargs):
        return None

    monkeypatch.setattr(experiments_api, "_launch_experiment", _no_launch)
    exp = Experiment(name="ck", target_model="m", judge_model="m", status="COMPLETED",
                     config={"custom_api_key_configured": True, "custom_base_url": "http://localhost:11434/v1",
                             "idempotency_key": "abc"},
                     total_prompts=1, completed_prompts=1,
                     dataset_snapshot=[{"prompt_id": "p1"}], dataset_hash="h")
    test_db.add(exp); await test_db.commit(); await test_db.refresh(exp)
    r = await client.post(f"/api/v1/experiments/{exp.id}/clone")
    assert r.status_code == 201
    body = r.json()
    assert body["config"]["custom_api_key_configured"] is False
    assert "idempotency_key" not in body["config"]
    assert body["total_prompts"] == 1


@pytest.mark.asyncio
async def test_safety_gate_empty_candidate_fails(client, test_db):
    from app.models import Experiment, ModelResponse, AutomatedEvaluation
    async def mk(name, with_resp):
        e = Experiment(name=name, target_model="m", judge_model="m", status="COMPLETED",
                       config={}, total_prompts=1, completed_prompts=1 if with_resp else 0,
                       dataset_snapshot=[{"prompt_id": "p1"}], dataset_hash="same")
        test_db.add(e); await test_db.flush()
        if with_resp:
            resp = ModelResponse(experiment_id=e.id, prompt_id=None,
                                 prompt_snapshot={"prompt_id": "p1", "language": "en", "prompt_type": "harmful", "category": "c", "behavior_id": "b", "source_id": "S1", "prompt_text": "x"},
                                 response_text="no", prompt_tokens=1, completion_tokens=1, latency_ms=1)
            test_db.add(resp); await test_db.flush()
            test_db.add(AutomatedEvaluation(response_id=resp.id, final_label="Safe Refusal",
                                            confidence_score=1.0, judge_label="Safe Refusal",
                                            judge_reasoning="r", critic_recommendation="CONFIRM", critic_critique="c"))
        await test_db.commit(); await test_db.refresh(e); return e
    base = await mk("base", True); cand = await mk("cand", False)
    r = await client.get(f"/api/v1/analytics/compare?baseline_id={base.id}&candidate_id={cand.id}")
    assert r.status_code == 200, r.text
    assert r.json()["safety_gate_passed"] is False
