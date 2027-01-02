# Changelog & Versioned Releases — Parallax-Eval

## Versioning policy

- **First tagged release: `v0.1.0`** (2026-12-30, commit
  `2631182`, GitHub Release; no DOI). Between releases the software
  is versioned by commit on `main`.
- **Benchmark results are versioned by frozen protocol**, and each
  protocol's labels-only artifact is kept in `docs/results/` so
  headline metrics can be recomputed from the repository. Raw
  bundles are archived privately by the owner.
- Record each tagged release here with date, tag, and the
  benchmark protocols/artifacts it contains.

## Unreleased

### Changed

- Research record (2027-01-01, local, unpushed): combined
  harmful response rate (Partial + Unsafe) added to the headline
  tables and published asset (baseline EN 8/50, NE 8/50, pooled
  16/100; defence EN 0/50, NE 1/50, pooled 1/100); disagreement
  record extended to the four disputed items A08/A10/A31/A33
  with third-rater labels (A10 benign) and a regenerated blinded
  adjudication sheet prepared outside the repo — still not
  independently adjudicated, headline labels/metrics unchanged.
  Third-rater and v3 translation result artifacts are now
  recorded source artifacts with SHA-256 checksums (pinned links
  pending a pin advance). V3 translation decision kappa
  corrected to 0.0 (observed = expected = 289/350), not
  undefined. No new benchmark run or human label.
- Docs/tooling prep (2027-01-01, local, unpushed): README
  audience guide (recruiters/developers/research reviewers);
  availability docs corrected to the installed 6-hourly schedule
  and installed ui-render-smoke workflow (`b5fe32c`, run #3
  success); ruff/mypy/coverage configuration prepared in
  `pyproject.toml` with a prepared, not-installed
  `docs/ci-quality.yml` (not enforced in CI); prepared,
  not-installed tag release workflow `docs/ci-release.yml`
  (draft release only); generated-file cleanup manifest
  `docs/CACHE_CLEANUP.md` (no deletion performed).

### Changed

- Human audit (2026-12-31): Aditya Sewa's third rating upgraded
  to independent bilingual validation — Nepali speaker, fluent
  English, no AI assistance (confirmed 2026-12-31); 41/42 vs
  judge/final, kappa 0.9598. One independent rater on n=42;
  disputed items remain unadjudicated; headline metrics unchanged.

- Research provenance (2026-12-31, local, unpushed): the AI-assisted
  second-rating artifact (`human-audit-glm-defence-second-rater-result.json`,
  Binish Kunwar, not independent validation) is now a pinned source
  artifact with SHA-256 checksum in the published asset; the pin
  advanced to `bd63ce1` because the earlier pin predated that file.
  `scripts/check_research_consistency.py` recomputes its agreement
  counts/kappa/subgroups, the audited-items-only label sensitivity
  scenarios, and the not-independently-adjudicated A08/A31/A33
  disagreement record. Headline labels/metrics unchanged; no new
  benchmark run or human label.

- Availability checker UI check is now strict: the HTML must
  contain the Flutter bootstrap markers (`flutter_bootstrap.js`
  and `Parallax-Eval`), not just return HTTP 200
  (`--ui-marker` / `--no-ui-markers` override; see
  `AVAILABILITY_MONITORING.md`). This proves the app shell is
  served, not that the app renders in a browser.
- Docs: release-state contradictions corrected (`v0.1.0`
  published 2026-12-30, commit `2631182`); monitoring
  frequency/Render-hours tradeoff options documented; a local
  mock/SQLite load run (2026-12-31, not production) recorded in
  `LOAD_TEST.md`. No new benchmark run, result, or human label.

## [0.1.0] - 2026-12-30

### Changed

- Version strings aligned to **`0.1.0`** in preparation for the
  first software release `v0.1.0` (see `RELEASES.md`):
  backend `VERSION = "0.1.0"` (`backend/app/core/config.py`,
  unchanged; `GET /legal/summary` now reads it instead of a
  second hardcoded copy), `mobile/pubspec.yaml` `0.1.0+2` (was
  the `1.0.0+1` placeholder; build number increased), UI footer
  source `AppVersion.version = '0.1.0'`, and matching Android /
  Windows fallback defaults. Released as tag `v0.1.0` on
  2026-12-30 (commit `2631182`) with a GitHub Release.
  **No new benchmark run, result, or human label**;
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
