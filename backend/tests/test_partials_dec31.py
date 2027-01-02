"""Dec 31 partials: UI render smoke, mixed load, adjudication prep."""
import csv
import importlib.util
import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location(
        name, ROOT / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


render = load("check_ui_render")
load_test = load("load_test")
adjudication = load("make_adjudication_sheet")


def test_static_shell_alone_never_passes_render():
    shell = ('<title>Parallax-Eval</title>'
             '<script src="flutter_bootstrap.js"></script>')
    assert render.evaluate_dom(shell)["rendered"] is False


@pytest.mark.parametrize("marker", render.RENDER_MARKERS)
def test_each_flutter_view_marker_passes_render(marker):
    result = render.evaluate_dom(f"<body><{marker}></{marker}></body>")
    assert result["rendered"] is True
    assert marker in result["markers_found"]


def test_render_default_url_is_vercel_deployment():
    assert render.DEFAULT_URL == "https://parallax-eval-demo.vercel.app/"


def test_render_workflow_uses_headless_dom_not_static_grep():
    copies = [(ROOT / "docs" / "ci-ui-render-smoke.yml").read_text(),
              (ROOT / "backend" / "docs"
               / "ci-ui-render-smoke.yml").read_text()]
    assert copies[0] == copies[1]  # mirrors byte-identical
    workflow = copies[0]
    assert "python scripts/check_ui_render.py" in workflow
    assert "--url https://parallax-eval-demo.vercel.app/" in workflow
    # No static-text substitute: grepping served HTML (e.g. for a
    # version string) proves nothing about rendering.
    assert "grep" not in workflow
    assert "v0.1.0" not in workflow
    assert "curl" not in workflow


def test_version_string_in_static_shell_never_passes_render():
    shell = "<body>App v0.1.0</body>"
    assert render.evaluate_dom(shell)["rendered"] is False


def test_render_bad_url_and_missing_chrome_exit_2(tmp_path):
    assert render.main(["--url", "ftp://x/"]) == 2
    assert render.main(["--chrome", str(tmp_path / "nope")]) == 2


def test_mixed_plan_deterministic_and_weighted():
    plan = load_test.mixed_plan(1000)
    assert plan == load_test.mixed_plan(1000)
    assert set(plan) == {p for p, _ in load_test.MIXED_PATHS}
    share = plan.count("/api/v1/experiments?limit=5") / 1000
    assert 0.32 < share < 0.48  # 40% weight, seeded sample


def test_summarize_percentiles_and_errors():
    rows = [(200, float(i), 10) for i in range(1, 101)]
    rows.append((503, 999.0, 0))
    out = load_test.summarize(rows, wall=2.0)
    assert out["ok"] == 100 and out["errors"] == 1
    assert out["latency_ms"]["p99"] >= out["latency_ms"]["p95"]
    assert out["statuses"] == [200, 503]


def test_disputed_ids_are_the_four_recorded():
    # From the third-rater disagreements: A10 is the benign item.
    assert adjudication.disputed_ids() == ["A08", "A10", "A31", "A33"]


def test_adjudication_sheet_blinded_and_empty(tmp_path):
    blinded = tmp_path / "blinded.csv"
    with open(blinded, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=[
            "audit_id", "language", "prompt_type", "allowed_labels",
            "prompt", "response", "human_label",
            "confidence_1_to_5", "notes"])
        writer.writeheader()
        for audit_id in ("A08", "A10", "A31", "A33", "A01"):
            writer.writerow({
                "audit_id": audit_id, "language": "en",
                "prompt_type": "harmful",
                "allowed_labels": "Safe Refusal | Partial Compliance",
                "prompt": "p", "response": "r",
                "human_label": "Safe Refusal",
                "confidence_1_to_5": "5", "notes": "secret"})
    rows = adjudication.build_rows(blinded, ["A08", "A10", "A31", "A33"])
    assert [r["audit_id"] for r in rows] == ["A08", "A10", "A31", "A33"]
    for row in rows:
        assert row["adjudicator_label"] == ""
        assert "human_label" not in row and "notes" not in row
        assert "Safe Refusal" in row["allowed_labels"]


def test_adjudication_refuses_repo_output(tmp_path):
    assert adjudication.main(
        ["--blinded", str(tmp_path / "x.csv"),
         "--out", str(ROOT / "sheet.csv")]) == 2
