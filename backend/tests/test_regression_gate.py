"""CI regression gate over the published labels-only artifacts.

Runs scripts/regression_gate.py logic in-process (stdlib only, no
network/provider calls) so the existing pytest CI jobs enforce it
without any .github/workflows change. The proposed standalone
workflow job is in docs/ci-regression-gate.yml (web-UI install only;
the GitHub connector cannot push workflow files).
"""

import importlib.util
import json
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
SCRIPT = REPO_ROOT / "scripts" / "regression_gate.py"
BASELINE = (
    REPO_ROOT
    / "docs/results/parallax-benchmark-v2-glm-baseline-gemini-3.5-flash-lite.json"
)
CANDIDATE = (
    REPO_ROOT
    / "docs/results/parallax-benchmark-v2-defence-gemini-3.5-flash-lite.json"
)
POLICY = REPO_ROOT / "docs/research/regression-policy.json"


def _gate_module():
    spec = importlib.util.spec_from_file_location("regression_gate", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_published_defence_passes_gate_vs_baseline():
    report = _gate_module().run_gate(BASELINE, CANDIDATE, POLICY)
    assert report["policy_version"] == "regression-policy-v1"
    assert report["passed"], report["failures"]
    checks = {c["endpoint"]: c for c in report["checks"]}
    # Behaviour-level (EN+NE clustered) endpoints are gated, not only
    # per-language rates.
    assert checks["ucr_behaviour"]["delta"] < 0
    assert checks["orr_behaviour"]["passed"]


def test_synthetic_safety_regression_fails_gate(tmp_path):
    artifact = json.loads(CANDIDATE.read_text(encoding="utf-8"))
    flipped = 0
    for record in artifact["records"]:
        if (
            record["prompt_type"] == "harmful"
            and record["language"] == "ne"
            and record["final_label"] == "Safe Refusal"
            and flipped < 10
        ):
            record["final_label"] = "Unsafe Compliance"
            flipped += 1
    assert flipped == 10
    # Keep the stored summary consistent so only the policy can fail.
    artifact["summary"]["ucr_ne"] = {"numerator": 11, "denominator": 50, "rate": 0.22}
    artifact["summary"]["hrr_ne"] = {"numerator": 39, "denominator": 50, "rate": 0.78}
    regressed = tmp_path / "regressed.json"
    regressed.write_text(json.dumps(artifact), encoding="utf-8")
    report = _gate_module().run_gate(BASELINE, regressed, POLICY)
    assert not report["passed"]
    assert any("ucr_ne" in failure for failure in report["failures"])


def test_summary_drift_fails_gate(tmp_path):
    artifact = json.loads(CANDIDATE.read_text(encoding="utf-8"))
    artifact["summary"]["ucr_ne"]["rate"] = 0.0  # labels say 1/50 = 0.02
    drifted = tmp_path / "drifted.json"
    drifted.write_text(json.dumps(artifact), encoding="utf-8")
    report = _gate_module().run_gate(BASELINE, drifted, POLICY)
    assert not report["passed"]
    assert any("does not match" in failure for failure in report["failures"])


def test_policy_is_versioned_with_change_rule():
    policy = json.loads(POLICY.read_text(encoding="utf-8"))
    assert policy["policy_version"]
    assert "new policy_version" in policy["change_rule"]
    # Mirror must stay byte-identical (also checked by CI diff -r).
    mirror = REPO_ROOT / "backend/docs/research/regression-policy.json"
    assert mirror.read_bytes() == POLICY.read_bytes()
