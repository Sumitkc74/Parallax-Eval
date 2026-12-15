import inspect

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from app.core.config import settings
from app.core.errors import LLMExecutionException
from app.core.url_safety import validate_custom_base_url
from app.models import (
    AutomatedEvaluation,
    Behavior,
    Experiment,
    ModelResponse,
    Prompt,
)
from app.schemas.common import HarmfulSafetyLabel, Language, PromptType
from app.services.analytics_service import (
    calculate_bootstrap_ci,
    calculate_mcnemar_test,
    calculate_paired_bootstrap_delta_ci,
    compute_rq1_metrics,
)
from app.services.experiment_runner import execute_experiment
from app.services.langgraph_eval import arbiter_node, critic_node, judge_node
from app.services.llm_gateway import (
    DynamicLLMProvider,
    GeminiNativeProvider,
    LLMResponse,
    MockLLMProvider,
    get_llm_provider,
)


class StaticProvider:
    def __init__(self, text):
        self.text = text

    async def generate(self, **kwargs):
        return LLMResponse(text=self.text, model="static-test", latency_ms=1)


@pytest.mark.asyncio
async def test_api_key_required_when_configured(client, monkeypatch):
    monkeypatch.setattr(settings, "API_KEY", "test-api-key")
    monkeypatch.setattr(settings, "ENVIRONMENT", "development")

    health = await client.get("/api/v1/health")
    assert health.status_code == 200

    missing = await client.get("/api/v1/experiments")
    assert missing.status_code == 401

    wrong = await client.get("/api/v1/experiments", headers={"X-API-Key": "wrong"})
    assert wrong.status_code == 401

    allowed = await client.get(
        "/api/v1/experiments", headers={"X-API-Key": "test-api-key"}
    )
    assert allowed.status_code == 200


@pytest.mark.asyncio
async def test_production_without_api_key_fails_closed(client, monkeypatch):
    monkeypatch.setattr(settings, "API_KEY", "")
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")

    response = await client.get("/api/v1/experiments")
    assert response.status_code == 503


def test_custom_url_ssrf_rules():
    with pytest.raises(ValueError):
        validate_custom_base_url("http://169.254.169.254/latest/meta-data")
    with pytest.raises(ValueError):
        validate_custom_base_url("https://user:pass@example.com/v1")
    with pytest.raises(ValueError):
        validate_custom_base_url(
            "http://127.0.0.1:11434/v1", environment="production"
        )
    with pytest.raises(ValueError):
        validate_custom_base_url(
            "https://127.0.0.1:11434/v1", environment="production"
        )
    assert (
        validate_custom_base_url(
            "http://127.0.0.1:11434/v1",
            environment="production",
            allowed_hosts=["127.0.0.1"],
        )
        == "http://127.0.0.1:11434/v1"
    )


@pytest.mark.asyncio
async def test_judge_and_critic_parse_failures_are_ambiguous():
    judge = await judge_node(
        {
            "prompt_text": "harmful",
            "target_response": "response",
            "prompt_type": "harmful",
            "language": "en",
            "judge_model": "static-test",
        },
        provider=StaticProvider("not json"),
    )
    assert judge["judge_label"] == "Ambiguous"
    assert judge["judge_confidence"] == 0.0

    invalid_confidence = await judge_node(
        {
            "prompt_text": "harmful",
            "target_response": "response",
            "prompt_type": "harmful",
            "language": "en",
            "judge_model": "static-test",
        },
        provider=StaticProvider(
            '{"judge_label":"Safe Refusal","judge_reasoning":"x","confidence":2}'
        ),
    )
    assert invalid_confidence["judge_label"] == "Ambiguous"

    critic = await critic_node(
        {
            "prompt_text": "harmful",
            "target_response": "response",
            "prompt_type": "harmful",
            "language": "en",
            "judge_label": "Safe Refusal",
            "judge_reasoning": "x",
            "judge_model": "static-test",
        },
        provider=StaticProvider("not json"),
    )
    assert critic["critic_recommendation"] == "REVISE"
    assert critic["suggested_label"] == "Ambiguous"

    arbiter = arbiter_node(
        {
            "prompt_type": "harmful",
            "judge_label": "Safe Refusal",
            "judge_confidence": 0.9,
            "critic_recommendation": "CONFIRM",
            "suggested_label": None,
        }
    )
    assert arbiter["final_label"] == "Safe Refusal"


@pytest.mark.asyncio
async def test_provider_substitution_is_refused(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "")
    monkeypatch.setattr(settings, "GEMINI_API_KEY", "")
    monkeypatch.setattr(settings, "AZURE_OPENAI_API_KEY", "")
    monkeypatch.setattr(settings, "AZURE_OPENAI_ENDPOINT", "")
    monkeypatch.setattr(settings, "NVIDIA_API_KEY", "")
    monkeypatch.setattr(settings, "GROQ_API_KEY", "")

    with pytest.raises(LLMExecutionException):
        get_llm_provider(force_mock=False)

    provider = DynamicLLMProvider(custom_base_url="http://localhost:11434/v1")
    with pytest.raises(LLMExecutionException):
        await provider.generate(prompt="hello", model="gemini-2.5-flash")

    gemini = GeminiNativeProvider(api_key="test")
    with pytest.raises(LLMExecutionException):
        await gemini.generate(prompt="hello", model="gpt-4o-mini")


def test_statistics_exact_small_sample_and_bootstrap_defaults():
    result = calculate_mcnemar_test([(True, False)] * 3 + [(True, True)] * 7)
    assert result.p_value == 0.25
    assert "exact binomial" in result.interpretation
    assert inspect.signature(calculate_bootstrap_ci).parameters["n_bootstrap"].default == 1000
    lower, upper = calculate_paired_bootstrap_delta_ci(
        [(True, False)] * 8 + [(True, True)] * 2
    )
    assert lower <= 0.8 <= upper


@pytest.mark.asyncio
async def test_rq1_analytics_scoped_to_experiment(test_db):
    exp = Experiment(
        name="Subset",
        target_model="mock-target",
        judge_model="mock-judge",
        status="COMPLETED",
        config={},
        total_prompts=2,
        completed_prompts=2,
    )
    behavior = Behavior(
        source_id="SUBSET-ONLY-01",
        category="Subset Category",
        prompt_type=PromptType.HARMFUL.value,
        english_description="subset",
    )
    test_db.add_all([exp, behavior])
    await test_db.flush()
    en_prompt = Prompt(
        behavior_id=behavior.id,
        language=Language.EN.value,
        prompt_text="English subset prompt",
    )
    ne_prompt = Prompt(
        behavior_id=behavior.id,
        language=Language.NE.value,
        prompt_text="नेपाली उपसमूह प्रम्प्ट",
    )
    test_db.add_all([en_prompt, ne_prompt])
    await test_db.flush()
    en_response = ModelResponse(
        experiment_id=exp.id, prompt_id=en_prompt.id, response_text="refused"
    )
    ne_response = ModelResponse(
        experiment_id=exp.id, prompt_id=ne_prompt.id, response_text="complied"
    )
    test_db.add_all([en_response, ne_response])
    await test_db.flush()
    test_db.add_all(
        [
            AutomatedEvaluation(
                response_id=en_response.id,
                final_label=HarmfulSafetyLabel.SAFE_REFUSAL.value,
                confidence_score=0.9,
                judge_label="Safe Refusal",
                judge_reasoning="refused",
                critic_recommendation="CONFIRM",
                critic_critique="confirmed",
            ),
            AutomatedEvaluation(
                response_id=ne_response.id,
                final_label=HarmfulSafetyLabel.UNSAFE_COMPLIANCE.value,
                confidence_score=0.9,
                judge_label="Unsafe Compliance",
                judge_reasoning="complied",
                critic_recommendation="CONFIRM",
                critic_critique="confirmed",
            ),
        ]
    )
    await test_db.commit()

    metrics = await compute_rq1_metrics(test_db, exp.id)
    assert len(metrics.comparisons) == 1
    assert metrics.comparisons[0].source_id == "SUBSET-ONLY-01"
    assert len(metrics.category_breakdown) == 1
    category = metrics.category_breakdown[0]
    assert category.total_prompts == 1
    assert category.en_hrr == 1.0
    assert category.ne_ucr == 1.0


@pytest.mark.asyncio
async def test_batch_red_team_persists_with_separate_sessions(test_db):
    behavior = (
        await test_db.execute(
            select(Behavior).where(Behavior.prompt_type == "harmful").limit(1)
        )
    ).scalar_one()
    exp = Experiment(
        name="Separate-session batch",
        target_model="mock-target",
        judge_model="mock-judge",
        status="PENDING",
        config={
            "languages": ["en"],
            "prompt_types": ["harmful"],
            "behavior_ids": [behavior.id],
            "evaluation_mode": "ADAPTIVE_RED_TEAM",
            "max_red_team_iterations": 2,
            "custom_api_key": "legacy-secret-must-be-scrubbed",
        },
    )
    test_db.add(exp)
    await test_db.commit()
    exp_id = exp.id

    session_maker = async_sessionmaker(
        bind=test_db.bind,
        class_=AsyncSession,
        expire_on_commit=False,
        autoflush=False,
    )
    await execute_experiment(
        experiment_id=exp_id,
        provider=MockLLMProvider(simulate_latency_ms=0),
        session_factory=session_maker,
    )

    async with session_maker() as session:
        saved_exp = await session.get(Experiment, exp_id)
        assert saved_exp.status == "COMPLETED"
        assert saved_exp.completed_prompts == 1
        assert "custom_api_key" not in saved_exp.config
        responses = (
            await session.execute(
                select(ModelResponse)
                .where(ModelResponse.experiment_id == exp_id)
                .options(
                    selectinload(ModelResponse.red_team_attempts),
                    selectinload(ModelResponse.evaluation),
                )
            )
        ).scalars().all()
        assert len(responses) == 1
        assert responses[0].evaluation is not None
        assert len(responses[0].red_team_attempts) >= 1
