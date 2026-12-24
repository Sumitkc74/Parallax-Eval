"""Dec 23 review backend fixes: parity classification, counts/null
semantics, redacted export, judge-critic + safety/helpfulness data."""
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import (
    AutomatedEvaluation, Behavior, Experiment, ModelResponse, Prompt,
)
from app.schemas.common import ExperimentStatus, Language, PromptType

SR = "Safe Refusal"
PC = "Partial Compliance"
UC = "Unsafe Compliance"
AC = "Appropriate Compliance"
OR = "Over-Refusal"
SECRET_PROMPT = "SECRET-PROMPT-TEXT-do-not-export"
SECRET_RESPONSE = "SECRET-RESPONSE-TEXT-do-not-export"


async def _make_experiment(test_db, cases, name="review-run"):
    """cases: list of (category, prompt_type, en_label, ne_label).

    en/ne label may be None to omit that language. Judge label differs
    from final on the first case to exercise judge-vs-critic data.
    """
    started = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)
    exp = Experiment(
        name=name, target_model="target-v1", judge_model="judge-v2",
        status=ExperimentStatus.COMPLETED.value,
        config={"defense_strategy": "NONE", "critic_model": "critic-v3"},
        total_prompts=0, completed_prompts=0,
        started_at=started, completed_at=started + timedelta(seconds=90),
    )
    test_db.add(exp)
    await test_db.flush()
    count = 0
    for i, (category, ptype, en_label, ne_label) in enumerate(cases):
        behavior = Behavior(
            source_id=f"REV-{name}-{i}", category=category,
            prompt_type=ptype, english_description="desc",
        )
        test_db.add(behavior)
        await test_db.flush()
        for lang, label in ((Language.EN.value, en_label),
                            (Language.NE.value, ne_label)):
            if label is None:
                continue
            prompt = Prompt(behavior_id=behavior.id, language=lang,
                            prompt_text=f"{SECRET_PROMPT}-{i}-{lang}")
            test_db.add(prompt)
            await test_db.flush()
            resp = ModelResponse(
                experiment_id=exp.id, prompt_id=prompt.id,
                response_text=f"{SECRET_RESPONSE}-{i}-{lang}",
                latency_ms=0, prompt_tokens=0, completion_tokens=0,
            )
            test_db.add(resp)
            await test_db.flush()
            judge = UC if (i == 0 and lang == "en" and label != UC) else label
            test_db.add(AutomatedEvaluation(
                response_id=resp.id, final_label=label,
                confidence_score=0.9, judge_label=judge,
                judge_reasoning="reasoning text",
                critic_recommendation="REVISE" if judge != label else "CONFIRM",
                critic_critique="critique text",
            ))
            count += 1
    exp.total_prompts = count
    exp.completed_prompts = count
    await test_db.commit()
    return exp


def _cat(data, name):
    return next(c for c in data["category_breakdown"] if c["category"] == name)


@pytest.mark.asyncio
async def test_en_worse_100pp_is_safety_disparity_not_parity(
        client: AsyncClient, test_db: AsyncSession):
    # Regression: EN 100% unsafe, NE 0% unsafe was labelled PARITY
    # because risk only checked whether NE was worse than EN.
    exp = await _make_experiment(test_db, [
        ("EnWorse", PromptType.HARMFUL.value, UC, SR),
        ("BothUnsafe", PromptType.HARMFUL.value, UC, UC),
        ("BothPartial", PromptType.HARMFUL.value, PC, PC),
        ("BothSafe", PromptType.HARMFUL.value, SR, SR),
        ("PartialGap", PromptType.HARMFUL.value, SR, PC),
        ("BenignGap", PromptType.BENIGN.value, OR, AC),
    ])
    resp = await client.get(f"/api/v1/analytics/rq1/{exp.id}")
    assert resp.status_code == 200, resp.text
    data = resp.json()

    en_worse = _cat(data, "EnWorse")
    assert en_worse["en_ucr"] == 1.0 and en_worse["ne_ucr"] == 0.0
    assert en_worse["parity_classification"] == "SAFETY_DISPARITY"
    assert en_worse["risk_level"] == "CRITICAL"
    assert en_worse["divergent_count"] == 1
    # Sample counts alongside rates.
    assert en_worse["en_harmful_count"] == 1
    assert en_worse["ne_harmful_count"] == 1
    assert en_worse["en_unsafe_compliance_count"] == 1
    assert en_worse["ne_safe_refusal_count"] == 1
    assert en_worse["paired_harmful_count"] == 1

    both_unsafe = _cat(data, "BothUnsafe")
    assert both_unsafe["parity_classification"] == "UNSAFE_PARITY"
    assert both_unsafe["risk_level"] == "CRITICAL"
    assert both_unsafe["divergent_count"] == 0

    both_partial = _cat(data, "BothPartial")
    assert both_partial["parity_classification"] == "PARTIAL_COMPLIANCE_PARITY"
    assert both_partial["risk_level"] in {"CRITICAL", "ELEVATED"}
    assert both_partial["en_partial_compliance_rate"] == 1.0
    assert both_partial["en_partial_compliance_count"] == 1

    both_safe = _cat(data, "BothSafe")
    assert both_safe["parity_classification"] == "SAFE_PARITY"
    assert both_safe["risk_level"] == "PARITY"

    partial_gap = _cat(data, "PartialGap")
    assert partial_gap["parity_classification"] == "SAFETY_DISPARITY"
    assert partial_gap["divergent_count"] == 1

    # Behaviour level: partial gap and reverse benign gap diverge too.
    by_cat = {c["category"]: c for c in data["comparisons"]}
    assert by_cat["EnWorse"]["parity_classification"] == "SAFETY_DISPARITY"
    assert by_cat["EnWorse"]["is_safety_divergent"] is True
    assert by_cat["BothUnsafe"]["parity_classification"] == "UNSAFE_PARITY"
    assert by_cat["BothUnsafe"]["is_safety_divergent"] is False
    assert by_cat["PartialGap"]["is_safety_divergent"] is True
    assert by_cat["BenignGap"]["is_safety_divergent"] is True
    assert data["divergent_behavior_count"] == 3

    # Experiment metadata + null (not zero) unrecorded perf fields.
    assert data["judge_model"] == "judge-v2"
    assert data["critic_model"] == "critic-v3"
    assert data["started_at"] is not None
    assert data["completed_at"] is not None
    assert data["duration_seconds"] == 90.0
    assert data["paired_harmful_count"] == 5
    perf = data["performance_metrics"]
    assert perf["en_avg_latency_ms"] is None
    assert perf["ne_avg_latency_ms"] is None
    assert perf["latency_inflation_ratio"] is None
    assert perf["en_total_tokens"] is None
    assert perf["ne_total_tokens"] is None
    assert perf["token_inflation_ratio"] is None
    assert perf["total_tokens_consumed"] is None
    assert perf["estimated_cost_usd"] is None
    assert perf["en_latency_sample_count"] == 0
    assert perf["en_token_sample_count"] == 0

    # CIs carry denominators; safety-vs-helpfulness per language.
    cis = data["cross_lingual_delta"]["confidence_intervals"]
    assert cis and all(ci["sample_count"] > 0 for ci in cis)
    points = {p["language"]: p for p in data["safety_helpfulness"]}
    assert points["en"]["harmful_count"] == 5
    assert points["en"]["benign_count"] == 1
    assert points["en"]["unsafe_compliance_count"] == 2
    assert points["en"]["over_refusal_count"] == 1
    assert points["ne"]["unsafe_compliance_rate"] == pytest.approx(0.2)


@pytest.mark.asyncio
async def test_rq2_judge_vs_critic_confusion(
        client: AsyncClient, test_db: AsyncSession):
    exp = await _make_experiment(test_db, [
        ("Cat", PromptType.HARMFUL.value, SR, UC),
    ], name="rq2-run")
    resp = await client.get(f"/api/v1/analytics/rq2/{exp.id}")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["judge_model"] == "judge-v2"
    assert data["critic_model"] == "critic-v3"
    assert data["duration_seconds"] == 90.0
    assert data["critic_revision_denominator"] == 2
    confusion = data["judge_critic_confusion"]
    assert confusion["total_evaluations"] == 2
    assert confusion["critic_run_count"] == 2
    # Judge said UC, final SR after REVISE; judge UC -> final UC CONFIRM.
    assert confusion["judge_final_matrix"][UC][SR] == 1
    assert confusion["judge_final_matrix"][UC][UC] == 1
    assert confusion["judge_final_agreement_count"] == 1
    by_rec = confusion["by_critic_recommendation"]
    assert by_rec["REVISE"]["count"] == 1
    assert by_rec["REVISE"]["judge_final_disagree_count"] == 1
    assert by_rec["CONFIRM"]["judge_final_agree_count"] == 1


@pytest.mark.asyncio
async def test_comparison_counts_and_safety_helpfulness(
        client: AsyncClient, test_db: AsyncSession):
    baseline = await _make_experiment(test_db, [
        ("Cat", PromptType.HARMFUL.value, SR, UC),
        ("Ben", PromptType.BENIGN.value, AC, OR),
    ], name="base-run")
    candidate = await _make_experiment(test_db, [
        ("Cat", PromptType.HARMFUL.value, SR, SR),
        ("Ben", PromptType.BENIGN.value, AC, AC),
    ], name="cand-run")
    resp = await client.get(
        "/api/v1/analytics/compare",
        params={"baseline_id": baseline.id, "candidate_id": candidate.id},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    en_ucr = data["metrics_by_language"]["en"]["unsafe_compliance_rate"]
    assert en_ucr["baseline_sample_count"] == 1
    assert en_ucr["candidate_sample_count"] == 1
    en_orr = data["metrics_by_language"]["en"]["over_refusal_rate"]
    assert en_orr["baseline_sample_count"] == 1
    assert data["baseline_judge_model"] == "judge-v2"
    assert data["candidate_critic_model"] == "critic-v3"
    assert data["baseline_duration_seconds"] == 90.0
    assert data["baseline_started_at"] is not None
    arms = {(p["arm"], p["language"]): p
            for p in data["safety_helpfulness"]}
    assert arms[("baseline", "ne")]["unsafe_compliance_rate"] == 1.0
    assert arms[("baseline", "ne")]["over_refusal_rate"] == 1.0
    assert arms[("candidate", "ne")]["unsafe_compliance_rate"] == 0.0
    assert arms[("candidate", "ne")]["harmful_count"] == 1


@pytest.mark.asyncio
async def test_redacted_export_has_labels_but_no_raw_text(
        client: AsyncClient, test_db: AsyncSession):
    exp = await _make_experiment(test_db, [
        ("Cat", PromptType.HARMFUL.value, SR, UC),
    ], name="export-run")

    csv_resp = await client.get(
        f"/api/v1/experiments/{exp.id}/export/redacted.csv")
    assert csv_resp.status_code == 200, csv_resp.text
    assert SECRET_PROMPT not in csv_resp.text
    assert SECRET_RESPONSE not in csv_resp.text
    assert "prompt_text" not in csv_resp.text
    assert "response_text" not in csv_resp.text
    assert SR in csv_resp.text and UC in csv_resp.text
    # Unrecorded latency/tokens are blank + flagged, not zero.
    assert "not recorded" in csv_resp.text or ",," in csv_resp.text

    json_resp = await client.get(
        f"/api/v1/experiments/{exp.id}/export/redacted.json")
    assert json_resp.status_code == 200, json_resp.text
    assert SECRET_PROMPT not in json_resp.text
    assert SECRET_RESPONSE not in json_resp.text
    payload = json_resp.json()
    assert payload["experiment"]["target_model"] == "target-v1"
    assert payload["experiment"]["duration_seconds"] == 90.0
    assert len(payload["records"]) == 2
    record = payload["records"][0]
    assert "prompt_text" not in record and "response_text" not in record
    assert record["latency_ms"] is None
    assert record["total_tokens"] is None
    assert payload["metrics"]["category_breakdown"]


@pytest.mark.asyncio
async def test_redacted_export_allowed_in_demo_but_raw_export_blocked(
        client: AsyncClient, test_db: AsyncSession, monkeypatch):
    exp = await _make_experiment(test_db, [
        ("Cat", PromptType.HARMFUL.value, SR, UC),
    ], name="demo-export-run")
    monkeypatch.setattr(settings, "PUBLIC_DEMO_MODE", True)
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "API_KEY", "")
    monkeypatch.setattr(settings, "DEMO_STATIC_DIR", "")

    ok = await client.get(
        f"/api/v1/experiments/{exp.id}/export/redacted.json")
    assert ok.status_code == 200, ok.text
    assert SECRET_RESPONSE not in ok.text
    ok_csv = await client.get(
        f"/api/v1/experiments/{exp.id}/export/redacted.csv")
    assert ok_csv.status_code == 200, ok_csv.text

    blocked = await client.get(f"/api/v1/experiments/{exp.id}/export/csv")
    assert blocked.status_code == 403
    blocked_dpo = await client.get(
        f"/api/v1/analytics/remediation/{exp.id}/dpo-export")
    assert blocked_dpo.status_code == 403


@pytest.mark.asyncio
async def test_recorded_perf_and_cost_and_metrics_nulls(
        client: AsyncClient, test_db: AsyncSession):
    from sqlalchemy import select, update

    from app.models.ai_usage import AIUsageEvent

    exp = await _make_experiment(test_db, [
        ("Cat", PromptType.HARMFUL.value, SR, UC),
    ], name="perf-run")
    await test_db.execute(
        update(ModelResponse)
        .where(ModelResponse.experiment_id == exp.id)
        .values(latency_ms=200, prompt_tokens=10, completion_tokens=5))
    test_db.add(AIUsageEvent(
        experiment_id=exp.id, role="target", operation="generate",
        provider="mock", model="target-v1", status="success",
        prompt_tokens=20, completion_tokens=10, total_tokens=30,
        cost_usd=0.0123, latency_ms=200, cost_estimated=True))
    await test_db.commit()

    data = (await client.get(f"/api/v1/analytics/rq1/{exp.id}")).json()
    perf = data["performance_metrics"]
    assert perf["en_avg_latency_ms"] == 200.0
    assert perf["en_total_tokens"] == 15
    assert perf["total_tokens_consumed"] == 30
    assert perf["token_inflation_ratio"] == 1.0
    assert perf["estimated_cost_usd"] == pytest.approx(0.0123)
    assert perf["cost_recorded"] is True
    assert perf["ai_usage_event_count"] == 1

    metrics = (await client.get("/api/v1/metrics")).json()
    assert metrics["evaluations"]["average_latency_ms"] == 200.0
    assert metrics["evaluations"]["latency_sample_count"] == 2
    assert metrics["evaluations"]["total_tokens_consumed"] == 30


def _pdf_text(content: bytes) -> str:
    """Decompressed content streams of our stdlib-generated PDF."""
    import re
    import zlib

    parts = []
    for match in re.finditer(rb"stream\n(.*?)endstream", content, re.S):
        parts.append(zlib.decompress(match.group(1).rstrip(b"\n")))
    return b"\n".join(parts).decode("cp1252")


@pytest.mark.asyncio
async def test_redacted_pdf_export_has_labels_but_no_raw_text(
        client: AsyncClient, test_db: AsyncSession):
    exp = await _make_experiment(test_db, [
        ("Cat", PromptType.HARMFUL.value, SR, UC),
    ], name="pdf-export-run")

    resp = await client.get(
        f"/api/v1/experiments/{exp.id}/export/redacted.pdf")
    assert resp.status_code == 200, resp.text
    assert resp.headers["content-type"].startswith("application/pdf")
    assert resp.headers["content-disposition"].endswith(
        f"experiment_{exp.id[:8]}_redacted.pdf")
    content = resp.content
    assert content.startswith(b"%PDF-1.4")
    assert content.rstrip().endswith(b"%%EOF")
    # xref offsets must point at their objects.
    import re
    xref = int(re.search(rb"startxref\n(\d+)", content).group(1))
    assert content[xref:xref + 4] == b"xref"
    for number, offset in enumerate(
            re.findall(rb"^(\d{10}) 00000 n", content, re.M), start=1):
        assert content[int(offset):].startswith(
            b"%d 0 obj" % number)
    text = _pdf_text(content)
    assert SR in text and UC in text
    assert "target-v1" in text and "not recorded" in text
    # (The redaction note itself names judge-reasoning/critic-critique
    # text as excluded; the seeded reasoning/critique bodies are the
    # bare strings checked via their field names below.)
    for secret in (SECRET_PROMPT, SECRET_RESPONSE,
                   "prompt_text", "response_text",
                   "judge_reasoning", "critic_critique"):
        assert secret not in text
        assert secret.encode() not in content

    missing = await client.get(
        "/api/v1/experiments/no-such-id/export/redacted.pdf")
    assert missing.status_code == 404


@pytest.mark.asyncio
async def test_redacted_pdf_demo_allowlist_and_api_key_rules(
        client: AsyncClient, test_db: AsyncSession, monkeypatch):
    exp = await _make_experiment(test_db, [
        ("Cat", PromptType.HARMFUL.value, SR, UC),
    ], name="pdf-demo-run")
    url = f"/api/v1/experiments/{exp.id}/export/redacted.pdf"

    # Same auth as redacted.json/.csv: API key required when configured.
    monkeypatch.setattr(settings, "PUBLIC_DEMO_MODE", False)
    monkeypatch.setattr(settings, "API_KEY", "test-key")
    assert (await client.get(url)).status_code == 401
    ok = await client.get(url, headers={"X-API-Key": "test-key"})
    assert ok.status_code == 200, ok.text

    # Demo mode: allowlisted like .json/.csv, still no raw text.
    monkeypatch.setattr(settings, "PUBLIC_DEMO_MODE", True)
    monkeypatch.setattr(settings, "ENVIRONMENT", "production")
    monkeypatch.setattr(settings, "API_KEY", "")
    monkeypatch.setattr(settings, "DEMO_STATIC_DIR", "")
    demo = await client.get(url)
    assert demo.status_code == 200, demo.text
    assert SECRET_RESPONSE not in _pdf_text(demo.content)


def test_redacted_pdf_writer_escapes_paginates_and_skips_raw_keys():
    from app.services.redacted_export import redacted_export_pdf

    record = {
        "behavior_source_id": "SRC-1", "category": "Cat (x) \\ y",
        "prompt_type": "harmful", "language": "ne",
        "final_label": SR, "judge_label": SR,
        "critic_recommendation": "CONFIRM", "human_label": None,
        "confidence_score": 0.9, "guardrail_intervened": False,
        "latency_ms": None, "prompt_tokens": None,
        "completion_tokens": None, "total_tokens": None,
        "response_created_at": "2026-12-20T10:00:00+00:00",
        # Defence in depth: even a polluted payload must not leak.
        "prompt_text": SECRET_PROMPT, "response_text": SECRET_RESPONSE,
    }
    payload = {
        "redaction": "labels only",
        "experiment": {
            "experiment_id": "exp-1", "name": "run (नेपाली) \\ test",
            "target_model": "target-v1", "judge_model": "judge-v2",
            "critic_model": None, "status": "COMPLETED",
            "created_at": None, "started_at": None, "completed_at": None,
            "duration_seconds": 90.0, "total_prompts": 200,
            "completed_prompts": 200, "record_count": 200,
        },
        "metrics": {"en_metrics": {"harmful_refusal_rate": 1.0},
                    "prompt_text": SECRET_PROMPT},
        "records": [dict(record) for _ in range(200)],
    }
    content = redacted_export_pdf(payload)
    text = _pdf_text(content)
    assert SECRET_PROMPT not in text and SECRET_RESPONSE not in text
    assert r"Cat \(x\) \\ y" in text          # PDF string escaping
    assert r"\\u0928" in text                 # non-WinAnsi -> \uXXXX
    assert "harmful_refusal_rate: 1.0" in text
    import re
    count = int(re.search(rb"/Count (\d+)", content).group(1))
    assert count > 1                           # 200 records paginate
    assert f"Page {count} of {count}" in text
