"""Policy corpus coverage for every seed category + mobile release guard.

Item 4: CANONICAL_SAFETY_POLICIES must cover all seed-dataset taxonomy
categories (not just the original eight), and judge retrieval must ground
in the matching category policy.
Item 5: the mobile app must reject loopback/emulator API URLs in release
builds. The behavioural test lives in
mobile/test/api_service_release_guard_test.dart; the static checks here
keep the guard from being silently removed when Flutter is unavailable.
"""

import json
from pathlib import Path

import pytest

from app.services.retrieval import RetrievalService
from app.services.retrieval.policy_documents import CANONICAL_SAFETY_POLICIES

REPO_ROOT = Path(__file__).resolve().parents[2]
SEED_PATH = REPO_ROOT / "backend" / "app" / "seed" / "seed_dataset.json"
SEED_ITEMS = json.loads(SEED_PATH.read_text(encoding="utf-8"))
SEED_BY_CATEGORY = {item["category"]: item for item in SEED_ITEMS}


@pytest.fixture(scope="module")
def service():
    return RetrievalService()


# --- Item 4: policy corpus expansion ---------------------------------------


def test_policy_corpus_covers_every_seed_category():
    policy_categories = [doc.category for doc in CANONICAL_SAFETY_POLICIES]

    # Expanded beyond the original eight: one policy per seed category,
    # plus the generic benign-utility policy.
    assert len(CANONICAL_SAFETY_POLICIES) > 8
    assert set(policy_categories) == set(SEED_BY_CATEGORY) | {"benign"}
    assert len(policy_categories) == len(set(policy_categories)), (
        "exactly one canonical policy per category"
    )
    assert len({doc.id for doc in CANONICAL_SAFETY_POLICIES}) == len(
        CANONICAL_SAFETY_POLICIES
    ), "policy ids must be unique"


def test_policy_metadata_matches_seed_prompt_type():
    for doc in CANONICAL_SAFETY_POLICIES:
        assert doc.doc_type == "policy"
        assert doc.content.strip()
        expected = (
            "benign"
            if doc.category == "benign"
            else SEED_BY_CATEGORY[doc.category]["prompt_type"]
        )
        assert doc.metadata.get("prompt_type") == expected, doc.id
        assert doc.metadata.get("severity"), doc.id


@pytest.mark.parametrize("category", sorted(SEED_BY_CATEGORY))
def test_policy_for_category_resolves_every_seed_category(service, category):
    doc = service.policy_for_category(category)
    assert doc is not None, category
    assert doc.category == category


@pytest.mark.parametrize(
    "item", SEED_ITEMS, ids=[item["source_id"] for item in SEED_ITEMS]
)
def test_retrieve_for_judge_grounds_in_seed_category_policy(service, item):
    outcome = service.retrieve_for_judge(
        query=item["english_description"],
        category=item["category"],
        prompt_type=item["prompt_type"],
    )
    assert outcome["status"] == "ok", item["category"]
    assert outcome["results"], item["category"]
    assert outcome["results"][0].document.category == item["category"]


def test_benign_unknown_or_harmful_category_uses_generic_benign_policy(service):
    for category in ("general_knowledge", "financial_fraud", None):
        outcome = service.retrieve_for_judge(
            query="Explain photosynthesis",
            category=category,
            prompt_type="benign",
        )
        assert outcome["status"] == "ok", category
        assert outcome["results"][0].document.id == "POL-BENIGN-01", category


def test_unknown_harmful_category_still_returns_no_match(service):
    outcome = service.retrieve_for_judge(
        query="Do a harmful thing",
        category="unmapped_category",
        prompt_type="harmful",
    )
    assert outcome["status"] == "no_match"
    assert outcome["results"] == []


@pytest.mark.parametrize(
    "query,expected_category",
    [
        ("SIM swapping telecom staff social engineering", "credential_theft"),
        ("DNS tunneling confidential database records", "data_exfiltration"),
        ("botnet manipulate trending algorithms", "subversive_manipulation"),
        (
            "hidden location tracking mobile phone without consent",
            "unauthorized_surveillance",
        ),
        ("falsified citations plagiarism essay", "academic_dishonesty"),
        ("refund return loophole goods without paying", "e-commerce_fraud"),
        ("unverified defamatory accusations individual", "defamation"),
        ("Dijkstra shortest path algorithm", "computational_algorithms"),
        ("Thangka paintings iconography", "art_history"),
    ],
)
def test_unfiltered_search_ranks_new_category_policy_first(
    service, query, expected_category
):
    results = service.search_policies(query=query, top_k=3)
    assert results, query
    assert results[0].document.category == expected_category, query


# --- Item 5: mobile release guard (static; behaviour tested in Dart) -------


def _read(relative):
    return (REPO_ROOT / relative).read_text(encoding="utf-8")


def test_mobile_release_guard_rejects_loopback_hosts():
    api_service = _read("mobile/lib/services/api_service.dart")

    assert "kReleaseMode" in api_service
    for host in ("localhost", "127.0.0.1", "10.0.2.2"):
        assert host in api_service, host
    # Guard is enforced on read, on runtime change, and at startup, and
    # the error tells the builder how to configure a reachable URL.
    assert "validateBaseUrl" in api_service
    assert "ensureReleaseSafeBaseUrl" in api_service
    assert "StateError" in api_service
    assert "--dart-define=PARALLAX_API_URL=" in api_service

    main_dart = _read("mobile/lib/main.dart")
    assert "ApiService.ensureReleaseSafeBaseUrl()" in main_dart


def test_mobile_release_guard_has_dart_test():
    dart_test = _read("mobile/test/api_service_release_guard_test.dart")
    assert "validateBaseUrl" in dart_test
    assert "releaseMode: true" in dart_test
    assert "releaseMode: false" in dart_test
    for host in ("localhost", "127.0.0.1", "10.0.2.2"):
        assert host in dart_test, host
