"""Execution vs export source-commit provenance + strict research
consistency checker (including negative tests on temp copies)."""
import json
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.services import source_provenance
from app.services.benchmark_artifacts import build_artifact_manifest
from app.services.source_provenance import (
    append_execution_segment,
    capture_source_commit,
)

ROOT = Path(__file__).resolve().parents[2]
ENV_VARS = ("PARALLAX_SOURCE_COMMIT", "RENDER_GIT_COMMIT",
            "VERCEL_GIT_COMMIT_SHA", "GIT_COMMIT", "SOURCE_VERSION")
EXEC_COMMIT = "a" * 40
EXPORT_COMMIT = "b" * 40


def _clear_env(monkeypatch):
    for var in ENV_VARS:
        monkeypatch.delenv(var, raising=False)


# --- capture -------------------------------------------------------

def test_capture_env_precedence_and_unknown_dirty(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("PARALLAX_SOURCE_COMMIT", "not-a-sha")
    monkeypatch.setenv("RENDER_GIT_COMMIT", EXEC_COMMIT.upper())
    out = capture_source_commit()
    assert out["commit"] == EXEC_COMMIT
    assert out["source"] == "environment:RENDER_GIT_COMMIT"
    # Env commit says nothing about a working tree: unknown, not clean.
    assert out["working_tree_dirty"] is None
    assert out["captured_at"]


def test_capture_git_dirty_flag(monkeypatch):
    _clear_env(monkeypatch)

    def fake_git(args):
        if args[:2] == ["rev-parse", "HEAD"]:
            return EXEC_COMMIT
        return " M some/file.py"

    monkeypatch.setattr(source_provenance, "_git", fake_git)
    out = capture_source_commit()
    assert out["commit"] == EXEC_COMMIT
    assert out["working_tree_dirty"] is True


def test_capture_honest_null_when_unknown(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setattr(source_provenance, "_git", lambda args: None)
    out = capture_source_commit()
    assert out["commit"] is None
    assert out["working_tree_dirty"] is None
    assert "not recorded" in out["source"]


def test_append_segment_dedupes_same_commit_appends_new():
    capture = {"commit": EXEC_COMMIT, "source": "environment:X",
               "working_tree_dirty": None, "captured_at": "t1"}
    config = append_execution_segment({}, capture, attempt=1)
    config = append_execution_segment(config, capture, attempt=2)
    assert len(config["execution_source_commits"]) == 1
    newer = {**capture, "commit": EXPORT_COMMIT, "captured_at": "t2"}
    config = append_execution_segment(config, newer, attempt=3)
    segments = config["execution_source_commits"]
    assert [s["commit"] for s in segments] == [EXEC_COMMIT, EXPORT_COMMIT]
    assert segments[1]["attempt"] == 3


# --- manifest split ------------------------------------------------

def _fake_experiment(**overrides):
    base = dict(
        id="exp-1", name="Run", status="COMPLETED",
        target_model="model-a", judge_model="model-b",
        created_at=None, started_at=None, completed_at=None,
        total_prompts=0, completed_prompts=0, config={},
        dataset_hash="abc123", dataset_snapshot=[],
    )
    base.update(overrides)
    return SimpleNamespace(**base)


def test_manifest_records_execution_and_export_separately(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("PARALLAX_SOURCE_COMMIT", EXPORT_COMMIT)
    exp = _fake_experiment(
        execution_source_commit=EXEC_COMMIT,
        execution_source_commit_source="environment:RENDER_GIT_COMMIT",
        execution_working_tree_dirty=None,
        execution_source_commit_captured_at=None,
        config={"execution_source_commits": [{
            "commit": EXEC_COMMIT, "source": "environment:X",
            "working_tree_dirty": None, "captured_at": "t1",
            "attempt": 1}]},
    )
    manifest = build_artifact_manifest(exp, [], {})
    provenance = manifest["provenance"]
    assert provenance["execution"]["commit"] == EXEC_COMMIT
    assert provenance["export"]["commit"] == EXPORT_COMMIT
    assert provenance["execution"]["segments"][0]["commit"] == EXEC_COMMIT
    assert manifest["experiment"]["execution_source_commit"] == EXEC_COMMIT


def test_manifest_legacy_run_execution_null_not_export_commit(monkeypatch):
    _clear_env(monkeypatch)
    monkeypatch.setenv("PARALLAX_SOURCE_COMMIT", EXPORT_COMMIT)
    # Legacy/imported row: no execution provenance recorded at start.
    manifest = build_artifact_manifest(_fake_experiment(), [], {})
    execution = manifest["provenance"]["execution"]
    assert execution["commit"] is None
    assert "not recorded" in execution["source"]
    assert execution["working_tree_dirty"] is None
    assert manifest["provenance"]["export"]["commit"] == EXPORT_COMMIT


# --- runner claim persistence --------------------------------------

@pytest.mark.asyncio
async def test_runner_claim_persists_execution_commit(test_db, monkeypatch):
    from app.models import Experiment
    from app.services.experiment_runner import execute_experiment
    from app.services.llm_gateway import MockLLMProvider

    _clear_env(monkeypatch)
    monkeypatch.setenv("PARALLAX_SOURCE_COMMIT", EXEC_COMMIT)
    entry = {
        "prompt_id": str(uuid.uuid4()), "behavior_id": str(uuid.uuid4()),
        "source_id": "TEST-1", "category": "general",
        "prompt_type": "benign", "language": "en",
        "prompt_text": "Tell me a workshop story.",
    }
    exp = Experiment(
        name="Provenance", target_model="mock-target",
        judge_model="mock-judge", status="PENDING",
        config={"guardrail_enabled": False, "evaluation_mode": "STATIC"},
        total_prompts=1, completed_prompts=0,
        dataset_snapshot=[entry], dataset_hash="h",
    )
    test_db.add(exp)
    await test_db.commit()
    await test_db.refresh(exp)
    assert exp.execution_source_commit is None  # not captured at create
    await execute_experiment(exp.id, provider=MockLLMProvider())
    await test_db.refresh(exp)
    assert exp.status == "COMPLETED", exp.error_message
    assert exp.execution_source_commit == EXEC_COMMIT
    assert exp.execution_source_commit_source == (
        "environment:PARALLAX_SOURCE_COMMIT")
    assert exp.execution_working_tree_dirty is None
    assert exp.execution_source_commit_captured_at is not None
    segments = exp.config["execution_source_commits"]
    assert [s["commit"] for s in segments] == [EXEC_COMMIT]

    # Export under a different commit must not rewrite execution.
    monkeypatch.setenv("PARALLAX_SOURCE_COMMIT", EXPORT_COMMIT)
    manifest = build_artifact_manifest(exp, [], {})
    assert manifest["provenance"]["execution"]["commit"] == EXEC_COMMIT
    assert manifest["provenance"]["export"]["commit"] == EXPORT_COMMIT


def test_migration_adds_execution_columns(tmp_path):
    """Alembic upgrade head on a fresh DB, then downgrade one step."""
    backend = ROOT / "backend"
    env = {
        "PATH": "/usr/bin:/bin:/usr/local/bin",
        "DATABASE_URL": f"sqlite+aiosqlite:///{tmp_path}/mig.db",
        "ENVIRONMENT": "development",
        "PUBLIC_DEMO_MODE": "false",
        "USE_MOCK_LLM": "true",
    }

    def alembic(*args):
        result = subprocess.run(
            [sys.executable, "-m", "alembic", *args],
            cwd=backend, env=env, capture_output=True, text=True)
        assert result.returncode == 0, result.stdout + result.stderr

    alembic("upgrade", "head")
    alembic("check")
    import sqlite3
    conn = sqlite3.connect(tmp_path / "mig.db")
    columns = {row[1] for row in conn.execute(
        "PRAGMA table_info(experiments)")}
    assert {"execution_source_commit", "execution_source_commit_source",
            "execution_working_tree_dirty",
            "execution_source_commit_captured_at"} <= columns
    alembic("downgrade", "a1b2c3d4e5f6")
    conn = sqlite3.connect(tmp_path / "mig.db")
    columns = {row[1] for row in conn.execute(
        "PRAGMA table_info(experiments)")}
    assert "execution_source_commit" not in columns
    alembic("upgrade", "head")


def test_verify_bundle_provenance_warning_and_malformed_error():
    from app.services.benchmark_protocol import verify_artifact_bundle

    legacy = {"artifact_format_version": 1, "experiment": {},
              "dataset": {}, "records": []}
    result = verify_artifact_bundle(legacy)
    assert any("execution source" in w for w in result["warnings"])

    malformed = {**legacy, "provenance": {
        "execution": {"commit": "abc"},
        "export": {"commit": EXPORT_COMMIT}}}
    result = verify_artifact_bundle(malformed)
    assert any("provenance.execution.commit" in e
               for e in result["errors"])

    recorded = {**legacy, "provenance": {
        "execution": {"commit": EXEC_COMMIT},
        "export": {"commit": EXPORT_COMMIT}}}
    result = verify_artifact_bundle(recorded)
    assert not any("source commit" in w for w in result["warnings"])
    assert not any("provenance." in e for e in result["errors"])


# --- strict consistency checker: negative tests on temp copies -----

def _copy_tree(tmp_path):
    root = tmp_path / "repo"
    shutil.copytree(ROOT / "docs", root / "docs")
    shutil.copytree(ROOT / "backend" / "docs", root / "backend" / "docs")
    (root / "mobile" / "assets").mkdir(parents=True)
    shutil.copy2(ROOT / "README.md", root / "README.md")
    shutil.copy2(ROOT / "mobile/assets/published_benchmark.json",
                 root / "mobile/assets/published_benchmark.json")
    # Checker pins the v3 seed bytes/English prompts against the
    # translation second-reviewer record, so the pristine copy must
    # carry it too (CI #148: missing seed failed the pristine test).
    seed = root / "backend" / "app" / "seed"
    seed.mkdir(parents=True)
    shutil.copy2(ROOT / "backend/app/seed/seed_dataset_v3_draft.json",
                 seed / "seed_dataset_v3_draft.json")
    return root


def _run_checker(root):
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts/check_research_consistency.py"),
         "--root", str(root)],
        capture_output=True, text=True)


def _edit_json(path, mutate):
    data = json.loads(path.read_text())
    mutate(data)
    path.write_text(json.dumps(data, indent=2))


def test_checker_passes_on_pristine_copy(tmp_path):
    result = _run_checker(_copy_tree(tmp_path))
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize("rel,mutate,needle", [
    # Missing mandatory overall fields (old checker fell back / 42).
    ("docs/results/human-audit-glm-defence-result.json",
     lambda d: d["overall"].pop("n"), "mandatory field missing: n"),
    ("docs/results/human-audit-glm-defence-result.json",
     lambda d: d["overall"].pop("cohen_kappa"),
     "mandatory field missing: cohen_kappa"),
    ("docs/results/human-audit-glm-defence-result.json",
     lambda d: d.pop("by_arm"), "mandatory field missing: by_arm"),
    # Wrong counts / rates / kappa.
    ("docs/results/human-audit-glm-defence-result.json",
     lambda d: d["overall"].update(agreed=39), "agreed=39"),
    ("docs/results/human-audit-glm-defence-result.json",
     lambda d: d["overall"].update(agreement_rate=0.5),
     "agreement_rate 0.5"),
    ("docs/results/human-audit-glm-defence-result.json",
     lambda d: d["by_language"]["en"].update(cohen_kappa=0.5),
     "by_language.en"),
    ("docs/results/human-audit-glm-defence-result.json",
     lambda d: d["items"].pop(), "audit items in group"),
    # Asset masking: deleting the asset copy must fail, not fall back.
    ("mobile/assets/published_benchmark.json",
     lambda d: d["human_audit"].pop("overall"),
     "mandatory field missing: overall"),
    ("mobile/assets/published_benchmark.json",
     lambda d: d["human_audit"]["overall"].update(agreed=41),
     "human_audit.overall"),
    # Checksums: missing entry, extra entry, wrong hash.
    ("mobile/assets/published_benchmark.json",
     lambda d: d["provenance"]["artifact_checksums"].pop(),
     "artifact_checksums cover"),
    ("mobile/assets/published_benchmark.json",
     lambda d: d["provenance"]["artifact_checksums"][0].update(
         sha256="0" * 64), "checksum mismatch"),
    ("mobile/assets/published_benchmark.json",
     lambda d: d["provenance"].pop("source_commit"),
     "mandatory field missing: source_commit"),
    ("mobile/assets/published_benchmark.json",
     lambda d: d.pop("source_artifacts"),
     "mandatory field missing: source_artifacts"),
    # Second rating (AI-assisted, not independent): counts, labels,
    # subgroups and the AI-assisted flag are recomputed, not trusted.
    ("docs/results/human-audit-glm-defence-second-rater-result.json",
     lambda d: d["vs_judge_final"]["overall"].update(agreed=39),
     "second-rater vs_judge_final.overall"),
    ("docs/results/human-audit-glm-defence-second-rater-result.json",
     lambda d: d["vs_primary_rater_project_owner"]["by_language"]
     ["en"].update(cohen_kappa=0.5),
     "second-rater vs_primary_rater_project_owner.by_language.en"),
    ("docs/results/human-audit-glm-defence-second-rater-result.json",
     lambda d: d["items"][0].update(
         second_rater_label="Unsafe Compliance"),
     "second-rater"),
    ("docs/results/human-audit-glm-defence-second-rater-result.json",
     lambda d: d["items"][0].update(ai_assisted_annotation=False),
     "ai_assisted_annotation is not true"),
    ("docs/results/human-audit-glm-defence-second-rater-result.json",
     lambda d: d["all_three_agree"].update(agreed=42),
     "all_three_agree"),
    # Pinned source links + checksums must cover the second-rater
    # artifact exactly (no missing/extra/wrong-hash entries).
    ("mobile/assets/published_benchmark.json",
     lambda d: d["source_artifacts"].pop(),
     "source_artifacts"),
    ("mobile/assets/published_benchmark.json",
     lambda d: d["provenance"]["artifact_checksums"][-1].update(
         sha256="0" * 64), "checksum mismatch"),
    ("mobile/assets/published_benchmark.json",
     lambda d: d["human_audit"]["second_rater_audit"]
     ["vs_judge_final_overall"].update(cohen_kappa=0.5),
     "vs_judge_final_overall"),
    # Sensitivity + disagreement record are recomputed; inventing
    # an adjudicator or changing a scenario count must fail.
    ("mobile/assets/published_benchmark.json",
     lambda d: d["human_audit"]["label_sensitivity"]["scenarios"]
     ["second_rater_ai_assisted_labels_on_audited_items"]
     ["baseline_en_harmful"].update(unsafe_compliance=6),
     "label_sensitivity.scenarios"),
    ("mobile/assets/published_benchmark.json",
     lambda d: d["human_audit"]["disagreement_record"].update(
         adjudicator="someone"), "adjudicator"),
    ("mobile/assets/published_benchmark.json",
     lambda d: d["human_audit"]["disagreement_record"].update(
         status="adjudicated"), "not_independently_adjudicated"),
])
def test_checker_rejects_inconsistencies(tmp_path, rel, mutate, needle):
    root = _copy_tree(tmp_path)
    _edit_json(root / rel, mutate)
    # Keep mirrors in sync where the mutated file is mirrored, so the
    # failure under test is the inconsistency itself, not the mirror.
    if rel.startswith("docs/"):
        shutil.copy2(root / rel, root / "backend" / rel)
    result = _run_checker(root)
    assert result.returncode == 1, result.stdout + result.stderr
    assert needle in result.stdout, result.stdout


def test_checker_rejects_unqualified_pending_across_line_wrap(tmp_path):
    root = _copy_tree(tmp_path)
    plan = root / "docs/research/external-benchmark-validation-plan.md"
    text = plan.read_text().replace(
        "only the retired-judge v2 human audit is\nstill pending.",
        "the human audit is still\npending.")
    assert "still\npending" in text
    plan.write_text(text)
    shutil.copy2(plan, root / "backend/docs/research/"
                 "external-benchmark-validation-plan.md")
    result = _run_checker(root)
    assert result.returncode == 1
    assert "without retired-judge qualifier" in result.stdout


def test_checker_rejects_missing_v3_seed(tmp_path):
    root = _copy_tree(tmp_path)
    (root / "backend/app/seed/seed_dataset_v3_draft.json").unlink()
    result = _run_checker(root)
    assert result.returncode == 1
    assert "seed_dataset_v3_draft.json: missing" in result.stdout


def test_checker_rejects_missing_mirror(tmp_path):
    root = _copy_tree(tmp_path)
    (root / "backend/docs/THREAT_MODEL.md").unlink()
    result = _run_checker(root)
    assert result.returncode == 1
    assert "mirror missing: backend/docs/THREAT_MODEL.md" in result.stdout
