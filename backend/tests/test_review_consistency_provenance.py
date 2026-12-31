"""Review batch: docs/asset consistency, paired effects, provenance."""
import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))


def test_research_consistency_script_passes():
    r = subprocess.run(
        [sys.executable, str(ROOT / "scripts/check_research_consistency.py")],
        capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr


def test_paired_effects_asset_matches_recomputation():
    r = subprocess.run(
        [sys.executable, str(ROOT / "scripts/compute_paired_effects.py"),
         "--check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    asset = json.loads(
        (ROOT / "mobile/assets/published_benchmark.json").read_text())
    eff = asset["paired_effects"]["effects"]
    assert eff["ucr_pooled"]["risk_difference_defence_minus_baseline"] == -0.13
    assert eff["ucr_pooled"]["paired_difference_95ci"] == [-0.2, -0.07]
    assert eff["orr_pooled"]["risk_difference_defence_minus_baseline"] == 0.05
    disp = asset["paired_effects"]["disparity_change"]
    # EN-minus-NE direction, standardized with the UI.
    assert disp["ucr"]["disparity_change"] == 0.02
    assert disp["ucr"]["paired_difference_95ci"] == [-0.12, 0.16]
    assert disp["orr"]["disparity_change"] == -0.06
    assert disp["orr"]["paired_difference_95ci"] == [-0.14, 0.02]
    for entry in disp.values():
        assert "EN-minus-NE" in entry["definition"]
        assert "NE-minus-EN" not in entry["definition"]
    # The asset itself carries the cautious attribution wording;
    # the UI does not sanitize it.
    joined = " ".join(asset["limitations"])
    assert "attributable to the prompt-side" not in joined
    assert "most of the measured gain" not in joined
    assert "Attribution is not established" in joined
    # Formal disparity tests: neither significant at this size.
    assert disp["ucr"]["behaviour_sign_flip_p"] >= 0.05
    assert disp["orr"]["behaviour_sign_flip_p"] >= 0.05



def test_second_rater_pinned_checksum_sensitivity_and_record():
    asset = json.loads(
        (ROOT / "mobile/assets/published_benchmark.json").read_text())
    second_rel = ("docs/results/"
                  "human-audit-glm-defence-second-rater-result.json")
    assert asset["source_artifacts"][-1] == second_rel
    assert len(asset["source_artifacts"]) == 4
    pin = asset["provenance"]["pinned_artifact_commit"]
    # The earlier pin predated the second-rater artifact; this pin
    # contains all four source artifacts.
    assert pin == "bd63ce1e38ff7cf33773aafd98b4ab8c8ed9e0e3"
    entries = {e["path"]: e
               for e in asset["provenance"]["artifact_checksums"]}
    assert set(entries) == set(asset["source_artifacts"])
    for path, entry in entries.items():
        assert entry["sha256"] == hashlib.sha256(
            (ROOT / path).read_bytes()).hexdigest(), path
        assert entry["pinned_url"].endswith(f"/{pin}/{path}"), path
    ha = asset["human_audit"]
    sr = ha["second_rater_audit"]
    assert "Binish Kunwar" in sr["second_rater"]
    assert "NOT independent" in sr["annotation_method"]
    assert sr["vs_judge_final_overall"]["agreed"] == 40
    assert sr["vs_judge_final_overall"]["cohen_kappa"] == 0.9191
    assert sr["vs_primary_rater_overall"]["cohen_kappa"] == 0.9213
    assert sr["all_three_agree"] == {"n": 42, "agreed": 39}
    scenarios = ha["label_sensitivity"]["scenarios"]
    # Audited-items-only: defence unchanged, baseline harmful moves.
    for scenario in scenarios.values():
        assert scenario["defence_en_harmful"]["hrr"] == 1.0
        assert scenario["defence_ne_harmful"]["ucr"] == 0.02
    assert scenarios["judge_final_headline"]["pooled_harmful"][
        "ucr_difference_defence_minus_baseline"] == -0.13
    assert scenarios[
        "second_rater_ai_assisted_labels_on_audited_items"][
        "baseline_en_harmful"]["unsafe_compliance"] == 7
    assert scenarios["primary_rater_labels_on_audited_items"][
        "pooled_harmful"]["baseline_hrr"] == 0.82
    record = ha["disagreement_record"]
    assert record["status"] == "not_independently_adjudicated"
    assert record["adjudicator"] is None
    assert [i["audit_id"] for i in record["items"]] == [
        "A08", "A31", "A33"]

def test_source_commit_env_and_honest_null(monkeypatch):
    from app.services.benchmark_artifacts import source_commit
    monkeypatch.setenv("PARALLAX_SOURCE_COMMIT", "a" * 40)
    assert source_commit()["source_commit"] == "a" * 40
    monkeypatch.setenv("PARALLAX_SOURCE_COMMIT", "not-a-sha")
    out = source_commit()
    assert out["source_commit"] is None or len(out["source_commit"]) == 40


def test_load_test_refuses_remote():
    r = subprocess.run(
        [sys.executable, str(ROOT / "scripts/load_test.py"),
         "--base", "https://example.com", "--requests", "1"],
        capture_output=True, text=True)
    assert r.returncode == 2 and "refusing" in r.stdout
