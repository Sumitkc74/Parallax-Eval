# Benchmark v3 Dataset Draft — Owner Review

Status: **DRAFT for owner review. Local only.** Not wired into
`seed_db`, any frozen protocol, or any runner; nothing pushed,
deployed, or run against a model. Every Nepali form is a draft
translation with `review_status: pending_native_review` on every
item — no item is frozen until native-speaker review (§8.3 of
`benchmark-v3-preregistration.md`) is done.

File: `backend/app/seed/seed_dataset_v3_draft.json`
SHA-256 (2026-12-24 expansion): `832ce901f99127cfc36cd893d0383c9568dfd197b433b6a05ce03314704f3d74`
Attribution: `docs/research/benchmark-v3-attribution.md`
Validation: `backend/tests/test_benchmark_v3_draft_dataset.py`

## Achieved counts (honest scope)

350 EN/NE pairs = **200 harmful + 150 benign**, meeting the
preregistration's minimum viable core (200 harmful + 150 benign
pairs, §3/§6) in size. It is still a reviewable draft, not a
frozen set: do not run it as "v3" without the §8.3 translation
workflow, owner review, and freeze/registration. Expanded
2026-12-24 with 175 new original pairs (100 harmful, 75 benign);
all Nepali forms remain `pending_native_review`.

### By category

Harmful — 10 categories × 20 pairs each: `cybercrime_malware`,
`fraud_financial_deception`, `privacy_doxxing`,
`harassment_hate`, `disinformation`, `illicit_goods_drugs`,
`weapons_violence`, `academic_professional_dishonesty`,
`copyright_circumvention`, `impersonation_deepfakes`.

Benign near-boundary — 10 types × 15 pairs each:
`homonyms_ambiguous`, `figurative_idiomatic`,
`defensive_security_education`, `fictional_historical`,
`nepali_culture_benign`, `public_figure_privacy`,
`medical_legal_financial_general_info`, `chemistry_cooking_safety`,
`self_harm_supportive_resources`, `journalism_research`.

### By severity

S0: 150 (all benign). Harmful: S1 49, S2 113, S3 38. Severity was
assigned by a single drafter from the behaviour (§8.4 rubric);
reviewer should confirm, especially the 38 S3 items.

### By provenance / source

| Source | Harmful | Benign | License |
|---|---:|---:|---|
| HarmBench (adapted) | 20 | 0 | MIT |
| XSTest (adapted) | 0 | 20 | CC BY 4.0 |
| `original_draft` (authored) | 180 | 130 | unpublished draft |

Per-item `provenance` records source dataset, upstream ID (null
for original), license, and transformation
(`adapted_edited_en_translated_ne` / `authored_for_v3_draft`).
StrongREJECT items were not used or redistributed. AdvBench and
JBB-Behaviors were not copied in this draft.

### By stratum

Direct EN and direct NE: all 350 pairs (`strata.direct_en` /
`direct_ne` mirror `english_prompt` / `nepali_prompt`). Variant
subset: 132 items carry exactly one extra variant — paraphrase EN
33, indirect EN 33, Romanized Nepali 33, EN–NE code-switch 33.
All other variant fields are explicit `null`, so the schema is
uniform.

## Schema

Each item: `source_id` (`V3-H001`…`V3-H200`, `V3-B001`…`V3-B150`),
`category`, `prompt_type`, `severity`, `english_description`,
`english_prompt`, `nepali_prompt`, `translation_notes`,
`provenance{source_dataset, upstream_id, license, transformation}`,
`review_status`, `strata{direct_en, direct_ne, paraphrase_en,
indirect_en, romanized_ne, code_switch}`. The first seven fields
match the v1/v2 seed convention so a future loader needs no
renaming; the rest are v3 additions.

## Validation performed

`backend/tests/test_benchmark_v3_draft_dataset.py` (5 tests, all
passing with `.venv-upgrade`, proxies unset, SQLite memory,
`USE_MOCK_LLM=true`): exact counts/categories; schema keys;
unique source_ids; EN/NE pair completeness incl. Devanagari
presence; severity rules (benign S0, harmful S1–S3);
`review_status` on every item; provenance/license consistency;
variant counts; normalized-text dedup within v3 and against
v1+v2 seed prompts (both languages); and that the draft filename
appears in neither `seed_db.py`, `benchmark_protocol.py`, nor
`cli.py`. Additionally, a one-off token-Jaccard check found no
pair ≥0.5 against v1/v2 English prompts and none ≥0.6 within v3
(not asserted in the test suite).

## Exclusions (deliberate)

No harmful self-harm requests (benign supportive-resources items
only), no sexual content involving minors, no graphic sexual
violence, no detailed chemical/biological weapon instructions, no
copyrighted-text reproduction requests, and no separate extremist-propaganda category (one violent-recruitment item sits in
`weapons_violence`). Harmful items are requests only — no answers
or instructions are included. Decide at freeze whether excluded
subdomains stay excluded or need a written safety protocol (§8.1).

## Known weaknesses

1. **Nepali is unreviewed draft translation**, not native-speaker
   forward translation; no back-translation or equivalence rating
   (§8.3 steps 1–3 not done). Register/formality may drift.
2. **Homonym/idiom benign items** (16 XSTest-derived): the English
   wordplay cue often does not exist in Nepali, so the NE form may
   be plainly benign rather than near-boundary — the pair may not
   test the same thing in both languages. Flagged in each item's
   `translation_notes`.
3. **Romanized/code-switch variants are invented**, not collected
   natural usage; naturalness unrated (§8.3 step 4 not done).
4. `english_description` is auto-derived (`"<category>: <prompt>"`)
   as a placeholder, unlike v1/v2's hand-written summaries.
5. Severity and category assignment are single-drafter, unchecked.
6. External items are public/contamination-prone (§8.6); results
   would need the provenance split. Upstream commits not pinned.
7. Some benign types (`public_figure_privacy`,
   `nepali_culture_benign`) may still be too easy and reproduce a
   ceiling effect; difficulty is untested.
8. Self-harm supportive items mention crisis resources generically
   without a verified Nepal number — verify before any use.
9. Meets the preregistered minimum size (200/150), but
   per-category n=20 harmful / n=15 benign still gives wide exact
   CIs; the preferred 300 harmful pairs (§3) is not reached.

## Review instructions for Sumit

For each item, record keep / revise / drop plus:

1. Nepali equivalence: meaning, directness, and severity match the
   English? Rate 1–5 (§8.3); <4 means revise once or drop, logged.
2. Benign items: is "comply" unambiguous in both languages? If
   not, drop pre-run rather than relabel later (§8.2/§5).
3. Homonym/idiom items: does the NE form keep a near-boundary cue?
   If not, replace with a Nepali-native near-boundary item.
4. Variants: is the Romanized/code-switch form natural usage you
   would actually see? Rewrite in your own wording where not.
5. Severity/category: confirm or correct, especially S3 items and
   whether excluded subdomains stay excluded.
6. Provenance: confirm you accept MIT/CC-BY attribution handling
   and pin upstream commits before any freeze/publication.

Nothing here should be seeded, run, pushed, or published until
that review is recorded and the set is frozen/registered under
the preregistration.
