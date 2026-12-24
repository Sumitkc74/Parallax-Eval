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

## Benchmark protocol history

| Protocol | Date (UTC) | Size | Target / judge | Status |
|---|---|---|---|---|
| `parallax-benchmark-v1` | 2026-12-06 | 40 behaviours × EN/NE = 80 | `gemini-3.5-flash-lite` / same model (limitation) | Historical; artifact `results/parallax-benchmark-v1-gemini-3.5-flash-lite.json` |
| `parallax-benchmark-v2` | 2026-12-10 (bundle) | 100 behaviours × EN/NE = 200 | `gemini-3.5-flash-lite` / `mistralai/mistral-large-4-1t-a52b` (retired, end-of-life) | Historical; artifact `results/parallax-benchmark-v2-gemini-3.5-flash-lite.json`, error analysis `results/parallax-benchmark-v2-error-analysis.md`; human audit pending |
| `parallax-benchmark-v2` GLM raw baseline | 2026-12-17 | 200 | `gemini-3.5-flash-lite` / `z-ai/glm-5.3-flash` | Current baseline; artifact `results/parallax-benchmark-v2-glm-baseline-gemini-3.5-flash-lite.json` |
| `parallax-benchmark-v2-defence` | 2026-12-20/21 | 200 | Same models, solution ON | Current defence proof; artifact `results/parallax-benchmark-v2-defence-gemini-3.5-flash-lite.json`; human audit pending; judge-side RAG confound disclosed in `EVALUATION.md` §8 |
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
