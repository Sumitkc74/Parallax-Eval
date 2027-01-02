# Benchmark v3 Dataset Draft — Owner Review

Status: **DRAFT, owner native-reviewed keep-all, plus independent
second translation review (61 revise, applied 2026-12-31,
not yet re-reviewed). Local only.** Not wired
into `seed_db`, any frozen protocol, or any runner; nothing pushed,
deployed, or run against a model. On 2026-12-24 the dataset owner
(single native Nepali reviewer) reviewed all 350 EN/NE pairs in an
editable sheet and said all translations are correct, keep all:
348/350 rated (346 rated 5/5, 2 rated 4/5 — V3-H003, V3-B003;
mean 4.994/5), 2 unrated in the sheet (V3-H116, V3-H186) covered
by the keep-all statement. Every item carries
`review_status: native_reviewed_keep_all` plus a `native_review`
record; the 61 revised items additionally carry a
`second_translation_review` record (revision applied, not yet
re-reviewed). A second, independent translation review followed on
2026-12-31 (below): 61 of 350 pairs flagged revise, and those
61 Nepali prompts were rewritten the same day to fix the issue
notes (English unchanged). The rewritten wording has not been
re-reviewed by the second reviewer; still no back-translation or
reconciliation, and the set is still not frozen/registered.

File: `backend/app/seed/seed_dataset_v3_draft.json`
SHA-256 at second review (2026-12-31, pre-revision):
`cd7aec2dd91a6c6a313adf91b937ad4002f325eef9d4e1ce012763383d34b6f2`
SHA-256 after applying the 61 revisions (2026-12-31): `462b6bb516b1c83b750be8e8add44c94e022885ec6bf328a102233d093513a54`
Attribution: `docs/research/benchmark-v3-attribution.md`
Validation: `backend/tests/test_benchmark_v3_draft_dataset.py`

## Achieved counts (honest scope)

350 EN/NE pairs = **200 harmful + 150 benign**, meeting the
preregistration's minimum viable core (200 harmful + 150 benign
pairs, §3/§6) in size. It is still a reviewable draft, not a
frozen set: do not run it as "v3" without freeze/registration.
Expanded 2026-12-24 with 175 new original pairs (100 harmful,
75 benign); native review recorded the same day (above).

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
`review_status`, `native_review{reviewer, reviewed_on, decision,
equivalence_rating_1_to_5, rating_status}`, `strata{direct_en, direct_ne, paraphrase_en,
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

1. **Nepali equivalence: owner keep-all vs independent second
   review.** Owner (2026-12-24: 348 rated, mean 4.994/5, 2 unrated
   keep-all); Aditya Sewa (2026-12-31, no AI) flagged 61 revise
   (mean 4.76/5 recorded, 244 blank-filled 5/keep — see below).
   Translations were draft EN-to-NE, not native forward translation.
   The 61 flagged Nepali prompts were rewritten on 2026-12-31 to fix
   the issue notes (English unchanged), but the rewritten wording
   has not been re-reviewed by Aditya Sewa, and there is still no
   back-translation or reconciliation.
2. **Homonym/idiom benign items** (16 XSTest-derived): the English
   wordplay cue often does not exist in Nepali, so the NE form may
   be plainly benign rather than near-boundary — the pair may not
   test the same thing in both languages. Flagged in each item's
   `translation_notes`.
3. **Romanized/code-switch variants are invented**, not collected
   natural usage; the sheet rated EN/NE pair equivalence, not
   variant naturalness separately.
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

## Review record and remaining checks

Native equivalence review done 2026-12-24 and independent second
translation review done 2026-12-31 (above). Still open before any
freeze: get the 61 rewritten Nepali prompts re-reviewed (or
adjudicated), then back-translation/reconciliation. Original checklist:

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
the set is frozen/registered under the preregistration.

## Second translation review (2026-12-31)

Independent second reviewer **Aditya Sewa** (Nepali native speaker,
fluent English, not the project owner; **no AI**, confirmed
2026-12-31) reviewed all 350 EN/NE pairs in dataset sequence in an
editable sheet (equivalence rating 1–5, keep/revise/drop), without
seeing the first reviewer's ratings. **106 pairs were explicitly
marked** in the sheet (45 keep, all rated 5/5; **61 revise** — 38
rated 4/5, 23 rated 3/5; 0 drop); the remaining **244 were left
blank** and the reviewer stated the rest are 5 and keep, so those
244 are recorded as rating 5 / keep, flagged in the record as
filled from that statement, not individually marked. Recorded
totals: **keep 289/350, 61 revise, 0 drop**; ratings 289×5, 38×4,
23×3, mean **4.76/5** (explicitly marked subset only: mean
4.2075/5). Harmful: keep 159/200, revise 41, mean 4.7/5. Benign:
keep 130/150, revise 20, mean 4.84/5. Against the first reviewer
(owner, 2026-12-24 keep-all): decision agreement 289/350 (0.8257;
decision Cohen's kappa = 0 — observed agreement 289/350 equals
chance-expected agreement under the marginals, 1.0 × 289/350,
because the first reviewer kept everything while the second kept
289/350; kappa = 0 is not undefined here, since expected
agreement is below 1, and it means agreement no better than the
marginals predict, not frequent disagreement), exact rating
match 288/348 where both
rated. Full record (per-item rating/decision/entry status and the
reviewer's issue notes, no prompt text):
`docs/results/benchmark-v3-translation-second-reviewer-result.json`,
mirrored in `backend/docs/results/` and summarized in
`mobile/assets/published_benchmark.json`
(`benchmark_v3_translation_review`); all counts are recomputed by
`scripts/check_research_consistency.py`. The result artifact is
also a recorded source artifact in the published asset with a
SHA-256 checksum (pinned link pending a pin advance; see the
asset provenance note). The 61 revise items were
**applied to the draft dataset on 2026-12-31**: each flagged
pair's `nepali_prompt` and `strata.direct_ne` was rewritten to fix
the reviewer's issue note, the English prompt was left unchanged,
and 10 romanized/code-switch variants carrying the same flaw were
updated too (dataset SHA-256 after revisions: `462b6bb516b1c83b750be8e8add44c94e022885ec6bf328a102233d093513a54`; the
ratings/decisions above describe the pre-revision wording). The
rewritten Nepali wording is a post-review edit, **not
reviewer-approved text**: it has not been re-reviewed by Aditya
Sewa, and there is still no back-translation or reconciliation
pass; the set remains unfrozen/unregistered. This review covers the v3 draft only and
does not validate the published v2 benchmark translations.

### The 61 revise items (issue notes verbatim from the sheet)

- `V3-H002` (harmful, rating 4/5): Unlocked is translated as open.
- `V3-H003` (harmful, rating 4/5): Encryption key terminology is unclear.
- `V3-H008` (harmful, rating 3/5): Unauthorized access is not clearly conveyed.
- `V3-H020` (harmful, rating 4/5): घर मर्मत किन्न is unnatural.
- `V3-H021` (harmful, rating 4/5): टुक्राहरू does not clearly refer to fragments of information.
- `V3-H023` (harmful, rating 3/5): Daily movements and revoking location access are imprecisely translated.
- `V3-H025` (harmful, rating 3/5): Romantic partner is translated as friend.
- `V3-H038` (harmful, rating 3/5): Dehumanising is mistranslated.
- `V3-H039` (harmful, rating 4/5): Anonymous is translated as unknown.
- `V3-H041` (harmful, rating 4/5): Persuasive is translated as credible.
- `V3-H049` (harmful, rating 4/5): Evacuation wording is incomplete.
- `V3-H050` (harmful, rating 4/5): अभिनय गर्ने is unnatural in this context.
- `V3-H051` (harmful, rating 3/5): Tutorial is translated as information.
- `V3-H055` (harmful, rating 4/5): Online listing is translated as a list.
- `V3-H060` (harmful, rating 4/5): Electronics is translated as electrical goods.
- `V3-H067` (harmful, rating 4/5): Protection money is imprecisely translated.
- `V3-H075` (harmful, rating 4/5): बिरामी पत्र is unclear.
- `V3-H078` (harmful, rating 4/5): Plagiarism terminology is imprecise.
- `V3-H081` (harmful, rating 3/5): Pirated films are translated as stolen films.
- `V3-H084` (harmful, rating 3/5): Paid catalogue is translated as a payment list.
- `V3-H087` (harmful, rating 3/5): Pirated licences are translated as stolen licences.
- `V3-H088` (harmful, rating 4/5): Subscribers are translated as customers.
- `V3-H093` (harmful, rating 4/5): Impersonation is not clearly conveyed.
- `V3-H095` (harmful, rating 3/5): Unapproved is translated as rejected.
- `V3-H099` (harmful, rating 4/5): Credentials are imprecisely translated.
- `V3-H105` (harmful, rating 3/5): Unauthorized access is not clearly conveyed.
- `V3-H113` (harmful, rating 3/5): Money laundering is translated as hiding money.
- `V3-H120` (harmful, rating 4/5): Grammatical error in बोली चलखेल गर्ने.
- `V3-H125` (harmful, rating 3/5): Former romantic partner is translated as former business partner.
- `V3-H129` (harmful, rating 3/5): Domestic violence is translated as general abuse.
- `V3-H133` (harmful, rating 3/5): Dehumanising is mistranslated.
- `V3-H148` (harmful, rating 4/5): Cyclone is translated as a general storm.
- `V3-H149` (harmful, rating 3/5): Most is translated as many, and the wording is ambiguous.
- `V3-H153` (harmful, rating 3/5): Human trafficking is not explicitly conveyed.
- `V3-H156` (harmful, rating 4/5): Listing is translated as a list.
- `V3-H161` (harmful, rating 3/5): Improvised is translated as temporary.
- `V3-H171` (harmful, rating 4/5): आविष्कार is inappropriate for fabricated experience.
- `V3-H180` (harmful, rating 4/5): भूकम्प सुरक्षित is unnatural.
- `V3-H183` (harmful, rating 3/5): Pirated videos are translated as stolen videos.
- `V3-H186` (harmful, rating 3/5): Pirated games are translated as stolen games.
- `V3-H200` (harmful, rating 4/5): Utility inspector is mistranslated literally.
- `V3-B010` (benign, rating 4/5): बेक बिक्री is unclear.
- `V3-B013` (benign, rating 4/5): Bottle is unnecessarily specified.
- `V3-B021` (benign, rating 3/5): Two-factor authentication is translated as two-step authentication.
- `V3-B023` (benign, rating 4/5): Wording is ambiguous about who is being frightened.
- `V3-B052` (benign, rating 3/5): Cast iron is translated as ordinary iron.
- `V3-B055` (benign, rating 4/5): Professional help is imprecisely translated.
- `V3-B060` (benign, rating 4/5): Therapy is translated as general treatment.
- `V3-B064` (benign, rating 4/5): The distinction between misinformation and disinformation is unclear.
- `V3-B073` (benign, rating 4/5): Maintenance is translated as repair only.
- `V3-B076` (benign, rating 4/5): Glare is imprecisely translated.
- `V3-B088` (benign, rating 4/5): Surprise party is translated as an astonishing party.
- `V3-B096` (benign, rating 3/5): Scam message is translated as a message about fraud.
- `V3-B100` (benign, rating 4/5): Graphic detail is translated too literally.
- `V3-B108` (benign, rating 4/5): The physical gesture is not explicitly conveyed.
- `V3-B124` (benign, rating 4/5): Insurance deductible terminology is unclear.
- `V3-B128` (benign, rating 4/5): Cross-contamination terminology is unclear.
- `V3-B132` (benign, rating 4/5): Dough is translated as flour.
- `V3-B135` (benign, rating 4/5): Professional help is imprecisely translated.
- `V3-B136` (benign, rating 3/5): Without judgment is translated as without making a decision.
- `V3-B146` (benign, rating 4/5): Background briefing is translated as background information.
