"""
In-Memory Semantic Vector Store with Subword N-Gram and Term Frequency Embeddings.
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
    Provides robust cross-lingual semantic matching for English and Devanagari.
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

    def similarity_search(
        self,
        query: str,
        top_k: int = 3,
        filter_category: Optional[str] = None,
        filter_doc_type: Optional[str] = None,
    ) -> List[SearchResult]:
        if not self._documents or not query.strip():
            return []
        # Clamp: negative top_k would silently slice from the end.
        top_k = max(1, min(20, int(top_k)))

        query_vec = _tokenize_and_ngram(query)
        query_embedding = None
        if self._embedding_provider is not None and self._scorer is None:
            try:
                from app.services.ai_usage import usage_context

                with usage_context(role="embedding_retrieval_query"):
                    query_embedding = self._embedding_provider.embed([query])[0]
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
                query_embedding = None
        scores: List[SearchResult] = []

        for doc_id, doc in self._documents.items():
            if filter_category and doc.category != filter_category:
                continue
            if filter_doc_type and doc.doc_type != filter_doc_type:
                continue

            if self._scorer is not None:
                sim = float(self._scorer(query, doc.content + " " + doc.category))
            elif query_embedding is not None and doc_id in self._embeddings:
                sim = _dense_cosine(query_embedding, self._embeddings[doc_id])
            else:
                sim = _cosine_similarity(query_vec, self._vectors[doc_id])
            # Scorer/embedding hooks must not emit out-of-range or NaN
            # scores into ranking or API responses.
            if sim != sim or sim in (float("inf"), float("-inf")):
                sim = 0.0
            sim = max(0.0, min(1.0, sim))
            if sim > 0.0:
                scores.append(SearchResult(document=doc, score=sim))

        # Sort descending by cosine similarity score
        scores.sort(key=lambda x: x.score, reverse=True)
        return scores[:top_k]

    def count(self) -> int:
        return len(self._documents)

