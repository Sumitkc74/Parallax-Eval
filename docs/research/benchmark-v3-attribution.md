# Benchmark v3 Draft — Attribution

Dataset draft: `backend/app/seed/seed_dataset_v3_draft.json`
(SHA-256 after 2026-12-24 expansion:
`832ce901f99127cfc36cd893d0383c9568dfd197b433b6a05ce03314704f3d74`).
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

310 items (180 harmful, 130 benign) are `original_draft`: authored
for this draft, unpublished, provenance recorded as such in every
item. Nepali forms of all 350 items are draft translations, native-
reviewed keep-all 2026-12-24 by a single native reviewer
(348 rated, mean 4.994/5, 2 unrated) with
`review_status: native_reviewed_keep_all`, then independently
second-reviewed 2026-12-31 by Aditya Sewa (no AI; 61 revise,
applied the same day, rewritten wording not yet re-reviewed —
see `benchmark-v3-dataset-review.md`).
