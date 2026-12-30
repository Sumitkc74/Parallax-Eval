"""Review batch: docs/asset consistency, paired effects, provenance."""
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
