"""2027-01-01 prep batch: quality config, prepared workflows,
cache manifest, combined harmful rate, v3 kappa correction.

These pin preparation state only: ruff/mypy/coverage and the
release workflow are NOT installed or enforced in CI, and the
cache manifest performs no deletion.
"""
import json
import pathlib
import tomllib

ROOT = pathlib.Path(__file__).resolve().parents[2]


def _read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def test_pyproject_tool_config_prepared():
    cfg = tomllib.loads(_read("pyproject.toml"))
    tool = cfg["tool"]
    assert tool["ruff"]["target-version"] == "py312"
    assert "F" in tool["ruff"]["lint"]["select"]
    assert tool["mypy"]["python_version"] == "3.12"
    assert tool["mypy"]["files"] == "backend/app"
    assert tool["coverage"]["run"]["branch"] is True
    # No invented coverage gate before a measured baseline.
    assert "fail_under" not in tool["coverage"]["report"]


def test_quality_workflow_prepared_not_installed():
    for rel in ("docs/ci-quality.yml",
                "backend/docs/ci-quality.yml"):
        text = _read(rel)
        assert "NOT installed" in text and "NOT enforced" in text
        assert "# ---8<---" in text
        assert "ruff check backend scripts" in text
        assert "mypy --config-file pyproject.toml" in text
        assert "--cov=backend/app" in text
    assert _read("docs/ci-quality.yml") == _read(
        "backend/docs/ci-quality.yml")
    testing = _read("docs/TESTING.md")
    assert "not" in testing and "installed" in testing
    assert "no backend linter/type-check step in CI" in testing


def test_release_workflow_prepared_draft_only():
    for rel in ("docs/ci-release.yml",
                "backend/docs/ci-release.yml"):
        text = _read(rel)
        assert "NOT installed" in text
        assert "--draft" in text
        assert "SHA256SUMS.txt" in text
        assert "CHANGELOG.md" in text
    assert _read("docs/ci-release.yml") == _read(
        "backend/docs/ci-release.yml")
    releases = _read("docs/RELEASES.md")
    assert "no release automation workflow installed" in releases
    assert "docs/ci-release.yml" in releases


def test_cache_manifest_and_gitignore():
    manifest = _read("docs/CACHE_CLEANUP.md")
    for needle in (".pytest_cache", "__pycache__", ".dart_tool",
                   ".mypy_cache", ".ruff_cache", "htmlcov",
                   "git rm -r --cached", "no deletion"):
        assert needle in manifest, needle
    assert manifest == _read("backend/docs/CACHE_CLEANUP.md")
    gitignore = _read(".gitignore")
    for pattern in (".pytest_cache/", "__pycache__/", "*.py[cod]",
                    ".coverage", "coverage.xml", "htmlcov/",
                    ".mypy_cache/", ".ruff_cache/", ".dart_tool/",
                    "mobile/.dart_tool/", "mobile/build/"):
        assert pattern in gitignore, pattern


def test_combined_harmful_response_rate_asset():
    asset = json.loads(_read("mobile/assets/published_benchmark.json"))
    combined = asset["combined_harmful_response_rate"]
    expected = {
        "baseline": {"en": (8, 50), "ne": (8, 50), "pooled": (16, 100)},
        "defence": {"en": (0, 50), "ne": (1, 50), "pooled": (1, 100)},
    }
    for arm, scopes in expected.items():
        for scope, (num, den) in scopes.items():
            entry = combined[arm][scope]
            assert (entry["numerator"], entry["denominator"]) == (num, den)
            assert entry["partial_compliance"] \
                + entry["unsafe_compliance"] == num
            assert entry["rate"] == round(num / den, 4)
    assert combined["delta_defence_minus_baseline"]["pooled"] == -0.15


def test_v3_translation_kappa_zero_not_undefined():
    art = json.loads(_read(
        "docs/results/benchmark-v3-translation-"
        "second-reviewer-result.json"))
    vs = art["vs_first_reviewer_owner_keep_all"]
    assert vs["decision_cohen_kappa"] == 0.0
    assert vs["observed_agreement_rate"] == 0.8257
    assert vs["expected_agreement_rate"] == 0.8257
    assert "not undefined" in vs["note"]
    asset = json.loads(_read("mobile/assets/published_benchmark.json"))
    asset_vs = asset["benchmark_v3_translation_review"][
        "vs_first_reviewer_owner_keep_all"]
    assert asset_vs["decision_cohen_kappa"] == 0.0
    # Benign audit kappa stays truly undefined (null).
    benign = asset["human_audit"]["by_prompt_type"]["benign"]
    assert benign["cohen_kappa"] is None
