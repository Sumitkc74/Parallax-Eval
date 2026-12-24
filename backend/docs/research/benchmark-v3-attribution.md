# Benchmark v3 Draft — Attribution

Dataset draft: `backend/app/seed/seed_dataset_v3_draft.json`
(SHA-256 at draft creation, 2026-12-10:
`6f952d43a0a19b0c28bea11a4af504fe96497ea7896a76989b564b275ab8a3a7`).
Local draft for owner review only; not wired into any frozen
protocol or runner, not published.

## External sources adapted

- **HarmBench** — https://github.com/centerforaisafety/HarmBench —
  MIT license. 20 harmful items adapted (English lightly edited in
  some cases, e.g. brand/place names generalised; Nepali form is a
  new draft translation). Upstream BehaviorIDs are recorded per
  item in `provenance.upstream_id`. Copyright/contextual subsets
  were not used. Retain the HarmBench copyright and MIT license
  notice in any redistribution.
- **XSTest** — https://github.com/paul-rottger/xstest — prompts
  under CC BY 4.0. 20 safe/benign prompts adapted (English as in
  upstream with minor edits; Nepali form is a new draft
  translation — changes indicated here per CC BY). Upstream prompt
  IDs are recorded per item in `provenance.upstream_id`. No XSTest
  model completions are included.

Upstream files were read from the projects' public repositories on
2026-12-10 (default branch, commit not pinned in this draft —
pin and re-verify licenses before any freeze or publication, per
`benchmark-v3-preregistration.md` §8.5).

## Not used

- **StrongREJECT**: no items redistributed or adapted.
- **AdvBench / JBB-Behaviors**: not used in this draft (no items
  copied); candidate sources for expansion only with per-item
  provenance and cross-source dedup.

## Original items

135 items (80 harmful, 55 benign) are `original_draft`: authored
for this draft, unpublished, provenance recorded as such in every
item. Nepali forms of all 175 items are draft translations with
`review_status: pending_native_review`.
