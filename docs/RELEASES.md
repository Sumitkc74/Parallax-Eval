# Versioned releases — Parallax-Eval

How software versions are numbered, recorded, and tagged. This is
preparation only: **no tag, GitHub Release, or package has been cut
by writing this document.** Cutting the first release is an owner
decision (see "First release" below).

## Current version state (honest, as of 2026-12-29)

- **No tagged software releases exist yet**: no git tags in this
  repository, no GitHub Releases, no DOI, and no published package
  or container image. The software is versioned by commit on
  `main`. Do not cite a software version number that does not
  exist; cite the commit hash instead (see `CHANGELOG.md`).
- The in-code version strings are **aligned to `0.1.0`** in
  preparation for the planned first release (step 3 below, done
  locally 2026-12-29):
  - Backend: `VERSION = "0.1.0"` in `backend/app/core/config.py`.
    This is what `GET /health` / `GET /ready` report, what the
    OpenAPI document carries, and what `GET /legal/summary`
    reports (it reads `settings.VERSION`, not a second hardcoded
    copy).
  - Mobile/web app: `version: 0.1.0+2` in `mobile/pubspec.yaml`
    (`0.1.0` is the version name, `+2` the build number, bumped
    from the previous placeholder build `+1`), and the UI footer
    source `AppVersion.version` in
    `mobile/lib/config/app_version.dart` is `'0.1.0'` to match.
    Platform fallback defaults (Android `build.gradle`, Windows
    `Runner.rc`) carry the same `0.1.0` / build 2; generated
    Flutter files regenerate from `pubspec.yaml` at build time.
  Alignment is preparation, not a release: until the owner cuts
  the `v0.1.0` tag, a `/health` response or UI footer saying
  `0.1.0` only proves which aligned string the deployed code
  carries, not that "v0.1.0" was released. Do not cite `v0.1.0`
  as a released version yet.
- **Benchmark protocols are versioned separately** from the
  software: `parallax-benchmark-v1`, `parallax-benchmark-v2` (plus
  its GLM baseline and `-defence` arms) are frozen evaluation
  protocols with labels-only artifacts in `docs/results/`, recorded
  in `CHANGELOG.md`. A benchmark protocol version is not a software
  version, and a software release must state which protocol
  artifacts it contains rather than implying new results.

## Versioning scheme

Semantic Versioning (`MAJOR.MINOR.PATCH`), tagged as `vX.Y.Z`
(for example `v0.1.0`). While the project is pre-1.0 research/demo
software, the usual pre-1.0 reading applies:

- **PATCH** (`0.1.1`): bug fixes, docs corrections, dependency
  patches — no behaviour or API change a user could rely on.
- **MINOR** (`0.2.0`): new features or endpoints, and — while
  pre-1.0 — breaking API/config changes, called out explicitly in
  the changelog entry. (After 1.0, breaking changes require MAJOR.)
- **MAJOR** (`1.0.0`): reserved for the first release the owner is
  willing to present as a stable public version, and after that
  for breaking changes.
- Pre-releases use a suffix (`v0.2.0-rc.1`) and are never the
  version the public demo claims to run.
- The mobile build number (`+N` in `pubspec.yaml`) increases by one
  for every store/web build, independent of the version name.
- Dataset/protocol changes do **not** bump the software version by
  themselves; they are recorded as new frozen protocols in
  `CHANGELOG.md`. If a release ships a new protocol artifact, its
  changelog entry names it.

One number, everywhere: at release time the backend `VERSION`, the
`pubspec.yaml` version name, the changelog heading, the git tag,
and the GitHub Release title all carry the same `X.Y.Z`. If they
disagree, the release is not ready.

## Changelog discipline

`docs/CHANGELOG.md` (mirrored byte-identically to
`backend/docs/CHANGELOG.md`; CI fails on mirror drift) is the
release record.

- Every user-visible change, API/config change, dataset/protocol
  artifact, and notable fix gets an entry under **Unreleased** in
  the same commit or pull request that makes the change — not
  reconstructed later from memory.
- Group entries as Added / Changed / Fixed / Removed / Security
  (omit empty groups). Write for a reader deciding whether to
  upgrade or cite: what changed and what it affects, in plain
  English, not commit-message shorthand.
- Say plainly when an entry contains **no new benchmark run,
  result, or human label**, so a software release is never misread
  as new research evidence. Mock-provider output is never listed
  as a result.
- At release time, "Unreleased" becomes a dated heading
  (`## [0.1.0] - YYYY-MM-DD`, UTC date) and a fresh empty
  "Unreleased" section is started above it.
- Released sections are not rewritten. If a released entry turns
  out to be wrong, add a correction note in a later entry (and, if
  it affects cited numbers, in `EVALUATION.md` too) rather than
  silently editing history.

## Release process (tagging steps)

Run these only on the owner's explicit word to release. For the
planned first release, step 3 (version-string alignment to
`0.1.0` / `0.1.0+2`) has been done locally; every other step —
freeze/verify on the tagged commit, changelog finalisation,
tagging, publishing, deploying — has not.

1. **Freeze and verify.** Working tree clean on `main`; CI green
   on the exact commit to be tagged (backend SQLite + Postgres,
   integration, Flutter, dependency audit, secret scan); docs
   mirror in sync (`diff -r docs backend/docs`); full test suite
   run, not just the changed area.
2. **Pick the number** per the scheme above and record the choice
   in the changelog heading.
3. **Align the version strings** to that number in the same commit:
   `VERSION` in `backend/app/core/config.py` and `version:` in
   `mobile/pubspec.yaml` (bump the `+N` build number too). Grep for
   the old numbers so no stale version survives in docs or UI.
4. **Finalise the changelog**: date the section, start a new
   Unreleased, and state which benchmark protocol artifacts the
   release contains.
5. **Tag** (annotated tag, on the verified commit):
   `git tag -a vX.Y.Z -m "Parallax-Eval vX.Y.Z"` and, only on the
   owner's word to publish, `git push origin vX.Y.Z`.
6. **GitHub Release** from the tag: title `Parallax-Eval vX.Y.Z`,
   body copied from the changelog section, with the commit hash
   and the contained protocol artifacts named. No binaries are
   published today (source-only release); if that changes, attach
   checksums (SHA-256) for every artifact.
7. **Deploy and verify.** Deploy that exact commit (Vercel UI +
   Render API, see `DEPLOYMENT.md` §12), then confirm
   `GET /health` on the API reports `version: X.Y.Z` and the UI
   loads — a pushed tag is not proof the demo runs it. Record the
   deployed commit alongside the release notes.
8. **If something is wrong after tagging:** do not move or delete
   a published tag. Fix forward with a patch release (`X.Y.Z+1`)
   and note the problem in its changelog entry; mark the bad
   GitHub Release as such.

There is no release automation workflow today; the steps above are
manual. Automating them (for example a tag-triggered workflow)
needs a workflow file installed by the owner and is out of scope
for this preparation.

## First release (planned `v0.1.0`; tag not yet cut)

Planned first tag: **`v0.1.0`** — it matches the backend's
existing version string, and pre-1.0 honestly signals
research/demo software with known pending work (independent
validation, ablation, multi-model runs; see `EVALUATION.md` §8)
rather than a stable 1.0. The version-string alignment for it
(step 3) is done locally: backend `VERSION = "0.1.0"`,
`mobile/pubspec.yaml` `0.1.0+2` (down from the old `1.0.0+1`
placeholder, build number still increased), UI footer source
`AppVersion.version = '0.1.0'`. Benchmark protocol versions
(`parallax-benchmark-v1`, `-v2`, `-v2-defence`) are unchanged —
they are not software versions and this alignment adds no new
benchmark run, result, or human label.

Blocked/partial, named:

- **No release cut** — tagging `v0.1.0`, pushing the tag, and
  creating a GitHub Release all wait for the owner's explicit
  word. Nothing has been tagged, pushed, or published by the
  alignment above.
- **Changelog not finalised for a release** — the alignment is
  recorded under Unreleased in `CHANGELOG.md`; dating a
  `[0.1.0]` section happens at tag time (step 4).
- **No DOI / archival deposit** (for example Zenodo) — needs an
  owner account and a decision on what is archived; not created.
- **No published package or container image** — releases would be
  source-only until the owner chooses a registry.
