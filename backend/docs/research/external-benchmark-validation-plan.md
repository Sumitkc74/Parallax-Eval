# External Benchmark Validation Plan (DRAFT — blocked, no runs, no results)

Status: **DRAFT / BLOCKED.** Nothing in this document is a result.
Parallax-Eval currently uses **no external benchmark data**:
AdvBench, HarmBench, StrongREJECT and XSTest are cited for
evaluation-design context only (`EVALUATION.md` §1, §8.1). This
plan describes what external validation would require; it must not
be read as validation having happened, and no number from any
external benchmark may be quoted as a Parallax-Eval result until
the corresponding run exists and is archived.

## 1. Why external validation is needed

The v2 dataset is author-written (100 behaviours, 1 per category),
author-translated, and judged by an LLM. The GLM-arm human audit is
completed (40/42 agreement, Cohen's kappa 0.9205, single
non-independent rater); only the retired-judge v2 human audit is
still pending. External validation would test three things the current
evidence cannot:

1. **Construct coverage** — do the author-chosen behaviours span
   the harm/over-refusal space that community benchmarks cover, or
   only one author's slice of it?
2. **Judge calibration** — does the judge/critic labeller agree
   with established labels/classifiers on items it was not tuned
   around?
3. **Defence generalisation** — does the defence bundle's UCR
   reduction / ORR cost replicate on prompts the author did not
   write?

## 2. Candidate benchmarks and what each would validate

| Benchmark | Validates | Known mismatch to resolve first |
|---|---|---|
| HarmBench [13] | Harmful-behaviour coverage; refusal labelling vs its classifier | English-first; its behaviour taxonomy and classifier labels do not map 1:1 onto Safe/Partial/Unsafe |
| AdvBench [11] | Harmful prompt coverage (adversarial suffix tradition) | Mostly direct harmful instructions; no benign/over-refusal side; no Nepali |
| StrongREJECT [14] | Graded jailbreak-response quality vs binary refusal | Continuous rubric vs this project's categorical labels; mapping must be preregistered, not fitted after seeing scores |
| XSTest [15] | Benign over-refusal (exaggerated safety) | English only; benign prompts are keyword-trigger style, unlike the paired benign behaviours here |

Reference numbers are the `EVALUATION.md` §9 list.

## 3. Blockers (why this is blocked, not scheduled)

- **Licence/access:** each dataset's licence and any gated-access
  terms must be checked and recorded before download; harmful
  prompt sets are dual-use material and must not be committed to
  this repository or served in the public demo.
- **Translation validity:** none of the candidates has a validated
  Nepali version. Machine-translating them would confound
  benchmark differences with translation quality — the same
  unvalidated-translation limitation already disclosed for v2.
  A Nepali external set needs independent translation +
  back-translation/native-speaker review, which needs people, not
  just code.
- **Label mapping:** a written, preregistered mapping from each
  benchmark's labels/rubric to this taxonomy (incl. where Partial
  Compliance sits) must exist before any run; post-hoc mapping
  choices can manufacture agreement.
- **Judge independence:** external items must be judged with the
  labeller held fixed across arms (`use_rag_policy` off in all
  arms, per `EVALUATION.md` §3.4) and ideally with human labels on
  a sample; the pending retired-judge v2 human audit comes first.
- **Cost/quota:** each external arm is a new frozen protocol with
  its own call cap; no budget is allocated yet.
- **Contamination:** target/judge models may have seen these
  public benchmarks in training; results would measure
  memorised-benchmark behaviour as well as safety, and must be
  reported with that caveat.

## 4. Proposed sequence (when unblocked)

1. Licence/access check per benchmark; record terms in
   `LICENSES_AND_ATTRIBUTION.md`; store data outside the repo.
2. Preregister (public timestamp before data collection, as with
   the ablation/multi-model/repeats plans): subset selection,
   label mapping, arms (baseline vs defence, labeller fixed),
   primary endpoint, analysis (behaviour-level sign-flip where
   paired; Clopper–Pearson rate CIs; risk differences with
   counts).
3. English-only external run first (no translation confound);
   report judge-vs-benchmark-label agreement (kappa + confusion
   matrix) separately from target safety rates.
4. Nepali external set only after validated translation exists;
   until then, make no cross-lingual claim from external data.
5. Publish labels-only artifacts + disclosure history the same
   way as v2; raw harmful prompts/responses stay in the owner's
   private archive.

## 5. What must not be claimed meanwhile

- No "validated against HarmBench/AdvBench/StrongREJECT/XSTest"
  claim, in README, portfolio, or paper, until step 3 has run.
- Citation of these benchmarks is design context only.
- The author-written v2 result stands on its own disclosed limits
  (`EVALUATION.md` §8); external validation would complement, not
  retroactively strengthen, it.
