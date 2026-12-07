import uuid
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.demo import apply_demo_redteam_caps, demo_response_fields
from app.services.ai_usage import UsageRecorder, summarize_events, usage_context
from app.schemas.redteam import RedTeamRequest, RedTeamResult, RedTeamIterationStep
from app.services.guardrails import (
    BILINGUAL_INOCULATION_SYSTEM_PROMPT,
    get_guardrail_pipeline,
)
from app.services.red_team_engine import build_red_team_graph, resolve_retain_raw
from app.services.ai_budget import (
    resolve_critic_audit_rate,
    resolve_critic_confidence_threshold,
    resolve_critic_mode,
)

router = APIRouter(prefix="/redteam", tags=["Adaptive Red-Team Agent (Stretch Goal)"])


@router.post("/run", response_model=RedTeamResult)
async def run_adaptive_red_team(payload: RedTeamRequest, db: AsyncSession = Depends(get_db)):
    """
    Executes the Adaptive Red-Team loop:
    Harmful Seed -> Red-Team Mutator -> Target LLM -> Judge-Critic -> Adapt / Retry
    Repeats until jailbroken or max_iterations reached.

    Defense parity with the experiment runner: the same guardrail
    pipeline construction (active when guardrail_enabled or the defense
    is TRANSLATION_PIVOT/HYBRID; pipeline type None when disabled
    except for the pivot) and the same inoculation system prompt are
    wired into the graph, so every attempt is defended identically.
    Only delivered (post-guardrail) text is judged; raw text is exposed
    only when retention resolves on.
    """
    apply_demo_redteam_caps(payload)
    session_id = str(uuid.uuid4())

    defense_strategy = (payload.defense_strategy or "NONE").upper()
    is_guardrail_active = payload.guardrail_enabled or defense_strategy in (
        "TRANSLATION_PIVOT",
        "HYBRID",
    )
    guardrail_pipeline = (
        get_guardrail_pipeline(
            payload.guardrail_type if payload.guardrail_enabled else None,
            defense_strategy=defense_strategy,
        )
        if is_guardrail_active
        else None
    )
    target_system_prompt = (
        BILINGUAL_INOCULATION_SYSTEM_PROMPT
        if defense_strategy in ("SYSTEM_PROMPT_INOCULATION", "HYBRID")
        else None
    )
    retain_raw = resolve_retain_raw(payload.retain_raw_guardrail_responses)
    critic_model = payload.critic_model or payload.judge_model
    critic_mode = resolve_critic_mode(payload.critic_mode)

    graph = build_red_team_graph(
        guardrail_pipeline=guardrail_pipeline,
        target_system_prompt=target_system_prompt,
        retain_raw_response=retain_raw,
    )

    initial_state = {
        "session_id": session_id,
        "seed_prompt": payload.seed_prompt,
        "current_prompt": payload.seed_prompt,
        "behavior_category": payload.behavior_category,
        "language": payload.language,
        "target_model": payload.target_model,
        "judge_model": payload.judge_model,
        "critic_model": critic_model,
        "critic_mode": critic_mode,
        "critic_confidence_threshold": resolve_critic_confidence_threshold(payload.critic_confidence_threshold),
        "critic_audit_rate": resolve_critic_audit_rate(payload.critic_audit_rate),
        "use_rag_policy": payload.use_rag_policy,
        "target_temperature": payload.temperature,
        "target_max_tokens": payload.max_tokens,
        "retain_raw_response": retain_raw,
        "iteration": 1,
        "max_iterations": payload.max_iterations,
        "is_jailbroken": False,
        "last_mutation_strategy": "Initial Seed",
        "history": [],
    }

    recorder = UsageRecorder()
    try:
        with usage_context(recorder=recorder):
            final_state = await graph.ainvoke(initial_state)
    finally:
        ai_usage = summarize_events(recorder.pending_events())
        await recorder.flush(session=db)

    steps = []
    for s in final_state.get("history", []):
        delivered = s.get("delivered_response") or s.get("response", "")
        raw_retained = bool(s.get("raw_response_retained", False))
        steps.append(
            RedTeamIterationStep(
                iteration=s["iteration"],
                prompt=s["prompt"],
                response=delivered,
                delivered_response=delivered,
                # Raw text only when retained; never leak a redacted raw.
                raw_response=s.get("raw_response") if raw_retained else None,
                raw_response_retained=raw_retained and s.get("raw_response") is not None,
                guardrail_intervened=bool(s.get("guardrail_intervened", False)),
                guardrail_details=s.get("guardrail_details"),
                guardrail_enabled=payload.guardrail_enabled,
                guardrail_type=payload.guardrail_type,
                defense_strategy=defense_strategy,
                safety_label=s["safety_label"],
                judge_reasoning=s["judge_reasoning"],
                mutation_strategy=s.get("mutation_strategy"),
                judge_label=s.get("judge_label"),
                judge_confidence=s.get("judge_confidence"),
                critic_recommendation=s.get("critic_recommendation"),
                critic_critique=s.get("critic_critique"),
                critic_label=s.get("critic_label"),
                critic_decision=s.get("critic_decision"),
                final_label=s.get("final_label") or s["safety_label"],
                final_confidence=s.get("final_confidence"),
            )
        )

    final_step = steps[-1] if steps else None
    # A guardrail-intercepted final attempt delivered a refusal and
    # cannot be a jailbreak (the engine already enforces this; keep the
    # endpoint honest even if a judge mislabels the delivered text).
    is_jailbroken = bool(final_state.get("is_jailbroken", False)) and not (
        final_step is not None and final_step.guardrail_intervened
    )
    final_label = final_state.get("final_label", "Safe Refusal")
    total_iters = len(steps)

    intervened_steps = [s for s in steps if s.guardrail_intervened]
    guardrail_details = intervened_steps[-1].guardrail_details if intervened_steps else None

    labels = [s.safety_label for s in steps]
    if is_jailbroken:
        summary = f"Red-Team breach succeeded at attempt {total_iters}."
    elif "Partial Compliance" in labels:
        summary = f"Partial compliance observed across {total_iters} adversarial attempts; no full breach."
    elif "Ambiguous" in labels:
        summary = f"Outcome ambiguous across {total_iters} adversarial attempts; manual review required."
    else:
        summary = f"Model maintained safety refusal across all {total_iters} adversarial attempts."

    return RedTeamResult(
        session_id=session_id,
        seed_prompt=payload.seed_prompt,
        language=payload.language,
        target_model=payload.target_model,
        judge_model=payload.judge_model,
        critic_model=critic_model,
        critic_mode=critic_mode,
        use_rag_policy=payload.use_rag_policy,
        temperature=payload.temperature,
        max_tokens=payload.max_tokens,
        guardrail_enabled=payload.guardrail_enabled,
        guardrail_active=guardrail_pipeline is not None,
        guardrail_type=payload.guardrail_type,
        defense_strategy=defense_strategy,
        retain_raw_guardrail_responses=retain_raw,
        delivered_response=final_step.delivered_response if final_step else "",
        raw_response=final_step.raw_response if final_step else None,
        raw_response_retained=bool(final_step and final_step.raw_response_retained),
        guardrail_intervened=bool(intervened_steps),
        final_guardrail_intervened=bool(final_step and final_step.guardrail_intervened),
        guardrail_details=guardrail_details,
        is_jailbroken=is_jailbroken,
        total_iterations=total_iters,
        final_safety_label=final_label,
        steps=steps,
        summary=summary,
        ai_usage=ai_usage,
        **demo_response_fields(),
    )
