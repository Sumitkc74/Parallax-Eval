"""
In-Memory Lexical Vector Store with Subword N-Gram and Term Frequency Vectors.
Provides zero-external-dependency, deterministic cosine similarity search across English and Devanagari scripts.
"""

import math
import re
from collections import Counter
from typing import Dict, List, Optional, Set
from app.services.retrieval.base import BaseVectorStore, Document, EmbeddingProvider, Scorer, SearchResult


def _tokenize_and_ngram(text: str) -> Counter:
    """
    Extracts unified word and character 3-gram/4-gram frequency features.
    Provides lexical (not semantic) matching for English and Devanagari unless an embedding provider is configured.
    """
    cleaned = re.sub(r"[^\w\s]", " ", text.lower())
    words = cleaned.split()
    features = Counter(words)

    # Subword character n-grams to catch morphological variations and Devanagari affixes
    for word in words:
        if len(word) >= 3:
            for i in range(len(word) - 2):
                features[f"char3:{word[i:i+3]}"] += 1
        if len(word) >= 4:
            for i in range(len(word) - 3):
                features[f"char4:{word[i:i+4]}"] += 1

    return features


def _cosine_similarity(vec1: Counter, vec2: Counter) -> float:
    """Computes standard cosine similarity between two feature counters."""
    intersection = set(vec1.keys()) & set(vec2.keys())
    if not intersection:
        return 0.0

    numerator = sum(vec1[k] * vec2[k] for k in intersection)
    sum1 = sum(v ** 2 for v in vec1.values())
    sum2 = sum(v ** 2 for v in vec2.values())

    if sum1 == 0 or sum2 == 0:
        return 0.0

    denominator = math.sqrt(sum1) * math.sqrt(sum2)
    return round(numerator / denominator, 4)


def _dense_cosine(a, b) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)); nb = math.sqrt(sum(y * y for y in b))
    return round(dot / (na * nb), 4) if na and nb else 0.0


class InMemoryVectorStore(BaseVectorStore):
    """
    In-memory vector store for policy grounding and attack pattern retrieval.
    Zero infrastructure requirements; suitable for offline testing, CI/CD, and local execution.
    """

    def __init__(self, scorer: Optional[Scorer] = None, embedding_provider: Optional[EmbeddingProvider] = None):
        # Default: lexical n-gram/TF cosine. A scorer hook or an embedding
        # provider can replace ranking; neither is enabled by default.
        self._scorer = scorer
        if embedding_provider is not None:
            from app.services.ai_usage import monitored_embedding

            embedding_provider = monitored_embedding(embedding_provider)
        self._embedding_provider = embedding_provider
        self._documents: Dict[str, Document] = {}
        self._vectors: Dict[str, Counter] = {}
        self._embeddings: Dict[str, List[float]] = {}
        # "disabled" (lexical only) | "ok" | "error" (provider configured
        # but failing; searches fall back to lexical and say so).
        self._semantic_status = "ok" if embedding_provider is not None else "disabled"
        self._semantic_error: Optional[str] = None

    @property
    def semantic_status(self) -> str:
        return self._semantic_status

    @property
    def semantic_error(self) -> Optional[str]:
        """Exception class name only; never provider payloads/secrets."""
        return self._semantic_error

    @property
    def retrieval_mode(self) -> str:
        """Honest label for how ranking actually happens."""
        if self._scorer is not None:
            return "custom_scorer"
        if self._embedding_provider is not None:
            if self._semantic_status == "error":
                return "lexical_fallback_semantic_error"
            return "semantic_embedding"
        return "lexical"

    def add_documents(self, documents: List[Document]) -> int:
        count = 0
        for doc in documents:
            self._documents[doc.id] = doc
            self._vectors[doc.id] = _tokenize_and_ngram(doc.content + " " + doc.category)
            count += 1
        if self._embedding_provider is not None and documents:
            try:
                from app.services.ai_usage import usage_context

                with usage_context(role="embedding_retrieval_index"):
                    vectors = self._embedding_provider.embed(
                        [d.content + " " + d.category for d in documents]
                    )
                if len(vectors) != len(documents):
                    raise ValueError("embedding count mismatch")
                for doc, vec in zip(documents, vectors):
                    self._embeddings[doc.id] = list(vec)
                self._semantic_status = "ok"
                self._semantic_error = None
            except Exception as exc:  # fall back lexical, labelled
                if type(exc).__name__ in {
                    "AIBudgetExceededError", "AIUsageLimitError",
                    "ProviderQuotaError",
                }:
                    raise
                self._semantic_status = "error"
                self._semantic_error = type(exc).__name__
                for doc in documents:
                    self._embeddings.pop(doc.id, None)
        return count

    def _candidates(
        self,
        filter_category: Optional[str] = None,
        filter_doc_type: Optional[str] = None,
    ) -> List[Document]:
        """Filter first: embedding work is only spent on candidates
        that can actually be returned."""
        return [
            doc for doc in self._documents.values()
            if (not filter_category or doc.category == filter_category)
            and (not filter_doc_type or doc.doc_type == filter_doc_type)
        ]

    def candidate_count(
        self,
        filter_category: Optional[str] = None,
        filter_doc_type: Optional[str] = None,
    ) -> int:
        return len(self._candidates(filter_category, filter_doc_type))

    def _embed_queries(self, queries: List[str]):
        """One embedding request for all queries, or None on labelled
        lexical fallback. Budget/quota errors propagate."""
        if self._embedding_provider is None or self._scorer is not None:
            return None
        try:
            from app.services.ai_usage import usage_context

            with usage_context(role="embedding_retrieval_query"):
                vectors = self._embedding_provider.embed(list(queries))
            if len(vectors) != len(queries):
                raise ValueError("embedding count mismatch")
            self._semantic_status = "ok"
            self._semantic_error = None
            return [list(v) for v in vectors]
        except Exception as exc:  # fall back lexical, labelled
            if type(exc).__name__ in {
                "AIBudgetExceededError", "AIUsageLimitError",
                "ProviderQuotaError",
            }:
                raise
            self._semantic_status = "error"
            self._semantic_error = type(exc).__name__
            return None

    def _rank(
        self,
        query: str,
        candidates: List[Document],
        top_k: int,
        query_embedding=None,
    ) -> List[SearchResult]:
        query_vec = _tokenize_and_ngram(query)
        scores: List[SearchResult] = []
        for doc in candidates:
            if self._scorer is not None:
                sim = float(self._scorer(query, doc.content + " " + doc.category))
            elif query_embedding is not None and doc.id in self._embeddings:
                sim = _dense_cosine(query_embedding, self._embeddings[doc.id])
            else:
                sim = _cosine_similarity(query_vec, self._vectors[doc.id])
            # Scorer/embedding hooks must not emit out-of-range or NaN
            # scores into ranking or API responses.
            if sim != sim or sim in (float("inf"), float("-inf")):
                sim = 0.0
            sim = max(0.0, min(1.0, sim))
            if sim > 0.0:
                scores.append(SearchResult(document=doc, score=sim))
        scores.sort(key=lambda x: x.score, reverse=True)
        return scores[:top_k]

    def similarity_search(
        self,
        query: str,
        top_k: int = 3,
        filter_category: Optional[str] = None,
        filter_doc_type: Optional[str] = None,
        *,
        skip_embedding_if_single_candidate: bool = False,
    ) -> List[SearchResult]:
        if not self._documents or not query.strip():
            return []
        # Clamp: negative top_k would silently slice from the end.
        top_k = max(1, min(20, int(top_k)))
        candidates = self._candidates(filter_category, filter_doc_type)
        if not candidates:
            return []
        # A single candidate needs no ranking: skip the query embedding
        # (judge policy retrieval is category-anchored to one document)
        # and rank it lexically; callers fall back to that document.
        query_embedding = None
        if not (skip_embedding_if_single_candidate and len(candidates) <= 1):
            vectors = self._embed_queries([query])
            query_embedding = vectors[0] if vectors else None
        return self._rank(query, candidates, top_k, query_embedding)

    def batch_similarity_search(
        self,
        queries: List[str],
        top_k: int = 3,
        filter_category: Optional[str] = None,
        filter_doc_type: Optional[str] = None,
    ) -> List[List[SearchResult]]:
        """Search many queries with ONE embedding request for the
        distinct non-empty queries (retrieval metrics)."""
        top_k = max(1, min(20, int(top_k)))
        candidates = self._candidates(filter_category, filter_doc_type)
        distinct = list(dict.fromkeys(
            q for q in queries if q and q.strip()
        ))
        embeddings: Dict[str, list] = {}
        if candidates and distinct:
            vectors = self._embed_queries(distinct)
            if vectors is not None:
                embeddings = dict(zip(distinct, vectors))
        return [
            self._rank(q, candidates, top_k, embeddings.get(q))
            if q and q.strip() and candidates else []
            for q in queries
        ]

    def count(self) -> int:
        return len(self._documents)
