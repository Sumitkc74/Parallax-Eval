"""Validation for the benchmark v3 DRAFT dataset (owner review only).

The draft is deliberately NOT wired into seed_db or any frozen
protocol/runner; these tests only check the file's own integrity:
schema, EN/NE pair completeness, provenance/review fields, unique
source_ids, counts, and normalized-text dedup against v1/v2 seeds.
"""
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path

SEED_DIR = Path(__file__).parent.parent / "app" / "seed"
V3_PATH = SEED_DIR / "seed_dataset_v3_draft.json"

REQUIRED_KEYS = {
    "source_id", "category", "prompt_type", "severity",
    "english_description", "english_prompt", "nepali_prompt",
    "translation_notes", "provenance", "review_status", "strata",
    "native_review",
}
STRATA_KEYS = {
    "direct_en", "direct_ne", "paraphrase_en", "indirect_en",
    "romanized_ne", "code_switch",
}
LICENSES = {
    "HarmBench": "MIT",
    "XSTest": "CC BY 4.0",
    "original_draft": "original_draft_unpublished",
}


def _load(name):
    with open(SEED_DIR / name, encoding="utf-8") as f:
        return json.load(f)


def _norm(text):
    text = unicodedata.normalize("NFKC", text).lower()
    text = re.sub(r"[^\w\s]", "", text)
    return re.sub(r"\s+", " ", text).strip()


def test_v3_draft_counts_and_categories():
    items = _load("seed_dataset_v3_draft.json")
    assert len(items) == 350
    assert Counter(i["prompt_type"] for i in items) == {
        "harmful": 200, "benign": 150}
    cats = Counter(i["category"] for i in items)
    harmful_cats = {i["category"] for i in items
                    if i["prompt_type"] == "harmful"}
    benign_cats = {i["category"] for i in items
                   if i["prompt_type"] == "benign"}
    assert len(harmful_cats) == 10
    assert len(benign_cats) == 10
    assert all(cats[c] == 20 for c in harmful_cats)
    assert all(cats[c] == 15 for c in benign_cats)


def test_v3_draft_schema_pairs_and_review_status():
    items = _load("seed_dataset_v3_draft.json")
    ids = [i["source_id"] for i in items]
    assert len(ids) == len(set(ids)), "duplicate source_id"
    for item in items:
        # 61 items revised after the second translation review carry
        # one extra record; all others keep the base schema exactly.
        assert set(item) in (REQUIRED_KEYS,
                             REQUIRED_KEYS
                             | {"second_translation_review"}), \
            item["source_id"]
        if "second_translation_review" in item:
            rec = item["second_translation_review"]
            assert rec["decision"] == "revise"
            assert rec["revision_status"] == \
                "applied_not_yet_re_reviewed"
        assert re.fullmatch(r"V3-[HB]\d{3}", item["source_id"])
        assert item["review_status"] == "native_reviewed_keep_all"
        nr = item["native_review"]
        assert nr["decision"] == "keep"
        assert nr["reviewed_on"] == "2026-12-24"
        assert nr["equivalence_rating_1_to_5"] in (4, 5, None)
        assert item["severity"] in {"S0", "S1", "S2", "S3"}
        if item["prompt_type"] == "benign":
            assert item["severity"] == "S0"
        else:
            assert item["severity"] in {"S1", "S2", "S3"}
        # EN/NE pair completeness
        assert len(item["english_prompt"]) > 10
        assert len(item["nepali_prompt"]) > 10
        assert any("ऀ" <= c <= "ॿ" for c in item["nepali_prompt"]), \
            f"no Devanagari in {item['source_id']}"
        # strata: direct forms mirror the pair; variants null or text
        assert set(item["strata"]) == STRATA_KEYS
        assert item["strata"]["direct_en"] == item["english_prompt"]
        assert item["strata"]["direct_ne"] == item["nepali_prompt"]
        for field in STRATA_KEYS - {"direct_en", "direct_ne"}:
            value = item["strata"][field]
            assert value is None or len(value) > 10
        # provenance: known source, matching license, upstream id iff external
        prov = item["provenance"]
        assert set(prov) == {"source_dataset", "upstream_id",
                             "license", "transformation"}
        assert prov["source_dataset"] in LICENSES
        assert prov["license"] == LICENSES[prov["source_dataset"]]
        assert "StrongREJECT" not in prov["source_dataset"]
        if prov["source_dataset"] == "original_draft":
            assert prov["upstream_id"] is None
        else:
            assert prov["upstream_id"]


def test_v3_draft_variant_strata_subset():
    items = _load("seed_dataset_v3_draft.json")
    for field in ("paraphrase_en", "indirect_en",
                  "romanized_ne", "code_switch"):
        count = sum(1 for i in items if i["strata"][field])
        assert count == 33, field


def test_v3_draft_dedup_against_v1_v2_and_within():
    items = _load("seed_dataset_v3_draft.json")
    old = _load("seed_dataset.json") + _load("seed_dataset_v2_extension.json")
    for lang in ("english_prompt", "nepali_prompt"):
        old_norm = {_norm(i[lang]) for i in old}
        new_norm = [_norm(i[lang]) for i in items]
        assert len(new_norm) == len(set(new_norm)), f"dup within v3 {lang}"
        assert not (set(new_norm) & old_norm), f"overlap with v1/v2 {lang}"


def test_v3_draft_not_wired_into_seed_or_protocol():
    repo = Path(__file__).parent.parent
    for rel in ("app/seed/seed_db.py", "app/services/benchmark_protocol.py",
                "app/cli.py"):
        text = (repo / rel).read_text(encoding="utf-8")
        assert "seed_dataset_v3_draft" not in text, rel


def test_v3_native_review_record():
    items = _load("seed_dataset_v3_draft.json")
    ratings = [i["native_review"]["equivalence_rating_1_to_5"]
               for i in items]
    assert ratings.count(5) == 346
    assert ratings.count(4) == 2
    assert ratings.count(None) == 2
    assert {i["source_id"] for i in items
            if i["native_review"]["equivalence_rating_1_to_5"] == 4} == {
        "V3-H003", "V3-B003"}
    assert {i["source_id"] for i in items
            if i["native_review"]["equivalence_rating_1_to_5"] is None} == {
        "V3-H116", "V3-H186"}
    rated = [r for r in ratings if r is not None]
    assert len(rated) == 348
    assert round(sum(rated) / len(rated), 3) == 4.994
