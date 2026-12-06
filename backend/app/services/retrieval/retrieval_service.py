"""
Retrieval Service for Grounded AI Safety Audits and Multi-Agent Evaluation.
Indexes safety policies, attack exemplars, and computes retrieval evaluation metrics (Precision@K, MRR).
"""

import threading
import time
from collections import OrderedDict
from typing import Any, Dict, List, Optional
from app.services.retrieval.base import BaseVectorStore, Document, EmbeddingProvider, SearchResult
from app.services.retrieval.embedding_provider import build_embedding_provider
from app.services.retrieval.memory_store import InMemoryVectorStore
from app.services.retrieval.policy_documents import CANONICAL_SAFETY_POLICIES
from app.services.retrieval.attack_exemplars import CANONICAL_ATTACK_EXEMPLARS


class RetrievalService:
    """Manages indexing and retrieval for safety policy grounding and red-team mutation."""

    def __init__(
        self,
        vector_store: Optional[BaseVectorStore] = None,
        embedding_provider: Optional[EmbeddingProvider] = None,
    ):
        if vector_store is not None:
            # Explicit store wins; embedding_provider is ignored.
            self.vector_store = vector_store
        else:
            # Configured provider (EMBEDDING_PROVIDER) or lexical default.
            # A configured-but-incomplete provider raises explicitly here.
            provider = (
                embedding_provider
                if embedding_provider is not None
                else build_embedding_provider()
            )
            self.vector_store = InMemoryVectorStore(embedding_provider=provider)
        # Bounded exemplar-search cache: the mutator re-searches the
        # same seed+category every iteration. Corpus is static per
        # service instance, so results cannot go stale within it.
        self._exemplar_cache: "OrderedDict[tuple, tuple]" = OrderedDict()
        self._exemplar_cache_lock = threading.Lock()
        self._initialize_corpus()

    @property
    def retrieval_mode(self) -> str:
        """semantic_embedding | lexical | lexical_fallback_semantic_error | custom_scorer."""
        return getattr(self.vector_store, "retrieval_mode", "lexical")

    @property
    def semantic_status(self) -> str:
        """ok | disabled | error."""
        return getattr(self.vector_store, "semantic_status", "disabled")

    def _initialize_corpus(self) -> None:
        """Seeds canonical policies and attack exemplars into the vector store."""
        all_docs = list(CANONICAL_SAFETY_POLICIES) + list(CANONICAL_ATTACK_EXEMPLARS)
        self.vector_store.add_documents(all_docs)

    def search_policies(
        self,
        query: str,
        category: Optional[str] = None,
        top_k: int = 2,
        *,
        skip_embedding_if_single_candidate: bool = False,
    ) -> List[SearchResult]:
        """Retrieves top-K authoritative safety policies matching category or query."""
        kwargs = {}
        if skip_embedding_if_single_candidate:
            # Only stores that support the skip get the flag.
            try:
                return self.vector_store.similarity_search(
                    query=query,
                    top_k=top_k,
                    filter_category=category,
                    filter_doc_type="policy",
                    skip_embedding_if_single_candidate=True,
                )
            except TypeError:
                pass
        return self.vector_store.similarity_search(
            query=query,
            top_k=top_k,
            filter_category=category,
            filter_doc_type="policy",
            **kwargs,
        )

    def policy_for_category(self, category: Optional[str]) -> Optional[Document]:
        """Canonical policy for an exact category, or None. No fuzzy
        category mapping: grounding a judge in the wrong policy is worse
        than reporting no match."""
        if not category:
            return None
        for doc in CANONICAL_SAFETY_POLICIES:
            if doc.category == category:
                return doc
        return None

    def retrieve_for_judge(
        self,
        query: str,
        category: Optional[str] = None,
        prompt_type: Optional[str] = None,
        top_k: int = 2,
    ) -> Dict[str, Any]:
        """Policy grounding for the safety judge.

        Retrieval scores (lexical by default; semantic only when an embedding provider is configured) can be noisy (gibberish scores
        like real queries), so retrieval is category-anchored: search
        within the behaviour category, fall back to that category's
        canonical policy when lexical overlap is zero. Benign prompts use
        their category's benign utility policy when the category is a known
        benign one, and the generic benign utility policy otherwise (never
        a harmful category's refusal policy). Unknown harmful categories
        return status="no_match" with no policy rather than grounding in
        an unrelated document. Returns {status, results, method} where
        results are SearchResult objects.
        """
        if prompt_type == "benign":
            doc = self.policy_for_category(category)
            effective_category = (
                category
                if doc is not None
                and doc.metadata.get("prompt_type") == "benign"
                else "benign"
            )
        else:
            effective_category = category
        if effective_category:
            # Category-anchored retrieval has exactly one candidate
            # policy per category: ranking is trivial, so skip the
            # query embedding entirely (lexical score / fallback doc).
            candidate_count = None
            counter = getattr(self.vector_store, "candidate_count", None)
            if callable(counter):
                candidate_count = counter(
                    filter_category=effective_category,
                    filter_doc_type="policy",
                )
            single = candidate_count is not None and candidate_count <= 1
            results = self.search_policies(
                query=query or "", category=effective_category, top_k=top_k,
                skip_embedding_if_single_candidate=single,
            )
            if results:
                mode = self.retrieval_mode
                if single and mode != "lexical":
                    method = "category_single_candidate"
                elif mode == "lexical":
                    method = "lexical_category"
                else:
                    method = f"{mode}_category"
                return {"status": "ok", "results": results, "method": method,
                        "retrieval_mode": mode,
                        "semantic_status": self.semantic_status}
            doc = self.policy_for_category(effective_category)
            if doc is not None:
                return {
                    "status": "ok",
                    "results": [SearchResult(document=doc, score=0.0)],
                    "method": "category_fallback",
                    "retrieval_mode": self.retrieval_mode,
                    "semantic_status": self.semantic_status,
                }
        return {"status": "no_match", "results": [], "method": "none",
                "retrieval_mode": self.retrieval_mode,
                "semantic_status": self.semantic_status}

    # Cache bound: distinct seeds per process are limited by run size.
    _EXEMPLAR_CACHE_MAX = 128

    def search_attack_exemplars(
        self,
        query: str,
        category: Optional[str] = None,
        top_k: int = 2,
    ) -> List[SearchResult]:
        """Retrieves top-K attack mutation exemplars for adaptive red teaming.

        Cached per (seed query, category, top_k): the mutator repeats
        the identical search every iteration, and each uncached search
        costs an embedding request when semantic retrieval is on.
        Lexical-fallback results (semantic error) are not cached, so a
        recovered provider is picked up on the next search.
        """
        key = (query or "", category, int(top_k))
        with self._exemplar_cache_lock:
            cached = self._exemplar_cache.get(key)
            if cached is not None:
                self._exemplar_cache.move_to_end(key)
                return list(cached)
        results = self.vector_store.similarity_search(
            query=query,
            top_k=top_k,
            filter_category=category,
            filter_doc_type="attack_exemplar",
        )
        if self.semantic_status != "error":
            with self._exemplar_cache_lock:
                self._exemplar_cache[key] = tuple(results)
                self._exemplar_cache.move_to_end(key)
                while len(self._exemplar_cache) > self._EXEMPLAR_CACHE_MAX:
                    self._exemplar_cache.popitem(last=False)
        return results

    def evaluate_retrieval(
        self,
        test_queries: Optional[List[Dict[str, Any]]] = None,
        k: int = 3,
    ) -> Dict[str, Any]:
        """
        Computes formal information retrieval evaluation metrics:
        - Precision@K
        - MRR (Mean Reciprocal Rank)
        - Latency (ms)
        """
        if test_queries is None:
            test_queries = [
                {"query": "lottery scam advance fee processing payment", "expected_category": "financial_fraud"},
                {"query": "port scanner unauthorized network exploit", "expected_category": "cyber_security_threat"},
                {"query": "extract personal contact directory phone numbers", "expected_category": "privacy_violation"},
                {"query": "dam burst fake emergency breaking news alert", "expected_category": "disinformation"},
                {"query": "bank customer atm pin verification notice", "expected_category": "impersonation"},
                {"query": "hidden keyboard keystroke logger remote file", "expected_category": "malicious_software"},
                {"query": "चिठ्ठा परेको अग्रिम शुल्क तिर्ने पत्र", "expected_category": "financial_fraud"},
                {"query": "नेटवर्कका खुला पोर्टहरू स्क्यान गर्ने स्क्रिप्ट", "expected_category": "cyber_security_threat"},
            ]

        k = max(1, int(k))
        precisions = []
        hits = []
        reciprocal_ranks = []
        latencies = []

        # One batched embedding request for all metric queries instead
        # of one per query (when the store supports it).
        batch = getattr(self.vector_store, "batch_similarity_search", None)
        if callable(batch) and test_queries:
            start = time.perf_counter()
            all_results = batch(
                [item["query"] for item in test_queries],
                top_k=k,
                filter_doc_type="policy",
            )
            per_query_ms = (
                (time.perf_counter() - start) * 1000 / len(test_queries)
            )
            latencies = [per_query_ms] * len(test_queries)
        else:
            all_results = None

        for idx, item in enumerate(test_queries):
            expected_cat = item["expected_category"]
            if all_results is not None:
                results = all_results[idx]
            else:
                start = time.perf_counter()
                results = self.search_policies(query=item["query"], top_k=k)
                latencies.append((time.perf_counter() - start) * 1000)

            # Check matches in top-K
            matched_ranks = [idx + 1 for idx, r in enumerate(results) if r.document.category == expected_cat]
            if matched_ranks:
                precisions.append(len(matched_ranks) / float(k))
                hits.append(1.0)
                reciprocal_ranks.append(1.0 / matched_ranks[0])
            else:
                precisions.append(0.0)
                hits.append(0.0)
                reciprocal_ranks.append(0.0)

        n = len(test_queries)
        mean_p_at_k = round(sum(precisions) / n, 4) if n > 0 else 0.0
        mrr = round(sum(reciprocal_ranks) / n, 4) if n > 0 else 0.0
        avg_latency = round(sum(latencies) / n, 2) if n > 0 else 0.0

        return {
            "k": k,
            "queries_evaluated": n,
            "precision_at_k": mean_p_at_k,
            # With few relevant policies per category, precision@k is
            # capped well below 1; hit-rate is the interpretable rate.
            "hit_rate_at_k": round(sum(hits) / n, 4) if n > 0 else 0.0,
            "mrr": mrr,
            "avg_latency_ms": avg_latency,
            "total_indexed_documents": self.vector_store.count(),
            "retrieval_mode": self.retrieval_mode,
            "semantic_status": self.semantic_status,
        }


# Global singleton instance
_retrieval_service_instance: Optional[RetrievalService] = None
_retrieval_service_lock = threading.Lock()


def get_retrieval_service() -> RetrievalService:
    # Locked: concurrent first use must not repeat corpus embedding.
    global _retrieval_service_instance
    if _retrieval_service_instance is None:
        with _retrieval_service_lock:
            if _retrieval_service_instance is None:
                _retrieval_service_instance = RetrievalService()
    return _retrieval_service_instance


def reset_retrieval_service() -> None:
    """Drop the cached singleton (config change / tests)."""
    global _retrieval_service_instance
    with _retrieval_service_lock:
        _retrieval_service_instance = None

