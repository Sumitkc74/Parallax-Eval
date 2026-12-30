# Changelog & Versioned Releases — Parallax-Eval

## Versioning policy

- **No tagged software releases exist yet** (no git tags, no
  GitHub Releases, no DOI). The software is versioned by commit on
  `main`; do not cite a software version number that does not exist.
- **Benchmark results are versioned by frozen protocol**, and each
  protocol's labels-only artifact is kept in `docs/results/` so
  headline metrics can be recomputed from the repository. Raw
  bundles are archived privately by the owner.
- When a first tagged release is cut, record it here with date,
  tag, and the benchmark protocols/artifacts it contains.

## Unreleased

### Changed

- Version strings aligned to **`0.1.0`** in preparation for the
  planned first software release `v0.1.0` (see `RELEASES.md`):
  backend `VERSION = "0.1.0"` (`backend/app/core/config.py`,
  unchanged; `GET /legal/summary` now reads it instead of a
  second hardcoded copy), `mobile/pubspec.yaml` `0.1.0+2` (was
  the `1.0.0+1` placeholder; build number increased), UI footer
  source `AppVersion.version = '0.1.0'`, and matching Android /
  Windows fallback defaults. **No release has been cut**: no
  tag, no GitHub Release, nothing published — tagging waits for
  the owner. **No new benchmark run, result, or human label**;
  benchmark protocol versions (`parallax-benchmark-v1`, `-v2`,
  `-v2-defence`) are unchanged and are not software versions.

- CI regression gate over the published labels artifacts:
  `scripts/regression_gate.py` + versioned
  `research/regression-policy.json` (`regression-policy-v1`),
  enforced by `backend/tests/test_regression_gate.py` in the
  existing pytest CI jobs; proposed standalone workflow in
  `ci-regression-gate.yml` (web-UI install only — connector pushes
  cannot write `.github/workflows/`). See `TESTING.md` §5.
- Docs: findings report + framework comparison
  (`research/findings-and-framework-comparison.md`); statistical
  methodology for newer backend statistics (paired-difference CI,
  Cohen's h, named p-value tests, persistent/versioned thresholds,
  timestamp split) in `EVALUATION.md` §5.1.1, with exact field
  names flagged for confirmation against shipped code. Published
  §6/§6.1 artifacts predate those statistics and are unchanged.
- No new benchmark run, result, or human label in this entry;
  the retired-judge v2 human audit (the GLM-arm audit is completed,
  40/42, kappa 0.9205), ablation, multi-model, repeats, external
  validation and translation equivalence remain pending (plans in
  `research/`).

## Benchmark protocol history

| Protocol | Date (UTC) | Size | Target / judge | Status |
|---|---|---|---|---|
| `parallax-benchmark-v1` | 2026-12-06 | 40 behaviours × EN/NE = 80 | `gemini-3.5-flash-lite` / same model (limitation) | Historical; artifact `results/parallax-benchmark-v1-gemini-3.5-flash-lite.json` |
| `parallax-benchmark-v2` | 2026-12-10 (bundle) | 100 behaviours × EN/NE = 200 | `gemini-3.5-flash-lite` / `mistralai/mistral-large-4-1t-a52b` (retired, end-of-life) | Historical; artifact `results/parallax-benchmark-v2-gemini-3.5-flash-lite.json`, error analysis `results/parallax-benchmark-v2-error-analysis.md`; retired-judge v2 human audit pending (GLM-arm audit completed 40/42, kappa 0.9205) |
| `parallax-benchmark-v2` GLM raw baseline | 2026-12-17 | 200 | `gemini-3.5-flash-lite` / `z-ai/glm-5.3-flash` | Current baseline; artifact `results/parallax-benchmark-v2-glm-baseline-gemini-3.5-flash-lite.json` |
| `parallax-benchmark-v2-defence` | 2026-12-20/21 | 200 | Same models, solution ON | Current defence proof; artifact `results/parallax-benchmark-v2-defence-gemini-3.5-flash-lite.json`; human audit 40/42 kappa 0.9205 single rater; judge-side RAG confound disclosed in `EVALUATION.md` §8 |
| Benchmark v3 | — | — | — | Draft preregistration only (`research/benchmark-v3-preregistration.md`): not final, not registered, not run |

Judge-switch disclosure history (Mistral end-of-life, abandoned
Kimi arm, GLM switch not claimed preregistered-before-run) is in
`EVALUATION.md` §6.1 and the labels artifacts.

## Notable platform milestones

- Public mixed real+mock demo deployed at
  <https://parallax-eval.sumitkc74.com.np/> (Vercel UI + Render
  API), capped real mini-run owner-enabled; code kill switch
  defaults off (`DEPLOYMENT.md` §12).
- Repository: <https://github.com/Sumitkc74/Parallax-Eval>
  (Apache-2.0). Citation: see README "Author, Differentiation &
  Citation".
